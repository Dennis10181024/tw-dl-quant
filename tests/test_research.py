from dataclasses import replace
from datetime import date, datetime, time
import hashlib
import json
from pathlib import Path
import subprocess

import pytest

from conftest import bar, market, signal
from twquant.cli import main
from twquant.config import HOLDOUT
from twquant.data import read_snapshot, save_snapshot, unique
from twquant.engine import run
from twquant.labeling import build_dataset, excursion_summary, matched_exit_comparison, purged_split
from twquant.market import Action, dec
from twquant.sources import Client, FINMIND, SourceError
from twquant.strategy import FEATURES, build_features, trend_pullback
from twquant.synthetic import example


def test_future_prices_and_flow_cannot_change_prior_features_or_signals(cfg):
    m = example(cfg)
    date_ = m.calendar[105]
    features = build_features(cfg, m)
    baseline = trend_pullback(cfg, m, features)
    assert baseline
    bars = {key: replace(b, volume=999, turnover=dec(9899)) if key[0] > date_ else b
            for key, b in m.bars.items()}
    flows = {key: v for key, v in m.flows.items() if key[0] <= date_}
    changed = replace(m, bars=bars, flows=flows)
    later = build_features(cfg, changed)
    assert {k: v for k, v in features.items() if k[0] <= date_} == {
        k: v for k, v in later.items() if k[0] <= date_
    }
    assert {k: v for k, v in baseline.items() if k <= date_} == {
        k: v for k, v in trend_pullback(cfg, changed, later).items() if k <= date_
    }


def test_future_flow_timestamp_blocks_signal(cfg):
    m = example(cfg)
    signals = trend_pullback(cfg, m, build_features(cfg, m))
    d = next(iter(signals))
    symbol = signals[d][0].symbol
    late = replace(m.flows[d, symbol], available_at=datetime.combine(d, time(22)))
    patched = replace(m, flows=dict(m.flows) | {(d, symbol): late})
    features = build_features(cfg, patched)
    assert features[d, symbol].foreign_net is None
    assert "foreign_net_to_volume" not in features[d, symbol].values
    assert all(s.symbol != symbol for s in trend_pullback(cfg, patched, features).get(d, []))


def test_time_aligned_inputs_with_strict_allowlist(cfg):
    m = example(cfg)
    features = build_features(cfg, m)
    signals = trend_pullback(cfg, m, features)
    candidates, sequence, outcomes = build_dataset(cfg, m, features, signals, "A",
                                                  m.calendar[0], m.calendar[-1])
    assert sequence and outcomes
    assert set(sequence[0]) == {"candidate_id", "step", "as_of", *FEATURES}
    signal_times = {row["candidate_id"]: row["signal_time"] for row in candidates}
    for row in sequence:
        assert row["as_of"] <= signal_times[row["candidate_id"]]
    for row in outcomes:
        if row["label_end"]:
            assert row["signal_time"] < row["entry_time"] <= row["label_end"]
    assert sum(row["has_features"] for row in candidates) * cfg.label.sequence_days == len(sequence)


def test_causally_adjusted_value_never_enters_execution_price_units(cfg):
    m = example(cfg)
    d0, d1 = m.calendar[84:86]
    symbol = m.symbols[0]
    bar0 = m.bars[d0, symbol]
    ref = bar0.close / 2
    from twquant.market import price_on_tick

    new_open = price_on_tick(ref)
    split = Action(d1, symbol, datetime.combine(d0, time(10)), ref, shares_per_old=dec(2),
                   delivery_date=d1)
    altered = replace(m, calendar=m.calendar[:86],
                      bars={k: v for k, v in m.bars.items() if k[0] <= d1}
                      | {(d1, symbol): bar(d1, new_open, new_open, new_open, new_open, ref)},
                      flows={k: v for k, v in m.flows.items() if k[0] <= d1},
                      actions={(d1, symbol): split})
    features = build_features(cfg, altered)
    assert features[d0, symbol] == build_features(cfg, m)[d0, symbol]
    assert features[d1, symbol].scale == 2
    assert abs(features[d1, symbol].closing - float(bar0.close)) < 0.11
    result = run(cfg, altered, {d0: [signal(d0, symbol, 4)]}, "A", start=d1, isolated=True)
    t = result.trades[0]
    assert t.entry.price == new_open
    assert t.atr == 2
    assert t.initial_stop == new_open - 3


def test_engine_and_single_candidate_mark_labels_match(cfg, days):
    m = market(days, {(days[2], "AA"): (92, 97, 91, 95)})
    signals = {days[0]: [signal(days[0])]}
    result = run(cfg, m, signals, "A", isolated=True)
    _, _, outcomes = build_dataset(cfg, m, {}, signals, "A", days[0], days[-1], portfolio=result)
    row = outcomes[0]
    assert row["net_pnl"] == row["portfolio_net_pnl"] == float(result.trades[0].net_pnl) == -8645
    assert row["triple_barrier"] == -1
    assert row["meta_label"] == 0


def test_positive_timeout_vertical_and_censoring(cfg, days):
    cfg.exit.max_sessions = 1
    m = market(days[:3], {(days[1], "AA"): (100, 104, 100, 104),
                          (days[2], "AA"): (110, 110, 110, 110, 100)})
    signals = {days[0]: [signal(days[0])], days[-3]: [signal(days[-3])]}
    # The last intended signal belongs to the snapshot boundary and has no entry.
    _, _, results = build_dataset(cfg, m, {}, signals, "A", days[0], days[2])
    assert results[0]["meta_label"] == 1
    assert results[0]["triple_barrier"] == 0
    assert results[1]["status"] == "no_following_session"
    assert results[1]["meta_label"] is None
    _, _, rejected = build_dataset(cfg, m, {}, {days[1]: [signal(days[1])]}, "A", days[0], days[2])
    assert rejected[0]["status"] == "open_limit_up"
    assert rejected[0]["triple_barrier"] is None


