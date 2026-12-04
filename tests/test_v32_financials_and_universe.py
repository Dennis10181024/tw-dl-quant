from dataclasses import replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pytest

from data_collector.v32_financials import (
    Filing, availability_index, financial_features, filing_deadline, finmind_filings, single_quarter,
)
from data_collector.v32_mops_archive import aggregate_income, aggregate_month
from data_collector.v32_universe import Qualification, membership, qualifies
from ml_dataset.ranking_dataset_v25 import revenue_features
from ml_dataset.ranking_dataset_v32 import (
    MACRO_SLICE, TAB_V32, build_panel_v32, fold_features, trust_signals, walk_forward_v32,
)
from twquant.config import load_config
from twquant.synthetic import example


def weekdays(first, last):
    return tuple(first + timedelta(days=i) for i in range((last-first).days + 1)
                 if (first + timedelta(days=i)).weekday() < 5)


@pytest.mark.parametrize("symbol,period,deadline", [
    ("2330", date(2024, 3, 31), date(2024, 5, 15)),
    ("2330", date(2024, 6, 30), date(2024, 8, 14)),
    ("2881", date(2024, 6, 30), date(2024, 8, 31)),
    ("5801", date(2024, 6, 30), date(2024, 8, 31)),
    ("6001", date(2024, 6, 30), date(2024, 8, 31)),
    ("2330", date(2024, 9, 30), date(2024, 11, 14)),
    ("2330", date(2024, 12, 31), date(2025, 3, 31)),
])
def test_quarter_mutation_has_zero_effect_through_statutory_deadline(symbol, period, deadline):
    calendar = weekdays(deadline - timedelta(days=6), deadline + timedelta(days=12))
    assert filing_deadline(symbol, period) == deadline
    filing = Filing(period, 100, 30, 18, 2)
    first = availability_index(calendar, symbol, period)
    before = financial_features(calendar, symbol, [filing])
    after = financial_features(calendar, symbol, [replace(filing, gross_profit=42)])
    np.testing.assert_allclose(before[:first], after[:first], atol=0, rtol=0)
    assert calendar[first - 1] <= deadline < calendar[first]
    assert before[first, 0] == pytest.approx(.30)
    assert after[first, 0] == pytest.approx(.42)


def test_provider_delay_and_restatement_only_update_as_of_observation():
    calendar = weekdays(date(2024, 4, 28), date(2024, 6, 14))
    p = date(2024, 3, 31)
    delayed = Filing(p, 100, 33, 20, 2, released=date(2024, 5, 25))
    revision = replace(delayed, gross_profit=37, released=date(2024, 6, 5))
    actual = financial_features(calendar, "2330", [delayed, revision])
    key = calendar.index(date(2024, 5, 27))
    revised = calendar.index(revision.released)
    assert np.isnan(actual[:key, 0]).all()
    assert (actual[key:revised, 0] == .33).all()
    assert actual[revised, 0] == .37
    np.testing.assert_allclose(actual[:revised], financial_features(calendar, "2330", [delayed])[:revised],
                               atol=0, rtol=0)


def test_holding_without_release_stamp_respects_the_sixty_day_correction_window():
    days = weekdays(date(2024, 5, 1), date(2024, 6, 14))
    period = date(2024, 3, 31)
    assert days[availability_index(days, "2881", period)] == date(2024, 5, 31)
    assert days[availability_index(days, "2881", period, date(2024, 5, 16))] == date(2024, 5, 16)
    assert days[availability_index(days, "2330", period)] == date(2024, 5, 16)


