"""Normalize provider responses into a frozen, auditable Parquet snapshot."""

from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

from .config import DEVELOPMENT_START, HOLDOUT
from .market import Action, Bar, Flow, Market, Membership, dec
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
    for name in ("session", "pay_date", "delivery_date", "fractional_pay_date"):
        if fields.get(name):
            fields[name] = date.fromisoformat(fields[name])
    fields["announced_at"] = datetime.fromisoformat(fields["announced_at"])
    for name in ("reference", "cash_per_old", "shares_per_old", "lower", "upper", "fractional_price",
                 "merger_tax_rate"):
        if fields.get(name) is not None:
            fields[name] = dec(fields[name])
    fields.pop("source", None)
    fields.pop("fractional_source", None)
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
    rescheduling = {}
    for row in review.get("reschedules", []):
        old, symbol = session_key(row)
        if symbol not in symbols or not start <= old <= end:
            continue
        new = date.fromisoformat(row["effective"])
        if (not row.get("source") or old in days or new != next((d for d in calendar if d > old), None)
                or (old, symbol) in rescheduling):
            raise ValueError(f"Invalid exchange cancellation and rescheduled day: {old} {symbol}")
        rescheduling[old, symbol] = new, symbol

    def effective(key):
        return rescheduling.get(key, key)

    ex = {}
    for key, row in sorted(keyed("dividend_results").items()):
        ex[effective(key)] = row
    reductions = keyed("capital_reductions")
    references = {}
    for row in review.get("references", []):
        if not row.get("source") or (row.get("lower") is None) != (row.get("upper") is None):
            raise ValueError("Reviewed opening reference requires provenance and a complete price band")
        key = effective(session_key(row))
        if key[0] in days and key[1] in symbols:
            if key in references and dec(row["reference"]) != dec(references[key]["reference"]):
                raise ValueError(f"Conflicting reviewed opening reference {key}")
            references[key] = row
    for row in review.get("reschedules", []):
        key = session_key(row)
        if key in rescheduling:
            new_key = rescheduling[key]
            values = references.get(new_key, {})
            if row.get("reference") is not None and values and dec(row["reference"]) != dec(values["reference"]):
                raise ValueError(f"Rescheduled reference differs from exchange archive: {new_key}")
            references[new_key] = values | row | {"ignore_spread": True}
    announcements = defaultdict(list)
    changed_shares = set(reductions)
    provider_dates = {
        effective((date.fromisoformat(row[field]), str(row["stock_id"]))) for row in tables.get("dividends", [])
        for field in ("CashExDividendTradingDate", "StockExDividendTradingDate") if row.get(field)
    }
    other_notices = []
    for row in review.get("issuer_notices", []):
        if not row["source"].startswith("https://mopsov.twse.com.tw/"):
            raise ValueError("Alternate issuer notices must identify an official MOPS archive")
        if any(row.get(name) and not cfg.admits_session(date.fromisoformat(row[name][:10]))
               for name in ("AnnouncementDate", "CashExDividendTradingDate", "StockExDividendTradingDate")):
            raise ValueError("Alternate issuer declaration contains a sealed event")
        event_dates = {row[key] for key in ("CashExDividendTradingDate", "StockExDividendTradingDate")
                       if row.get(key)}
        if event_dates and not any(effective((date.fromisoformat(day), row["stock_id"])) in provider_dates
                                   for day in event_dates):
            other_notices.append(row)
    for row in [*tables.get("dividends", []), *other_notices]:
        cash_day, stock_day = (row.get(k) for k in ("CashExDividendTradingDate", "StockExDividendTradingDate"))
        if cash_day:
            announcements[effective((date.fromisoformat(cash_day), str(row["stock_id"])))].append(row)
        if stock_day:
            changed_shares.add(effective((date.fromisoformat(stock_day), str(row["stock_id"]))))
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
    excluded_actions = {}
    for row in review.get("excluded_actions", []):
        if not row.get("source") or not row.get("reason"):
            raise ValueError("Exclusion requires provenance and a reason")
        key = session_key(row)
        if key in excluded_actions or key in actions:
            raise ValueError(f"Contradictory action review {key}")
        if key[0] in days and key[1] in symbols:
            excluded_actions[key] = row["reason"]
    published_actions = {key for key, row in references.items() if row.get("category")}
    candidate_actions = set(ex) | set(announcements) | changed_shares | published_actions
    for key in sorted(candidate_actions):
        day, symbol = key
        if not start <= day <= end or symbol not in symbols or key in actions or key in excluded_actions:
            continue
        if day not in days:
            critical.append(f"{symbol} {day}: corporate announcement references a non-session; check rescheduling")
            continue
        try:
            reference = references.get(key)
            if (reference and reference.get("paid_share_total") is not None
                    and dec(reference["paid_share_total"]) > 0
                    and dec(reference.get("cash_per_share", -1)) == 0
                    and dec(reference.get("shares_per_thousand", -1)) == 0):
                actions[key] = Action(day, symbol, None, dec(reference["reference"]),
                                      kind="rights_offering", lower=dec(reference["lower"]),
                                      upper=dec(reference["upper"]))
                continue
            if key in changed_shares or (key not in ex and reference is None):
                raise ValueError("share change or missing exchange reference")
            rows = announcements[key]
            terms = {(row["CashEarningsDistribution"], row["CashStatutorySurplus"],
                      row["CashDividendPaymentDate"]) for row in rows}
            if len(terms) != 1:
                raise ValueError("missing or ambiguous issuer announcement")
            row = max(rows, key=lambda item: (item["AnnouncementDate"], item["AnnouncementTime"]))
            payout = dec(row["CashEarningsDistribution"]) + dec(row["CashStatutorySurplus"])
            expected = reference.get("cash_per_share") if reference else None
            if expected is None:
                expected = ex.get(key, {}).get("stock_and_cache_dividend")
            if expected is None or payout <= 0 or abs(payout - dec(expected)) > dec("0.01"):
                raise ValueError("cash amount disagreement")
            date_time = row["AnnouncementDate"] + "T" + row["AnnouncementTime"]
            actions[key] = Action(day, symbol, datetime.fromisoformat(date_time),
                                  dec(reference["reference"] if reference else ex[key]["reference_price"]), payout,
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
    by_symbol = defaultdict(list)
    overrides = {row["symbol"] for row in review.get("memberships", [])}
    membership_docs = [row for row in manifest.get("memberships", []) if row["symbol"] not in overrides]
    for row in [*membership_docs, *review.get("memberships", [])]:
        if not row.get("source"):
            raise ValueError("Membership requires timestamp and source provenance")
        if row["symbol"] in symbols:
            memberships.append(Membership(
                row["symbol"], date.fromisoformat(row["first_session"]),
                date.fromisoformat(row["last_session"]) if row.get("last_session") else None,
                datetime.fromisoformat(row["known_at"]),
                datetime.fromisoformat(row["exit_announced_at"]) if row.get("exit_announced_at") else None,
            ))
            by_symbol[row["symbol"]].append(memberships[-1])

    bars, flows = {}, {}
    previous = {}
    reference_sources = Counter()
    for day in calendar:
        for symbol in symbols:
            key = day, symbol
            row = price_rows.get(key)
            if status.get(key) in {"halt", "delisted"}:
                if row and min(dec(row[name]) for name in ("open", "max", "min", "close")) > 0:
                    critical.append(f"{symbol} {day}: provider price contradicts reviewed {status[key]}")
                row = None
            if row:
                prices = tuple(dec(row[name]) for name in ("open", "max", "min", "close"))
                if min(prices) <= 0 or int(row["Trading_Volume"]) == 0:
                    status.setdefault(key, "no_price")
                    row = None
            if row is None:
                known = by_symbol.get(symbol)
                if known and not any(item.eligible(datetime.combine(day, time(21, 30))) for item in known):
                    status.setdefault(key, "outside_membership")
                reason = status.setdefault(key, "missing")
                missing[f"bar_{reason}"] += 1
                if reason == "missing":
                    critical.append(f"{symbol} {day}: missing raw bar without verified status")
                if key in actions:
                    previous[symbol] = actions[key].reference
                continue
            action, official, audited = actions.get(key), bound_rows.get(key), references.get(key)
            override = None
            exempt = False
            if audited:
                reference = dec(audited["reference"])
                if audited.get("lower") is not None:
                    override = dec(audited["lower"]), dec(audited["upper"])
                exempt = audited.get("limit_exempt", False)
                reference_sources["reviewed_open_reference"] += 1
            elif official:
                reference = dec(official["reference_price"])
                override = dec(official["limit_down"]), dec(official["limit_up"])
                exempt = override == (0, 0)
                override = None if exempt else override
                reference_sources["provider_limit_table"] += 1
            elif action:
                reference = action.reference
                if action.lower is not None:
                    override = action.lower, action.upper
                elif key in ex and ex[key].get("min_price", 0) and ex[key].get("max_price", 0):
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
                if (not action and not official and not (audited and audited.get("ignore_spread"))
                        and row.get("spread") is not None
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
        eligible = by_symbol.get(symbol)
        if eligible and not any(item.eligible(datetime.combine(day, time(21, 30)))
                                for day in calendar for item in eligible):
            verified[symbol] = dict(matches=0, mismatches=[], inactive=True)
            continue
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
            critical.append(f"{symbol}: exchange OHLCV crosscheck missing or different")
    if not memberships:
        issues.append("Fixed debug universe selected today; survivorship bias remains")
    else:
        issues.append("Historical membership was imported; completeness still requires independent audit")
    issues.extend(["Halt/delisting/disposition histories require separate verified input",
                   "Institution timestamps are documented schedule assumptions, without vintage release archives"])
    manifest["quality"] = dict(critical=critical, issues=issues, missing=dict(missing),
                               reference_sources=dict(reference_sources), twse_crosscheck=verified,
                               excluded_actions=len(excluded_actions),
                               public_issuer_notices_used=len(other_notices),
                               rescheduled_ex_dates=len(rescheduling))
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
        "status": [dict(session=d, symbol=s, status=v, is_tradable=market.is_tradable(d, s))
                   for (d, s), v in sorted(market.status.items())],
        "memberships": [asdict(value) for value in market.memberships],
    }


def save_snapshot(root: Path, market: Market, manifest: dict, *, authorized_end=None) -> Path:
    payload = json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode()
    snapshot = sha256(payload).hexdigest()[:20]
    destination = root / snapshot
    root.mkdir(parents=True, exist_ok=True)
    if (destination / "manifest.json").exists():
        read_snapshot(destination, authorized_end=authorized_end)
        write_json(root / "latest.json", {"snapshot": snapshot})
        return destination
    # A private TemporaryDirectory applies an owner-only DACL on Windows.
    # Snapshots need the workspace ACL so offline and approved HTTP runs agree.
    stage = root / f".snapshot-{uuid4().hex}"
    stage.mkdir()
    try:
        tables = {}
        for name, records in serialize(market).items():
            path = stage / f"{name}.parquet"
            pq.write_table(pa.Table.from_pylist(records), path)
            tables[name] = {"rows": len(records), "sha256": sha256(path.read_bytes()).hexdigest()}
        manifest = dict(manifest, snapshot=snapshot, schema_version=1, parquet=tables)
        write_json(stage / "manifest.json", manifest)
        try:
            stage.rename(destination)
        except FileExistsError:
            read_snapshot(destination, authorized_end=authorized_end)
    finally:
        if stage.exists():
            for file in stage.iterdir():
                file.unlink()
            stage.rmdir()
    write_json(root / "latest.json", {"snapshot": snapshot})
    return destination


def read_snapshot(path: Path, *, authorized_end=None):
    manifest = json.loads((path / "manifest.json").read_bytes())
    cutoff = HOLDOUT - timedelta(days=1) if authorized_end is None else authorized_end
    if manifest["schema_version"] != 1 or date.fromisoformat(manifest["end"]) > cutoff:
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

    calendar = tuple(row["session"] for row in tables["calendar"])
    if not calendar or calendar[0] < DEVELOPMENT_START or calendar[-1] > cutoff:
        raise ValueError("Snapshot calendar contains data outside the development period")
    market = Market(
        calendar, tuple(manifest["symbols"]),
        dict(read_bars()),
        {(row.pop("session"), row.pop("symbol")): Flow(**row) for row in tables["flows"]},
        {row["session"]: (row["close"], row["available_at"]) for row in tables["index"]},
        {row["session"]: row["close"] for row in tables["benchmark"]},
        {(row["session"], row["symbol"]): Action(**row) for row in tables["actions"]},
        {(row["session"], row["symbol"]): row["status"] for row in tables["status"]},
        tuple(Membership(**row) for row in tables["memberships"]),
    )
    return market, manifest