def test_holdout_rejected_by_runtime_and_cli(cfg, days):
    with pytest.raises(ValueError):
        cfg.check(days[0], HOLDOUT)
    with pytest.raises(ValueError):
        run(cfg, market(days), {}, "A", start=days[0], end=HOLDOUT)
    assert main(["download", "--start", "2023-12-01", "--end", "2024-01-02", "--offline"]) == 2


def test_purging_and_embargo_require_label_closed_before_boundary(cfg):
    m = example(cfg)
    d = m.calendar

    def row(name, start, end):
        return dict(candidate_id=name, signal_time=datetime.combine(d[start], time(21)),
                    label_end=datetime.combine(d[end], time(13)))

    rows = [row("train", 1, 8), row("train_overlap", 8, 35), row("embargo_pre", 28, 29),
            row("embargo_post", 31, 37), row("valid", 34, 44), row("escapes_validation", 47, 54)]
    assert purged_split(rows, d, d[30], d[50], embargo=2) == (["train"], ["valid"])
    with pytest.raises(ValueError):
        purged_split(rows, d, d[30], HOLDOUT, embargo=0)


def test_initial_excursions_keep_both_winners_and_losers(cfg, days):
    rows = [dict(label_end=datetime.combine(days[2], time(9)), mae=-0.1, mfe=0.07),
            dict(label_end=datetime.combine(days[3], time(9)), mae=-0.04, mfe=0.3)]
    assert excursion_summary(rows, days[3])["count"] == 2
    assert excursion_summary(rows, days[2])["count"] == 1


def test_parquet_roundtrip_and_integrity(tmp_path, cfg):
    m = example(cfg)
    meta = dict(start=str(m.calendar[0]), end=str(m.calendar[-1]), symbols=list(m.symbols),
                sources=[], synthetic=True)
    destination = save_snapshot(tmp_path, m, meta)
    restored, manifest = read_snapshot(destination)
    assert m == restored
    assert save_snapshot(tmp_path, m, meta) == destination
    assert manifest["parquet"]["bars_raw"]["rows"] == len(m.bars)
    assert (destination / "bars_causal.parquet").is_file()
    path = destination / "bars_raw.parquet"
    path.write_bytes(path.read_bytes() + b"modified")
    with pytest.raises(ValueError, match="checksum"):
        read_snapshot(destination)


def test_duplicate_rows_are_rejected():
    with pytest.raises(ValueError, match="duplicate"):
        unique([{"rank": 1}, {"rank": 1}], lambda r: r["rank"], "fixture")


def test_matched_comparison_uses_identical_two_lot_entries(cfg, days):
    m = market(days, {(days[2], "AA"): (92, 97, 91, 95)})
    rows = list(matched_exit_comparison(cfg, m, {days[0]: [signal(days[0])]}, days[0], days[-1]))
    assert [row["policy"] for row in rows] == ["A", "B", "C"]
    assert {row["entry_shares"] for row in rows} == {2000}
    assert {row["net_pnl"] for row in rows} == {-17291}


def test_raw_resume_and_no_token_in_cache(tmp_path, cfg, monkeypatch):
    credential = "temporary-test-credential"
    monkeypatch.setenv("FINMIND_TOKEN", credential)
    raw = b'{"status":200,"data":[{"date":"2023-05-08","stock_id":"2330"}]}'
    client = Client(tmp_path, cfg)
    calls = []

    def download(url, params, parse):
        calls.append(url)
        assert url == FINMIND and "token" not in params
        return raw, parse(json.loads(raw))

    monkeypatch.setattr(client, "download", download)
    args = ("TaiwanStockPrice", "2330", date(2023, 5, 8), date(2023, 5, 8))
    assert client.finmind(*args) == Client(tmp_path, cfg, offline=True).finmind(*args)
    assert len(calls) == 1
    assert (tmp_path / "blobs" / (hashlib.sha256(raw).hexdigest() + ".json")).read_bytes() == raw
    assert all(credential.encode() not in file.read_bytes() for file in tmp_path.rglob("*.json"))
    with pytest.raises(SourceError, match="Missing cached request"):
        Client(tmp_path, cfg, offline=True).finmind("unknown", *args[1:])


def test_real_credentials_are_ignored_by_git():
    root = Path.cwd()
    result = subprocess.run(["git", "check-ignore", "--no-index", ".env", ".env.local", ".env.example"],
                            cwd=root, capture_output=True, encoding="utf-8", check=True)
    assert result.stdout.splitlines() == [".env", ".env.local"]


def test_provider_future_rows_are_never_committed_to_raw_cache(tmp_path, cfg, monkeypatch):
    client = Client(tmp_path, cfg)

    def leaked(url, params, parse):
        payload = b'{"status":200,"data":[{"date":"2024-01-02","stock_id":"2330"}]}'
        return payload, parse(json.loads(payload))

    monkeypatch.setattr(client, "download", leaked)
    with pytest.raises(SourceError, match="payload withheld"):
        client.finmind("TaiwanStockPrice", "2330", date(2023, 1, 1), date(2023, 12, 31))
    assert list(tmp_path.rglob("*.json")) == []


def test_identical_config_replays_identical_artifacts(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    assert main(["demo", "--out", str(first)]) == main(["demo", "--out", str(second)]) == 0
    for f in first.rglob("*"):
        if f.is_file():
            assert f.read_bytes() == (second / f.relative_to(first)).read_bytes()
