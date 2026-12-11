"""Exercise a running HTTP server and its separate worker using synthetic DEMO data."""

import argparse
import json
import time
from datetime import datetime
from decimal import Decimal
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def request_json(url, body=None, expected=200):
    data = json.dumps(body).encode() if body is not None else None
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        response = urlopen(request, timeout=10)
    except HTTPError as error:
        response = error
    with response:
        body = response.read()
        assert response.status == expected, f"{request.get_method()} {url}: {response.status} {body!r}"
        return json.loads(body)


def check_server(base, read_only):
    with urlopen(f"{base}/", timeout=10) as dashboard:
        assert dashboard.headers.get_content_type() == "text/html"
        assert b"<html" in dashboard.read().lower()
    assert request_json(f"{base}/health")["status"] == "ok"

    day = "2026-12-01"
    for minute, version, close, count in (("18:30", 1, 99, 0), ("18:45", 2, 101, 1)):
        cutoff = {"trading_date": day, "as_of": f"{day}T{minute}:00+05:30"}
        query = urlencode(cutoff)
        screen = request_json(f"{base}/replay?{query}")
        [selected] = screen["decisions"]
        assert selected["symbol"] == "DEMO" and selected["source_revision"] == version
        assert Decimal(selected["close_price"]) == close and len(screen["alerts"]) == count
        if count:
            assert screen["alerts"] == [selected]
        history = request_json(f"{base}/revisions/DEMO?{query}")
        assert [r["source_revision"] for r in history] == list(range(1, version + 1))
        print(f"{minute} IST: revision {version}, INR {close}, {count} alerts")

    if read_only:
        assert request_json(f"{base}/capabilities")["write_mode"] == "disabled"
        request_json(f"{base}/jobs", cutoff, expected=403)
        duplicate = dict(symbol="DEMO", trading_date=day, source_revision=1, close_price="99.00")
        request_json(f"{base}/revisions", duplicate, expected=403)
        print("Read-only mode: revision and job submissions returned HTTP 403")
        return

    job = request_json(f"{base}/jobs", cutoff, expected=202)
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        job = request_json(f"{base}/jobs/{job['id']}")
        if job["status"] == "succeeded":
            result = job["result"]
            assert result["trading_date"] == screen["trading_date"]
            assert datetime.fromisoformat(result["as_of"]) == datetime.fromisoformat(screen["as_of"])
            assert result["decisions"] == screen["decisions"] and result["alerts"] == screen["alerts"]
            print("Worker completed the replay and matched the synchronous result")
            return
        assert job["status"] in ("queued", "running"), job
        time.sleep(0.25)
    raise TimeoutError(f"Job {job['id']} stayed {job['status']} for 45 seconds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--read-only", action="store_true")
    args = parser.parse_args()
    check_server(args.base_url.rstrip("/"), args.read_only)
