"""Reconcile dated paid rights offerings without electing to subscribe in replay."""

from datetime import date, datetime, time
import re
from urllib.parse import urlencode

from data_collector.v32_universe import ROOT, HistoricalExchangeClient, exchange_evidence, load_json, read_table
from scripts.collect_exchange_references import TWSE_DETAIL
from twquant.market import ZERO, dec
from twquant.sources import SourceError, write_json


UNRESOLVED = re.compile(r"^(\d{4}) (\d{4}-\d{2}-\d{2}): unresolved corporate action")


def twse_terms(body, symbol):
    rows = body.get("data", [])
    fields = body.get("fields", [])
    expected = {2: "除息", 4: "每千股無償配股", 6: "現金增資", 7: "每股認購金額"}
    if (str(body.get("stat")).lower() != "ok" or len(rows) != 1 or rows[0][0].strip() != symbol
            or len(fields) <= max(expected) or any(label not in fields[i] for i, label in expected.items())):
        raise ValueError("TWSE detail has unexpected issuer or columns")
    return {key: dec(rows[0][i].split()[0].replace(",", "")) for key, i in (
        ("cash_per_share", 2), ("shares_per_thousand", 4), ("paid_share_total", 6), ("subscription_price", 7))}


def paid_notice(records, symbol, day):
    matches = set()
    for row in records:
        if str(row["stock_id"]) != symbol or row.get("StockExDividendTradingDate") != str(day):
            continue
        if (dec(row["StockEarningsDistribution"]) != 0 or dec(row["StockStatutorySurplus"]) != 0
                or dec(row["TotalNumberOfCashCapitalIncrease"]) <= 0 or dec(row["CashIncreaseSubscriptionpRrice"]) <= 0):
            return None
        cash = dec(row["CashEarningsDistribution"]) + dec(row["CashStatutorySurplus"])
        if cash < ZERO or cash and row.get("CashExDividendTradingDate") != str(day):
            return None
        announced = datetime.combine(date.fromisoformat(row["AnnouncementDate"]), time.fromisoformat(row["AnnouncementTime"]))
        paid = date.fromisoformat(row["CashDividendPaymentDate"]) if cash else None
        if announced.date() >= day or paid and paid < day:
            return None
        matches.add((cash, paid, dec(row["TotalNumberOfCashCapitalIncrease"]),
                     dec(row["CashIncreaseSubscriptionpRrice"]), announced))
    terms = {values[:-1] for values in matches}
    return max(matches, key=lambda values: values[-1]) if len(terms) == 1 else None


def reviewed_action(reference, exchange_terms, notice, detail_source):
    cash, paid, issuance, subscription_price, announced = notice
    if (dec(exchange_terms["shares_per_thousand"]) != ZERO
            or dec(exchange_terms["paid_share_total"]) != issuance
            or abs(dec(exchange_terms["cash_per_share"]) - cash) > dec(".01")
            or dec(exchange_terms.get("subscription_price", subscription_price)) != subscription_price):
        raise ValueError("Official and issuer terms differ or include free shares")
    return dict(session=reference["date"], symbol=reference["stock_id"], kind="rights_offering",
                reference=reference["reference"], lower=reference["lower"], upper=reference["upper"],
                cash_per_old=str(cash), pay_date=str(paid) if paid else None, announced_at=announced.isoformat(),
                source=f"{reference['source']} | {detail_source} | FinMind TaiwanStockDividend issuer filing")


def review_missing_rights(cfg, *, offline=False):
    _, quotes, _ = exchange_evidence(cfg, offline=offline)
    references = {(row["stock_id"], row["date"]): row for row in quotes}
    checkpoint = load_json(ROOT / "universe_checkpoint.json", {})
    target = ROOT / "reviewed.json"
    review = load_json(target, {})
    actions = {(r["symbol"], r["session"]): r for r in review.get("actions", [])}
    client = HistoricalExchangeClient(cfg, offline=offline)
    flagged = {(m[1], m[2]) for row in checkpoint.values() if row["result"] == "excluded"
               for issue in row["reason"] if (m := UNRESOLVED.match(issue))}
    statements = {}
    for symbol, day in sorted(flagged):
        reference = references.get((symbol, day))
        if reference is None or (symbol, day) in actions:
            continue
        try:
            if symbol not in statements:
                paths = sorted((ROOT / "issuers" / symbol).glob("dividends-*.parquet"))
                statements[symbol] = [row for path in paths for row in read_table(path)]
            notice = paid_notice(statements[symbol], symbol, date.fromisoformat(day))
            if notice is None:
                continue
            detail_source = reference["source"]
            terms = reference
            if reference["market"] == "TWSE":
                params = dict(STK_NO=symbol, T1=day.replace("-", ""), response="json")
                terms = client.fetch(TWSE_DETAIL, params, lambda body: twse_terms(body, symbol))
                detail_source = TWSE_DETAIL + "?" + urlencode(params)
            action = reviewed_action(reference, terms, notice, detail_source)
        except (ArithmeticError, FileNotFoundError, KeyError, ValueError, SourceError) as error:
            print(f"Rights unresolved {symbol} {day}: {error}", flush=True)
            continue
        actions[symbol, day] = action
        review["actions"] = list(actions.values())
        write_json(target, review)
        print(f"Paid rights reconciled {symbol} {day}", flush=True)
