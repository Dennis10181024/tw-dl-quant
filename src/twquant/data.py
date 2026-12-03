"""Normalize provider responses into a frozen, auditable Parquet snapshot."""

from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import tempfile

import pyarrow as pa
import pyarrow.parquet as pq

from .config import HOLDOUT
from .market import Action, Bar, Flow, Market, Membership, dec, limits
from .sources import write_json


def session_key(row):
    return date.fromisoformat(row["date"][:10]), str(row["stock_id"])


def unique(rows, key, name):
    result = {}
    for row in rows:
        index = key(row)
        if index in result:
            raise ValueError(f"{name}: duplicate key {index}")
        result[index] = row
    return result


def in_window(rows, start, end):
    return [row for row in rows if start <= date.fromisoformat(row["date"][:10]) <= end]


def action_from_record(row) -> Action:
    fields = row.copy()
    for name in ("session", "pay_date", "delivery_date"):
        if fields.get(name):
            fields[name] = date.fromisoformat(fields[name])
    fields["announced_at"] = datetime.fromisoformat(fields["announced_at"])
    for name in ("reference", "cash_per_old", "shares_per_old"):
        if name in fields:
            fields[name] = dec(fields[name])
    fields.pop("source", None)
    return Action(**fields)


def normalize(cfg, tables, crosscheck, manifest, reviewed=None):
    start, end = (date.fromisoformat(manifest[k]) for k in ("start", "end"))
    cfg.check(start, end)
    symbols = tuple(manifest["symbols"])
    review = reviewed or {}
    calendar = tuple(sorted(unique(in_window(tables.get("calendar", []), start, end),
                                   lambda row: date.fromisoformat(row["date"]), "calendar")))
    if not calendar:
        raise ValueError("No provider exchange calendar")
    days = set(calendar)
    missing = Counter()
    issues = []
    critical = []

    def keyed(name, key=session_key):
        return unique(in_window(tables.get(name, []), start, end), key, name)

    price_rows = keyed("prices")
    flow_rows = keyed("flows", lambda row: (*session_key(row), row["name"]))
    bound_rows = keyed("limits")
    ex = keyed("dividend_results")
    reductions = keyed("capital_reductions")
    announcements = defaultdict(list)
    changed_shares = set(reductions)
    for row in tables.get("dividends", []):
        cash_day, stock_day = (row.get(k) for k in ("CashExDividendTradingDate", "StockExDividendTradingDate"))
        if cash_day:
            announcements[date.fromisoformat(cash_day), str(row["stock_id"])].append(row)
        if stock_day:
            changed_shares.add((date.fromisoformat(stock_day), str(row["stock_id"])))
    actions = {}
    for row in review.get("actions", []):
        if not row.get("source"):
            raise ValueError("Reviewed action requires source provenance")
        action = action_from_record(row)
        if start <= action.session <= end and action.symbol in symbols:
            key = action.session, action.symbol
            if key in actions:
                raise ValueError(f"Duplicate reviewed action {key}")
            actions[key] = action
    candidate_actions = set(ex) | set(announcements) | changed_shares
    for key in sorted(candidate_actions):
        day, symbol = key
        if not start <= day <= end or symbol not in symbols or key in actions:
            continue
        try:
            if key in changed_shares or key not in ex:
                raise ValueError("share change or missing exchange reference")
            rows = announcements[key]
            if len(rows) != 1:
                raise ValueError("missing or ambiguous issuer announcement")
            row = rows[0]
            payout = dec(row["CashEarningsDistribution"]) + dec(row["CashStatutorySurplus"])
            if payout <= 0 or abs(payout - dec(ex[key]["stock_and_cache_dividend"])) > dec("0.01"):
                raise ValueError("cash amount disagreement")
            date_time = row["AnnouncementDate"] + "T" + row["AnnouncementTime"]
            actions[key] = Action(day, symbol, datetime.fromisoformat(date_time),
                                  dec(ex[key]["reference_price"]), payout,
                                  date.fromisoformat(row["CashDividendPaymentDate"]))
        except (ValueError, KeyError, ArithmeticError) as error:
            critical.append(f"{symbol} {day}: unresolved corporate action ({error})")
    if any(day not in days for day, _ in actions):
        raise ValueError("Corporate action falls outside provider calendar")

    status = {}
    for row in review.get("status", []):
        if not row.get("source") or row["status"] not in {"halt", "delisted", "missing"}:
            raise ValueError("Invalid reviewed trading status or source")
        key = session_key(row)
        if key[0] in days and key[1] in symbols:
            if key in status:
                raise ValueError(f"Duplicate reviewed status {key}")
            status[key] = row["status"]
    memberships = []
    for row in review.get("memberships", []):
        if not row.get("source"):
            raise ValueError("Membership requires timestamp and source provenance")
        if row["symbol"] in symbols:
            memberships.append(Membership(
                row["symbol"], date.fromisoformat(row["first_session"]),
                date.fromisoformat(row["last_session"]) if row.get("last_session") else None,
                datetime.fromisoformat(row["known_at"]),
                datetime.fromisoformat(row["exit_announced_at"]) if row.get("exit_announced_at") else None,
            ))

    bars, flows = {}, {}
    previous = {}
    reference_sources = Counter()
    for day in calendar:
        for symbol in symbols:
            key = day, symbol
            row = price_rows.get(key)
            if row:
                prices = tuple(dec(row[name]) for name in ("open", "max", "min", "close"))
                if min(prices) <= 0 or int(row["Trading_Volume"]) == 0:
                    status.setdefault(key, "no_price")
                    row = None
            if row is None:
                reason = status.setdefault(key, "missing")
                missing[f"bar_{reason}"] += 1
                if reason == "missing":
                    critical.append(f"{symbol} {day}: missing raw bar without verified status")
                if key in actions:
                    previous[symbol] = actions[key].reference
                continue
            action, official = actions.get(key), bound_rows.get(key)
            override = None
            exempt = False
            if official:
                reference = dec(official["reference_price"])
                override = dec(official["limit_down"]), dec(official["limit_up"])
                exempt = override == (0, 0)
                override = None if exempt else override
                reference_sources["provider_limit_table"] += 1
            elif action:
                reference = action.reference
                if key in ex and ex[key].get("min_price", 0) and ex[key].get("max_price", 0):
                    override = dec(ex[key]["min_price"]), dec(ex[key]["max_price"])
                reference_sources["corporate_action"] += 1
            else:
                reference = previous.get(symbol)
                if reference is None:
                    # First loaded bar is warm-up. Same-day spread is not an open input.
                    missing["warmup_no_prior_close"] += 1
                    status[key] = "missing"
                    previous[symbol] = prices[3]
                    continue
                reference_sources["previous_close"] += 1
            try:
                bar = Bar(*prices, int(row["Trading_Volume"]), dec(row["Trading_money"]), reference,
                          exempt, datetime.combine(day, cfg.data.price_ready), override)
                lower, upper = bar.bounds(day)
                if bar.low < lower or bar.high > upper:
                    raise ValueError(f"OHLC beyond bounds {lower}/{upper}")
                if action and action.reference != bar.reference:
                    raise ValueError("official and action references differ")
                if (not action and not official and row.get("spread") is not None
                        and abs(prices[3] - dec(row["spread"]) - reference) > dec("0.01")):
                    raise ValueError("published spread implies a different opening reference")
                bars[key] = bar
            except (ValueError, ArithmeticError) as error:
                critical.append(f"{symbol} {day}: {error}")
                status[key] = "missing"
            previous[symbol] = prices[3]
            names = ["Foreign_Investor", "Investment_Trust", "Dealer_self", "Dealer_Hedging"]
            has_foreign_dealer = day >= date(2017, 12, 18)
            if has_foreign_dealer:
                names.append("Foreign_Dealer_Self")
            values = [flow_rows.get((*key, name)) for name in names]
            if any(item is None for item in values):
                missing["flow_incomplete"] += 1
            else:
                f, t, d1, d2, *dealer = (int(item["buy"]) - int(item["sell"]) for item in values)
                flows[key] = Flow(f + sum(dealer), t, d1 + d2, datetime.combine(day, cfg.data.institutional_ready))
    index = {d: (dec(row["close"]), datetime.combine(d, cfg.data.price_ready))
             for (d, _), row in keyed("index").items() if d in days and dec(row["close"]) > 0}
    benchmark = {d: dec(row["price"]) for (d, _), row in keyed("benchmark").items()
                 if d in days and dec(row["price"]) > 0}
    missing["index"] = len(days - index.keys())
    missing["benchmark"] = len(days - benchmark.keys())
    if missing["benchmark"]:
        critical.append("Incomplete TAIEX total-return benchmark")
    if any(day not in days for day, _ in price_rows):
        critical.append("Raw prices outside the exchange calendar")

    verified = {}
    for symbol in symbols:
        matches, mismatches = 0, []
        seen = set()
        for row in crosscheck.get(symbol, []):
            y, m, d = map(int, row[0].split("/"))
            day = date(y + 1911, m, d)
            if day in seen:
                raise ValueError(f"Duplicate TWSE date {symbol} {day}")
            seen.add(day)
            if not start <= day <= end:
                continue
            source = price_rows.get((day, symbol))
            if not source or any(
                dec(raw.replace(",", "")) != dec(source[name])
                for raw, name in zip(row[1:7], ("Trading_Volume", "Trading_money", "open", "max", "min", "close"))
                if raw != "--"
            ):
                mismatches.append(str(day))
            else:
                matches += 1
        verified[symbol] = dict(matches=matches, mismatches=mismatches)
        if not matches or mismatches:
            critical.append(f"{symbol}: TWSE monthly crosscheck missing or different")
    if not memberships:
        issues.append("Fixed debug universe selected today; survivorship bias remains")
    else:
        issues.append("Historical membership was imported; completeness still requires independent audit")
    issues.extend(["Halt/delisting/disposition histories require separate verified input",
                   "Institution timestamps are documented schedule assumptions, without vintage release archives"])
    manifest["quality"] = dict(critical=critical, issues=issues, missing=dict(missing),
                               reference_sources=dict(reference_sources), twse_crosscheck=verified)
    manifest["counts"] = dict(sessions=len(calendar), bars=len(bars), flows=len(flows),
                              actions=len(actions), index=len(index), benchmark=len(benchmark))
    market = Market(calendar, symbols, bars, flows, index, benchmark, actions, status, tuple(memberships))
    return market


