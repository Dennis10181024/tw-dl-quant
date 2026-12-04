"""Dated exchange shortlists and resumable V3.2a issuer data collection."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re

import pyarrow as pa
import pyarrow.parquet as pq

from data_collector.v32_financials import FINANCIAL_START, FINANCIAL_END, FINMIND_DATASET
from oos.window import evaluation_config
from portfolio.v3_data import verified_market
from twquant.data import normalize, read_snapshot, save_snapshot
from twquant.market import Market, dec
from twquant.sources import Client, FINMIND, QuotaExceeded, SourceError, atomic, write_json
from twquant.universe import EXCHANGES, delistings, exchange_quotes, roster_memberships


ROOT = Path("data/v32")
ARTIFACTS = Path("artifacts/v32")
START, DEV_END, FINAL = date(2015, 1, 1), date(2023, 12, 31), date(2026, 12, 3)
EPOCH_YEARS = (2015, 2018, 2021, 2024)
EPOCH_QUOTAS = {"TWSE": 30, "TPEx": 22}
AVG_SESSIONS = 20
MIN_TURNOVER = Decimal("50000000")
MIN_PRICE = Decimal("15")
DATASETS = {"prices": "TaiwanStockPrice", "flows": "TaiwanStockInstitutionalInvestorsBuySell",
            "dividends": "TaiwanStockDividend", "reductions": "TaiwanStockCapitalReductionReferencePrice",
            "revenue": "TaiwanStockMonthRevenue", "financials": FINMIND_DATASET}
HISTORICAL_CACHES = (Path("data/raw"), Path("data/oos/raw"))


@dataclass(frozen=True)
class Qualification:
    symbol: str
    venue: str
    anchor: str
    source: str
    anchor_row: list
    venue_rank: int

    @property
    def date(self):
        return date.fromisoformat(self.anchor)


def formation_days(calendar, years=EPOCH_YEARS):
    return {year: tuple(d for d in calendar if d.year == year)[:AVG_SESSIONS] for year in years}


def shortlist(symbols, calendar, quotes):
    archived = set(symbols)
    result = defaultdict(list)
    coverage = {}
    for year, days in formation_days(calendar).items():
        if len(days) != AVG_SESSIONS:
            raise ValueError(f"Formation epoch {year} does not have 20 trading dates")
        anchor = days[-1]
        for venue, quota in EPOCH_QUOTAS.items():
            book = quotes.get((venue, anchor))
            coverage[f"{venue}/{anchor}"] = dict(available=book is not None,
                                                  ordinary_quotes=len(book) if book is not None else 0)
            if book is None:
                continue
            basic = sorted((s for s, row in book.items() if s not in archived and dec(row[6]) >= MIN_PRICE),
                           key=lambda s: (-dec(book[s][2]), s))
            coverage[f"{venue}/{anchor}"]["price_prefilter"] = len(basic)
            for rank, symbol in enumerate(basic[:quota], 1):
                result[symbol].append(Qualification(symbol, venue, str(anchor), EXCHANGES[venue], book[symbol], rank))
    return dict(result), coverage


def qualifies(candidate, calendar, price_rows):
    """The prefilter is a dated exchange snapshot; the final gate uses exactly 20 sessions."""
    window = [day for day in calendar if day <= candidate.date][-AVG_SESSIONS:]
    prior = {date.fromisoformat(row["date"][:10]): row for row in price_rows
             if date.fromisoformat(row["date"][:10]) in window}
    if len(window) != AVG_SESSIONS or any(day not in prior for day in window):
        return False, None
    average = sum((dec(prior[day]["Trading_money"]) for day in window), Decimal(0)) / AVG_SESSIONS
    return average >= MIN_TURNOVER and dec(prior[window[-1]]["close"]) >= MIN_PRICE, average


def membership(candidate, calendar, lifecycle):
    first = next(day for day in calendar if day > candidate.date)
    record, = roster_memberships({candidate.symbol: candidate.venue}, first, lifecycle)
    record["known_at"] = datetime.combine(candidate.date, time(21, 30)).isoformat()
    if record.get("last_session"):
        closing = date.fromisoformat(record["last_session"])
        record["last_session"] = str(max(day for day in calendar if day <= closing))
    return record


def load_json(path, default):
    return json.loads(path.read_bytes()) if path.is_file() else default


def save_table(path, rows):
    table = pa.Table.from_pylist(rows) if rows else pa.table({"date": pa.array([], type=pa.string())})
    buffer = BytesIO()
    pq.write_table(table, buffer, compression="zstd")
    atomic(path, buffer.getvalue())


def read_table(path):
    return pq.read_table(path).to_pylist()


def collect_formation(cfg, base, *, offline=False):
    requests = [(venue, days[-1]) for days in formation_days(base.calendar).values() for venue in EPOCH_QUOTAS]

    def read(item):
        venue, day = item
        path = ROOT / "formation" / f"{venue}-{day}.json"
        if path.is_file():
            return item, load_json(path, {}), None
        probe = ROOT / "probe" / f"{venue}{day:%Y%m%d}"

        class FormationClient(Client):
            def fetch(self, endpoint, params, parse):
                if probe.is_file():
                    return parse(json.loads(probe.read_bytes()))
                return super().fetch(endpoint, params, parse)

        client = FormationClient(ROOT / "raw", cfg, offline=offline)
        try:
            records = exchange_quotes(client, venue, day, authorized_end=FINAL)
            write_json(path, records)
            return item, records, None
        except (SourceError, ValueError, KeyError) as error:
            return item, None, str(error)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(read, requests))
    candidates, coverage = shortlist(base.symbols, base.calendar, {key: rows for key, rows, _ in outcomes})
    write_json(ROOT / "formation.json", dict(candidates={s: [asdict(x) for x in rows] for s, rows in candidates.items()},
                                            coverage=coverage,
                                            errors={f"{v}/{d}": err for (v, d), _, err in outcomes if err}))
    return candidates


def prior_requests():
    """Index the frozen source archives without writing to either cache."""
    index = defaultdict(list)
    for root in HISTORICAL_CACHES:
        for path in (root / "requests").glob("*.json"):
            meta = json.loads(path.read_bytes())
            p = meta["parameters"]
            if p.get("dataset") in DATASETS.values() and p.get("data_id"):
                index[p["dataset"], p["data_id"]].append((meta, root))
    return index


def read_checked_request(root, meta):
    payload = (root / "blobs" / f"{meta['sha256']}.json").read_bytes()
    if sha256(payload).hexdigest() != meta["sha256"]:
        raise ValueError("Frozen source request checksum did not match")
    return json.loads(payload)["data"]


def parse_provider(body, symbol, first, last, dataset):
    status = str(body.get("status"))
    if status in {"402", "429"}:
        raise QuotaExceeded(f"FinMind application quota {status}")
    rows = body.get("data")
    if status != "200" or not isinstance(rows, list):
        raise SourceError(f"{dataset} {symbol}: application status {status}")
    selected = []
    for row in rows:
        if str(row["stock_id"]) != symbol:
            raise SourceError(f"{dataset} {symbol}: unexpected issuer")
        row_day = date.fromisoformat(row["date"][:10])
        if first <= row_day <= last:
            selected.append(row)
        elif dataset != DATASETS["dividends"]:
            raise SourceError(f"{dataset} {symbol}: observation outside request window")
    return selected


def finmind_rows(client, kind, symbol, first, last, *, cache_index=None):
    target = ROOT / "issuers" / symbol / f"{kind}-{first}-{last}.parquet"
    if target.is_file():
        return read_table(target)
    dataset = DATASETS[kind]
    params = dict(dataset=dataset, data_id=symbol, start_date=str(first), end_date=str(last))
    historical = [] if cache_index is None else cache_index.get((dataset, symbol), [])
    exact = next(((meta, root) for meta, root in historical if meta["parameters"] == params), None)
    if exact:
        rows = parse_provider({"status": 200, "data": read_checked_request(exact[1], exact[0])},
                              symbol, first, last, dataset)
    else:
        try:
            rows = client.fetch(FINMIND, params, lambda body: parse_provider(body, symbol, first, last, dataset))
        except SourceError as error:
            if "HTTP 429" in str(error) or "retry later" in str(error):
                raise QuotaExceeded(str(error)) from error
            raise
    save_table(target, rows)
    return rows


def filing_rows(client, symbol):
    return finmind_rows(client, "financials", symbol, FINANCIAL_START, FINANCIAL_END)


def _prior_http():
    result = {}
    for root in (Path("data/raw"), Path("data/oos/official")):
        for path in (root / "requests").glob("*.json"):
            result[path.stem] = (root, json.loads(path.read_bytes()))
    return result


class HistoricalExchangeClient(Client):
    def __init__(self, cfg, *, offline=False):
        super().__init__(ROOT / "raw", cfg, offline=offline)
        self.archives = _prior_http()

    def fetch(self, endpoint, params, parse):
        request_id = sha256(json.dumps([endpoint, params], sort_keys=True).encode()).hexdigest()
        if request_id not in self.archives:
            return super().fetch(endpoint, params, parse)
        root, meta = self.archives[request_id]
        payload = (root / "blobs" / f"{meta['sha256']}.json").read_bytes()
        if sha256(payload).hexdigest() != meta["sha256"]:
            raise SourceError("Frozen exchange payload checksum did not match")
        return parse(json.loads(payload))


def exchange_evidence(cfg, *, offline=False):
    from scripts.collect_exchange_references import ENDPOINTS, extract
    from urllib.parse import urlencode

    cache = ROOT / "exchange.json"
    client = HistoricalExchangeClient(cfg, offline=offline)
    saved = load_json(cache, {})
    references = saved.get("references_by_year", {})
    terminal = saved.get("termination_by_year", {})
    errors = {}
    for year in range(START.year, FINAL.year + 1):
        first, last = date(year, 1, 1), min(FINAL, date(year, 12, 31))
        if str(year) not in terminal:
            try:
                terminal[str(year)] = list(delistings(client, first, last, authorized_end=FINAL))
            except (SourceError, ValueError, KeyError) as error:
                errors[f"termination/{year}"] = str(error)
        for venue, endpoint in ENDPOINTS.items():
            label = f"{venue}/{year}"
            if label in references:
                continue
            archived = Path("data/raw/exchange_refs") / f"{venue}-{year}-dated-v2.json"
            try:
                if archived.is_file():
                    references[label] = load_json(archived, {})["references"]
                else:
                    fmt = "%Y%m%d" if venue == "TWSE" else "%Y/%m/%d"
                    params = dict(startDate=first.strftime(fmt), endDate=last.strftime(fmt), response="json")
                    if venue == "TPEx":
                        # Keep parameter keys consistent with the frozen Phase 3 request.
                        params["code"] = ""
                    source = endpoint + "?" + urlencode(params)
                    references[label] = client.fetch(endpoint, params,
                                                     lambda body: extract(body, venue, year, source))
            except (SourceError, ValueError, KeyError) as error:
                errors[f"references/{label}"] = str(error)
        write_json(cache, dict(references_by_year=references, termination_by_year=terminal, errors=errors))
    life = [dict(row, effective=date.fromisoformat(row["effective"]),
                 announced_at=datetime.fromisoformat(row["announced_at"]) if row["announced_at"] else
                 datetime.combine(date.fromisoformat(row["effective"]), time.min))
            for rows in terminal.values() for row in rows]
    refs = [row for rows in references.values() for row in rows]
    return life, refs, errors


def prior_reviews():
    files = (Path("configs/phase15_expanded_reviewed.json"), Path("configs/phase15_issuance_reviewed.json"),
             Path("configs/phase3_reviewed.json"), ROOT / "reviewed.json")
    review = defaultdict(dict)
    for path in files:
        for field, rows in load_json(path, {}).items():
            if field not in {"actions", "excluded_actions", "status", "references", "reschedules", "issuer_notices"}:
                continue
            for row in rows:
                symbol = row.get("symbol", row.get("stock_id"))
                day = (row.get("session") or row.get("date") or row.get("CashExDividendTradingDate")
                       or row.get("StockExDividendTradingDate"))
                review[field][symbol, day] = row
    for row in load_json(Path("data/phase15/public_notices.json"), {}).get("issuer_notices", []):
        event = row.get("CashExDividendTradingDate") or row.get("StockExDividendTradingDate")
        if event:
            review["issuer_notices"].setdefault((row["stock_id"], event), row)
    return review


def scoped_review(reviews, refs, symbol, first, last):
    tables = {}
    for field, rows in reviews.items():
        tables[field] = [r for (stock, day), r in rows.items()
                         if stock == symbol and day and first <= date.fromisoformat(day[:10]) <= last]
    merged = {r["date"]: r for r in refs if first <= date.fromisoformat(r["date"]) <= last}
    merged.update({r["date"]: r for r in tables.get("references", [])})
    tables["references"] = list(merged.values())
    return tables


def issuer_parts(cfg, base, candidate, prices, dividends, reductions, flows, refs, life, review, repeated, *, warm=None):
    calendar = base.calendar
    pos = calendar.index(candidate.date)
    first = warm or calendar[max(0, pos - 260)]
    sessions = [day for day in calendar if day >= first]
    member = membership(candidate, calendar, life)
    relevant_reviews = scoped_review(review, refs, candidate.symbol, first, FINAL)
    manifest = dict(start=str(first), end=str(FINAL), symbols=[candidate.symbol], memberships=[member])
    tables = dict(calendar=[{"date": str(day)} for day in sessions],
                  index=[dict(date=str(day), stock_id="TAIEX", close=str(base.index[day][0])) for day in sessions],
                  benchmark=[dict(date=str(day), stock_id="TAIEX", price=str(base.benchmark[day])) for day in sessions],
                  prices=prices, dividends=dividends, capital_reductions=reductions, flows=flows)
    crosscheck = {r.anchor: r.anchor_row for r in repeated if first <= r.date <= FINAL
                  and (not member.get("last_session") or r.anchor <= member["last_session"])}
    market = normalize(cfg, tables, {candidate.symbol: list(crosscheck.values())}, manifest, relevant_reviews)
    return market, manifest, member


def prefix_repair_day(calendar, candidate, blockers):
    """Do not use a pre-qualification window that crosses an unresolved raw action."""
    dates = []
    for line in blockers:
        match = re.match(rf"^{candidate.symbol} (\d{{4}}-\d{{2}}-\d{{2}}):", line)
        if match is None:
            return None
        bad = date.fromisoformat(match[1])
        if bad >= candidate.date:
            return None
        dates.append(bad)
    if not dates:
        return None
    return next(d for d in calendar if d > max(dates))


def candidate_source(client, cache_index, kind, symbol, first, last):
    dataset = DATASETS[kind]
    historical = cache_index.get((dataset, symbol), [])
    archived = [(meta, root) for meta, root in historical
                if date.fromisoformat(meta["parameters"]["start_date"]) <= first
                and date.fromisoformat(meta["parameters"]["end_date"]) > first]
    if not archived:
        return finmind_rows(client, kind, symbol, first, last, cache_index=cache_index)
    meta, root = max(archived, key=lambda item: item[0]["parameters"]["end_date"])
    through = date.fromisoformat(meta["parameters"]["end_date"])
    prior = [r for r in read_checked_request(root, meta) if first <= date.fromisoformat(r["date"][:10]) <= last]
    if through >= last:
        return prior
    extension = finmind_rows(client, kind, symbol, through + timedelta(days=1), last, cache_index=cache_index)
    return prior + extension


def cached_flow_prefix(cache_index, symbol, first, last):
    windows = cache_index.get((DATASETS["flows"], symbol), [])
    exact = [(meta, root) for meta, root in windows if date.fromisoformat(meta["parameters"]["start_date"]) <= first]
    if not exact:
        return []
    meta, root = max(exact, key=lambda x: x[0]["parameters"]["end_date"])
    return [row for row in read_checked_request(root, meta)
            if first <= date.fromisoformat(row["date"][:10]) <= last]


def collect_and_verify(cfg, base, *, offline=False, max_candidates=None):
    cfg = evaluation_config(cfg, FINAL)
    candidate_book = load_json(ROOT / "formation.json", {}) or {}
    if not candidate_book:
        collect_formation(cfg, base, offline=offline)
        candidate_book = load_json(ROOT / "formation.json", {})
    entries = {s: tuple(Qualification(**d) for d in rows) for s, rows in candidate_book["candidates"].items()}
    life, all_refs, source_errors = exchange_evidence(cfg, offline=offline)
    reviews = prior_reviews()
    enriched = {(r["stock_id"], r["date"]): r for r in
                load_json(Path("data/phase15/auction_references_v2.json"), {}).get("references", [])
                if r.get("action_detail_source")}
    refs = defaultdict(list)
    for ref in all_refs:
        if ref["stock_id"] in entries:
            refs[ref["stock_id"]].append(enriched.get((ref["stock_id"], ref["date"]), ref))
    cache_index = prior_requests()
    state = load_json(ROOT / "universe_checkpoint.json", {})
    client = Client(ROOT / "raw", cfg, offline=offline)
    selected = sorted(entries, key=lambda s: (entries[s][0].venue_rank, entries[s][0].anchor, s))
    if max_candidates is not None:
        selected = selected[:max_candidates]
    for i, symbol in enumerate(selected, 1):
        qa = dict(result="excluded", reason=[], anchors=[asdict(r) for r in entries[symbol]])
        earlier = state.get(symbol, {})
        if (earlier.get("result") == "accepted" and (ROOT / "normalized" / symbol / "latest.json").is_file()
                and (not earlier.get("flow_issue") or offline)):
            continue
        try:
            proposals = entries[symbol]
            earliest = proposals[0]
            pos = base.calendar.index(earliest.date)
            warm = base.calendar[max(0, pos - 260)]
            first = START if warm.year == START.year else date(warm.year, 1, 1)
            prices = candidate_source(client, cache_index, "prices", symbol, first, FINAL)
            verified = [(r, avg) for r in proposals if (verdict := qualifies(r, base.calendar, prices))[0]
                        for avg in (verdict[1],)]
            if not verified:
                raise ValueError("未通過收盤 15 元、20 日均額 5,000 萬元或近 20 交易日缺價")
            if any(int(key.split("/")[-1]) >= warm.year for key in source_errors):
                raise ValueError("必要歷史除權息／終止交易官方區段未驗收")
            dividends = candidate_source(client, cache_index, "dividends", symbol, first, FINAL)
            reductions = candidate_source(client, cache_index, "reductions", symbol, first, FINAL)
            rejected_periods = {}
            for candidate, average in verified:
                item, manifest, member = issuer_parts(cfg, base, candidate, prices, dividends, reductions, [],
                                                       refs[symbol], life, reviews, proposals)
                repaired_prefix = prefix_repair_day(base.calendar, candidate, manifest["quality"]["critical"])
                if repaired_prefix:
                    item, manifest, member = issuer_parts(cfg, base, candidate, prices, dividends, reductions, [],
                                                           refs[symbol], life, reviews, proposals, warm=repaired_prefix)
                if not manifest["quality"]["critical"]:
                    if repaired_prefix:
                        qa["first_clean_warmup_session"] = str(repaired_prefix)
                    break
                rejected_periods[candidate.anchor] = manifest["quality"]["critical"]
            qa.update(qualified_at=candidate.anchor, average_turnover=str(average), rejected_anchors=rejected_periods)
            if manifest["quality"]["critical"]:
                qa["reason"] = manifest["quality"]["critical"]
            else:
                try:
                    flows = candidate_source(client, cache_index, "flows", symbol, first, FINAL)
                except (SourceError, FileNotFoundError) as error:
                    flows = cached_flow_prefix(cache_index, symbol, first, FINAL)
                    qa["flow_issue"] = str(error)
                    if isinstance(error, QuotaExceeded):
                        write_json(ROOT / "quota.json", {"symbol": symbol, "reason": str(error)})
                        client.offline = True
                if not flows:
                    qa.setdefault("flow_issue", "未取得原始法人足跡，保留缺值")
                item, manifest, member = issuer_parts(cfg, base, candidate, prices, dividends, reductions, flows,
                                                       refs[symbol], life, reviews, proposals, warm=repaired_prefix)
                if manifest["quality"]["critical"]:
                    raise ValueError("加入法人資料後未通過正規化")
                destination = save_snapshot(ROOT / "normalized" / symbol, item, manifest, authorized_end=FINAL)
                qa.update(result="accepted", membership=member, snapshot=destination.name,
                          counts=manifest["counts"], crosscheck=manifest["quality"]["twse_crosscheck"][symbol],
                          reference_sources=manifest["quality"]["reference_sources"])
        except QuotaExceeded as error:
            qa.update(result="deferred", reason=[str(error)])
            write_json(ROOT / "quota.json", {"symbol": symbol, "reason": str(error)})
            client.offline = True
        except (FileNotFoundError, SourceError, ValueError, KeyError, ArithmeticError) as error:
            qa["reason"] = [str(error)]
            if client.offline and ("Missing cached request" in str(error) or isinstance(error, FileNotFoundError)):
                qa["result"] = "deferred"
        if earlier.get("result") == "accepted" and qa["result"] != "accepted":
            qa = earlier
        state[symbol] = qa
        write_json(ROOT / "universe_checkpoint.json", state)
        if i % 10 == 0:
            print(f"V3.2 universe {i}/{len(selected)}; new accepted {sum(x['result']=='accepted' for x in state.values())}",
                  flush=True)
    return state, candidate_book, source_errors


def merge_accepted(base, state):
    bars, flows, actions, status = (dict(getattr(base, name)) for name in ("bars", "flows", "actions", "status"))
    original, memberships = list(base.symbols), list(base.memberships)
    new = sorted(symbol for symbol, row in state.items() if row["result"] == "accepted")
    for symbol in new:
        snapshot = ROOT / "normalized" / symbol / state[symbol]["snapshot"]
        market, manifest = read_snapshot(snapshot, authorized_end=FINAL)
        if market.symbols != (symbol,) or manifest["quality"]["critical"] or symbol in original:
            raise ValueError(f"Invalid accepted V3.2 snapshot: {symbol}")
        for target, name in zip((bars, flows, actions, status), ("bars", "flows", "actions", "status"), strict=True):
            target.update(getattr(market, name))
        memberships.extend(market.memberships)
    return Market(base.calendar, tuple(original + new), bars, flows, base.index, base.benchmark, actions,
                  status, tuple(memberships))