def test_mops_cumulative_and_standalone_2024_tsmc_eps_and_operating_income():
    # MOPS 2330 FY2024 consolidated income statement and interim income statements, amounts in TWD.
    q1 = Filing(date(2024, 3, 31), operating_income=249_018_306_000, eps=8.70, basis="cumulative")
    q2 = Filing(date(2024, 6, 30), operating_income=535_573_848_000, eps=18.25,
                quarterly_eps=9.56, basis="cumulative")
    q3 = Filing(date(2024, 9, 30), operating_income=896_340_137_000, eps=30.80,
                quarterly_eps=12.55, basis="cumulative")
    q4 = Filing(date(2024, 12, 31), operating_income=1_322_053_050_000, eps=45.25,
                quarterly_eps=14.45, basis="cumulative")
    for previous, current, expected in ((q1, q2, (286_555_542_000, 9.56)),
                                         (q2, q3, (360_766_289_000, 12.55)),
                                         (q3, q4, (425_712_913_000, 14.45))):
        assert single_quarter(current, previous)[2:] == pytest.approx(expected)
        finmind = replace(current, basis="single", operating_income=expected[0], eps=expected[1], quarterly_eps=np.nan)
        assert single_quarter(finmind, previous)[2:] == pytest.approx(expected)
    assert np.isnan(single_quarter(replace(q2, quarterly_eps=np.nan), q1)[3])


def test_finmind_quarter_end_is_not_publication_date_and_conflicts_fail_closed():
    row = dict(date="2024-06-30", stock_id="2330", type="Revenue", value=673_510_177_000)
    item, = finmind_filings([row], "2330")
    assert item.released is None and item.basis == "single"
    with pytest.raises(ValueError, match="Unresolved filing revision"):
        finmind_filings([row, dict(row, value=2)], "2330")


def test_mops_fallback_preserves_publication_units_and_unreported_values():
    income = """<table><tr><th>公司代號</th><th>營業收入</th><th>營業毛利（毛損）</th>
      <th>營業利益（損失）</th><th>基本每股盈餘（元）</th></tr>
      <tr><td>2330</td><td>2,025,846,521</td><td>--</td><td>896,340,137</td><td>30.80</td></tr></table>"""
    official = aggregate_income(income.encode())["2330"]
    assert official["operating_income"] == 896_340_137_000
    assert official["eps"] == 30.80 and np.isnan(official["gross_profit"])
    month = """<table><tr><th>公司代號</th><th>公司名稱</th><th>當月營收</th></tr>
      <tr><td>2330</td><td>台積電</td><td>243,202,811</td></tr></table>"""
    assert aggregate_month(month.encode()) == {"2330": 243_202_811_000}


def test_month_revenue_waits_past_tenth_even_when_tenth_is_a_trading_day():
    calendar = weekdays(date(2023, 8, 8), date(2023, 8, 14))
    before = revenue_features(calendar, {date(2023, 7, 1): 100, date(2023, 6, 1): 50})
    changed = revenue_features(calendar, {date(2023, 7, 1): 150, date(2023, 6, 1): 50})
    cutoff = calendar.index(date(2023, 8, 11))
    np.testing.assert_allclose(before[:cutoff], changed[:cutoff], atol=0, rtol=0)
    assert before[cutoff, 1] == 1 and changed[cutoff, 1] == 2


def test_point_in_time_liquidity_gate_and_termination():
    days = weekdays(date(2018, 1, 2), date(2018, 3, 12))
    anchor = days[19]
    candidate = Qualification("3356", "TPEx", str(anchor), "https://www.tpex.org.tw/", [], 1)
    rows = [dict(date=str(day), close=25, Trading_money=60_000_000) for day in days]
    prefix = qualifies(candidate, days, rows)
    future_changed = [dict(r, Trading_money=0) if date.fromisoformat(r["date"]) > anchor else r for r in rows]
    assert prefix == qualifies(candidate, days, future_changed) == (True, 60_000_000)
    assert qualifies(candidate, days, rows[1:])[0] is False
    termination = days[24]
    action = dict(symbol=candidate.symbol, market="TPEx", event="delisting", effective=termination,
                  announced_at=datetime.combine(days[22], time(18)), source="https://www.tpex.org.tw/",
                  continuity="")
    record = membership(candidate, days, [action])
    assert record["first_session"] == str(days[20])
    assert record["known_at"].startswith(str(anchor))
    assert record["last_session"] == str(days[23])