def serialize(market):
    def records(table):
        return [dict(session=day, symbol=symbol, **asdict(value))
                for (day, symbol), value in sorted(table.items())]

    bars = records(market.bars)
    for row in bars:
        pair = row.pop("exchange_limits")
        row["exchange_lower"], row["exchange_upper"] = pair if pair else (None, None)
    adjusted, scale, previous = [], {}, {}
    for day in market.calendar:
        for symbol in market.symbols:
            key = day, symbol
            action = market.actions.get(key)
            if action and symbol in previous:
                scale[symbol] = scale.get(symbol, dec(1)) * previous[symbol] / action.reference
                previous[symbol] = action.reference
            bar = market.bars.get(key)
            if bar is not None:
                scale_now = scale.get(symbol, dec(1))
                adjusted.append(dict(session=day, symbol=symbol, scale=float(scale_now),
                                     **{name: float(getattr(bar, name) * scale_now)
                                        for name in ("open", "high", "low", "close")}))
                previous[symbol] = bar.close
    return {
        "calendar": [dict(session=day) for day in market.calendar],
        "bars_raw": bars, "bars_causal": adjusted, "flows": records(market.flows),
        "index": [dict(session=d, close=p, available_at=t) for d, (p, t) in sorted(market.index.items())],
        "benchmark": [dict(session=d, close=p) for d, p in sorted(market.benchmark.items())],
        "actions": [asdict(value) for _, value in sorted(market.actions.items())],
        "status": [dict(session=d, symbol=s, status=v) for (d, s), v in sorted(market.status.items())],
        "memberships": [asdict(value) for value in market.memberships],
    }


