"""Public HTTP sources with immutable raw payloads and resumable requests."""

from datetime import date, datetime, timezone
from hashlib import sha256
from http.client import HTTPException
import json
import logging
import os
from pathlib import Path
import sqlite3
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

import pyarrow as pa
import pyarrow.parquet as pq

FINMIND = "https://api.finmindtrade.com/api/v4/data"
TWSE = "https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY"
LOG = logging.getLogger(__name__)


def atomic(path: Path, payload: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(payload)
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def write_json(path: Path, payload):
    atomic(path, json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8"))


def read_token() -> str:
    token = os.environ.get("FINMIND_TOKEN")
    if token is not None:
        return token.strip()
    path = Path(".env")
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "FINMIND_TOKEN":
                return value.strip().strip("\"'")
    return ""


class SourceError(RuntimeError):
    pass


class QuotaExceeded(SourceError):
    pass


class Client:
    def __init__(self, root: Path, cfg, *, refresh=False, offline=False):
        self.root = root
        self.refresh = refresh
        self.offline = offline
        self.interval = cfg.data.request_interval_seconds
        self.retries = cfg.data.retries
        self.token = read_token()
        self.quota = min(600 if self.token else 300, cfg.data.maximum_requests_per_hour)
        self.used: list[dict] = []

    def reserve(self, endpoint):
        host = urlparse(endpoint).hostname
        self.root.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.root / "request-budget.sqlite") as db:
            db.execute("CREATE TABLE IF NOT EXISTS requests (host TEXT, at REAL)")
            while True:
                db.execute("BEGIN IMMEDIATE")
                now = time.time()
                db.execute("DELETE FROM requests WHERE at <= ?", (now - 3600,))
                count, latest = db.execute(
                    "SELECT COUNT(*), MAX(at) FROM requests WHERE host = ?", (host,)
                ).fetchone()
                if endpoint == FINMIND and count >= self.quota:
                    raise QuotaExceeded("Local FinMind hourly quota exhausted. Cached requests can be resumed.")
                delay = max(0.0, max(1.0, self.interval) - (now - latest)) if latest else 0
                if not delay:
                    db.execute("INSERT INTO requests VALUES (?, ?)", (host, now))
                    db.commit()
                    return
                db.commit()
                time.sleep(delay)

    def parquet_rows(self, checksum, rows):
        if not rows or not all(isinstance(row, dict) for row in rows):
            return rows
        file = self.root / "parquet_shards" / f"{checksum}.parquet"
        digest = file.with_suffix(".sha256")
        if file.exists() and digest.exists():
            try:
                payload = file.read_bytes()
                if sha256(payload).hexdigest() == digest.read_text(encoding="ascii"):
                    cached = pq.ParquetFile(pa.BufferReader(payload)).read()
                    if cached.schema.metadata.get(b"raw_sha256") == checksum.encode():
                        return cached.to_pylist()
            except (OSError, pa.ArrowException, AttributeError):
                pass
        # JSON stays authoritative, including the difference between an absent
        # field and a null when a dataset changes schema within one response.
        if any(row.keys() != rows[0].keys() for row in rows):
            return rows
        try:
            table = pa.Table.from_pylist(rows).replace_schema_metadata({b"raw_sha256": checksum.encode()})
            sink = pa.BufferOutputStream()
            pq.write_table(table, sink)
            payload = sink.getvalue().to_pybytes()
            atomic(file, payload)
            atomic(digest, sha256(payload).hexdigest().encode("ascii"))
        except (pa.ArrowException, TypeError):
            return rows
        return rows

    def fetch(self, endpoint, params, parse):
        request_id = sha256(json.dumps([endpoint, params], sort_keys=True).encode()).hexdigest()
        pointer = self.root / "requests" / f"{request_id}.json"
        if pointer.exists() and not self.refresh:
            meta = json.loads(pointer.read_bytes())
            raw = (self.root / "blobs" / f"{meta['sha256']}.json").read_bytes()
            if sha256(raw).hexdigest() != meta["sha256"]:
                raise SourceError(f"Cached payload hash mismatch: {request_id}")
            rows = parse(json.loads(raw))
        else:
            if self.offline:
                raise SourceError(f"Missing cached request {params}")
            LOG.info("%s %s", endpoint, params)
            raw, rows = self.download(endpoint, params, parse)
            hash_ = sha256(raw).hexdigest()
            atomic(self.root / "blobs" / f"{hash_}.json", raw)
            meta = dict(source=endpoint, parameters=params, sha256=hash_, rows=len(rows),
                        fetched_at=datetime.now(timezone.utc).isoformat())
            write_json(pointer, meta)
        self.used.append(meta)
        return self.parquet_rows(meta["sha256"], rows) if endpoint == FINMIND else rows

    def download(self, endpoint, params, parse):
        headers = {"User-Agent": "twquant-phase1/0.1 (academic dataset verification)"}
        request = Request(endpoint + "?" + urlencode(params), headers=headers)
        if endpoint == FINMIND and self.token:
            request.add_unredirected_header("Authorization", f"Bearer {self.token}")
        for attempt in range(self.retries + 1):
            self.reserve(endpoint)
            try:
                with urlopen(request, timeout=20) as response:
                    if self.token and endpoint == FINMIND and not response.geturl().startswith(FINMIND + "?"):
                        raise SourceError("Unexpected FinMind redirect")
                    raw = response.read()
                return raw, parse(json.loads(raw))
            except HTTPError as error:
                if endpoint == FINMIND and error.code == 402:
                    raise QuotaExceeded("FinMind returned HTTP 402; resume after the hourly quota resets")
                detail = f"HTTP {error.code}"
                retryable = error.code in {429, 500, 502, 503, 504}
                retry_after = error.headers.get("Retry-After", "")
            except (URLError, TimeoutError, HTTPException, json.JSONDecodeError) as error:
                detail = type(error).__name__
                retryable = True
                retry_after = ""
            if not retryable or attempt == self.retries:
                raise SourceError(f"{endpoint} {params}: {detail}")
            delay = max(2 ** attempt, int(retry_after) if retry_after.isdigit() else 0)
            if delay > 60:
                raise SourceError(f"{endpoint} {params}: provider asks to retry later")
            time.sleep(delay)
        raise AssertionError("Retry loop finished without result")

    def finmind(self, dataset, symbol, start: date, end: date, *, guard="date"):
        from .config import DEVELOPMENT_START, HOLDOUT
        earliest = (date(2014, 2, 1) if dataset == "TaiwanStockMonthRevenue" and symbol
                    else DEVELOPMENT_START)
        if not earliest <= start <= end < HOLDOUT:
            raise ValueError("FinMind requests must remain in the development period")
        params = dict(dataset=dataset, start_date=str(start), end_date=str(end))
        if symbol:
            params["data_id"] = symbol

        def parse(body):
            if str(body.get("status")) == "402":
                raise QuotaExceeded("FinMind returned application status 402")
            if int(body.get("status", 0)) != 200 or not isinstance(body.get("data"), list):
                raise SourceError(f"FinMind {dataset}: application status {body.get('status', 'missing')}")
            rows = body["data"]
            if guard and any(row.get(guard) and str(row[guard])[:10] > str(end) for row in rows):
                raise SourceError(f"{dataset} returned rows beyond the request; payload withheld")
            if symbol and any(str(row["stock_id"]) != symbol for row in rows if "stock_id" in row):
                raise SourceError(f"{dataset}: response symbol mismatch")
            return rows

        return self.fetch(FINMIND, params, parse)

    def twse(self, symbol, month: date):
        params = dict(date=month.strftime("%Y%m01"), stockNo=symbol, response="json")

        def parse(body):
            if body.get("stat") != "OK" or not isinstance(body.get("data"), list):
                raise SourceError("TWSE monthly daily-price response unavailable")
            return body["data"]

        return self.fetch(TWSE, params, parse)