def test_trust_signals_use_20_and_60_complete_windows():
    foreign = np.full(100, 5.)
    trust = np.full(100, 10.)
    volume = np.full(100, 100.)
    values = trust_signals(foreign, trust, volume)
    assert values[59] == pytest.approx([2, 6, 1, 3])
    assert np.isnan(values[18, 0]) and np.isnan(values[58, 1])
    trust[70] = np.nan
    result = trust_signals(foreign, trust, volume)
    np.testing.assert_allclose(values[:70], result[:70], atol=0, rtol=0)
    assert np.isnan(result[89]).all()
    assert result[90, [0, 2, 3]] == pytest.approx([2, 1, 3])


def test_future_price_flow_and_filing_perturbation_does_not_change_feature_prefix():
    cfg = load_config(Path("configs/phase1.toml"))
    market = example(cfg)
    first, second = market.symbols
    base_finance = {first: (Filing(date(2018, 12, 31), 10, 5, 3, 1),
                            Filing(date(2019, 3, 31), 20, 10, 7, 2))}
    end = date(2019, 5, 15)
    key = next((day, first) for day in market.calendar if day > end)
    bar = market.bars[key]
    market_changed = replace(market, bars=market.bars | {key: replace(bar, volume=bar.volume * 3)},
                             flows=market.flows | {key: replace(market.flows[key], trust=-9_900_000)})
    finance_changed = {first: (base_finance[first][0], replace(base_finance[first][1], revenue=90))}
    before = build_panel_v32(cfg, market, {}, base_finance)
    after = build_panel_v32(cfg, market_changed, {}, finance_changed)
    cutoff = sum(day <= end for day in market.calendar)
    for a, b in ((before.ranked_fields, after.ranked_fields), (before.flags, after.flags),
                 (before.base.sequence_daily, after.base.sequence_daily), (before.base.macro, after.base.macro)):
        np.testing.assert_allclose(a[:cutoff], b[:cutoff], atol=0, rtol=0)
    assert not np.array_equal(before.ranked_fields[cutoff:], after.ranked_fields[cutoff:], equal_nan=True)


def test_eight_expanding_folds_purge_and_standardize_only_training_dates():
    days = weekdays(date(2015, 1, 5), date(2026, 12, 3))
    signal = np.repeat(np.arange(245, len(days), 5), 2)
    last = np.where(signal + 61 < len(days), signal + 61, -1)
    target = np.where(last >= 0, .5, np.nan)
    d = np.arange(len(days), dtype=float)
    macro = np.column_stack((d, d ** 1.2, d % 40, d / 10))
    folds = walk_forward_v32(days, signal, last, target, macro)
    assert [f["year"] for f in folds] == list(range(2019, 2027))
    assert all(len(f["train"]) and len(f["validation"]) for f in folds)
    for fold in folds:
        validation_start = days.index(date.fromisoformat(fold["validation_start"]))
        assert (last[fold["train"]] < validation_start - 60).all()
        assert (signal[fold["validation"]] >= validation_start).all()
        train_days = np.unique(signal[fold["train"]])
        np.testing.assert_allclose(fold["macro_scaler"]["mean"], macro[train_days].mean(axis=0), atol=0, rtol=0)
        edited = macro.copy()
        edited[validation_start:] *= -100
        same = walk_forward_v32(days, signal, last, target, edited)[fold["year"] - 2019]
        assert same["macro_scaler"] == fold["macro_scaler"]

    tab = np.zeros((len(signal), len(TAB_V32)), dtype=np.float32)
    tab[:, MACRO_SLICE] = macro[signal]
    _, train = fold_features({"X_tab": tab, "X_seq": np.zeros((len(signal), 20, 12))}, folds[0], "train")
    np.testing.assert_allclose(train[:, MACRO_SLICE].mean(axis=0), np.zeros(4), atol=5e-7)