def save_snapshot(root: Path, market: Market, manifest: dict) -> Path:
    payload = json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode()
    snapshot = sha256(payload).hexdigest()[:20]
    destination = root / snapshot
    root.mkdir(parents=True, exist_ok=True)
    if (destination / "manifest.json").exists():
        read_snapshot(destination)
        write_json(root / "latest.json", {"snapshot": snapshot})
        return destination
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage = Path(temp) / snapshot
        stage.mkdir()
        tables = {}
        for name, records in serialize(market).items():
            path = stage / f"{name}.parquet"
            pq.write_table(pa.Table.from_pylist(records), path)
            tables[name] = {"rows": len(records), "sha256": sha256(path.read_bytes()).hexdigest()}
        manifest = dict(manifest, snapshot=snapshot, schema_version=1, parquet=tables)
        write_json(stage / "manifest.json", manifest)
        stage.replace(destination)
    write_json(root / "latest.json", {"snapshot": snapshot})
    return destination


def read_snapshot(path: Path):
    manifest = json.loads((path / "manifest.json").read_bytes())
    if (manifest["schema_version"] != 1 or date.fromisoformat(manifest["end"]) >= HOLDOUT):
        raise ValueError("Unsupported or sealed snapshot")
    tables = {}
    for name, record in manifest["parquet"].items():
        file = path / f"{name}.parquet"
        if sha256(file.read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError(f"Parquet checksum mismatch: {file}")
        tables[name] = pq.ParquetFile(file).read().to_pylist()

    def read_bars():
        for row in tables["bars_raw"]:
            d, s = row.pop("session"), row.pop("symbol")
            low, high = row.pop("exchange_lower"), row.pop("exchange_upper")
            yield (d, s), Bar(**row, exchange_limits=(low, high) if low is not None else None)

    market = Market(
        tuple(row["session"] for row in tables["calendar"]), tuple(manifest["symbols"]),
        dict(read_bars()),
        {(row.pop("session"), row.pop("symbol")): Flow(**row) for row in tables["flows"]},
        {row["session"]: (row["close"], row["available_at"]) for row in tables["index"]},
        {row["session"]: row["close"] for row in tables["benchmark"]},
        {(row["session"], row["symbol"]): Action(**row) for row in tables["actions"]},
        {(row["session"], row["symbol"]): row["status"] for row in tables["status"]},
        tuple(Membership(**row) for row in tables["memberships"]),
    )
    return market, manifest
