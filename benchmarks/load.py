"""Run bounded, concurrent HTTP ingestion against a local InfraPilot instance."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from http.cookiejar import CookieJar
import json
from math import ceil
from statistics import median
from time import monotonic, sleep, time_ns
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen
from uuid import uuid4


def request(url, path, body=None, *, key=None, opener=None):
    headers = {"Accept": "application/json", "Origin": url}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, separators=(",", ":")).encode()
    outgoing = Request(url + path, data=data, headers=headers)
    open_request = opener.open if opener else urlopen
    with open_request(outgoing, timeout=10) as response:
        return json.load(response)


def make_events(offset, count, services, run_id):
    timestamp = time_ns() // 1_000_000
    return [{"id": f"load-{run_id}-{index}", "service": services[index % len(services)],
             "ts": timestamp, "kind": "metric", "name": "latency_ms", "value": 22 + index % 25}
            for index in range(offset, offset + count)]


def run(url, count, batch, workers, processing_timeout):
    opener = build_opener(HTTPCookieProcessor(CookieJar()))
    request(url, "/api/auth/demo", {}, opener=opener)
    overview = request(url, "/api/overview", opener=opener)
    before = overview["usage"]["processed_events"]
    services = [service.get("id") or service["slug"] for service in overview["services"]]
    key = request(url, "/api/keys", {}, opener=opener)["key"]
    run_id = uuid4().hex[:14]

    def submit(events):
        started = monotonic()
        for attempt in range(12):
            try:
                result = request(url, "/api/ingest", {"events": events}, key=key)
                return result, 1000 * (monotonic() - started), attempt
            except HTTPError as error:
                if error.code not in (429, 503) or attempt == 11:
                    raise
                error.close()
            except URLError:
                if attempt == 11:
                    raise
            sleep(min(1, .05 * 2 ** attempt))
        raise RuntimeError("Ingestion retry budget exhausted")

    def post(offset):
        return submit(make_events(offset, min(batch, count - offset), services, run_id))

    started = monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        responses = list(pool.map(post, range(0, count, batch)))
    ingest_seconds = monotonic() - started
    accepted = sum(result["accepted"] for result, _, _ in responses)
    duplicates = sum(result["duplicates"] for result, _, _ in responses)
    latencies = sorted(latency for _, latency, _ in responses)
    replay, _, replay_retries = submit(make_events(0, min(batch, count), services, run_id))
    if accepted + duplicates != count or replay["accepted"] != 0 or replay["duplicates"] != min(batch, count):
        raise RuntimeError("Unexpected acceptance totals or duplicate replay result")

    deadline = monotonic() + processing_timeout
    while True:
        processed = request(url, "/api/overview", opener=opener)["usage"]["processed_events"] - before
        if processed >= count:
            break
        if monotonic() >= deadline:
            raise RuntimeError(f"Processed {processed} of {count} events before the deadline")
        sleep(.25)
    elapsed = monotonic() - started
    return {"submitted": count, "accepted": accepted, "duplicates_during_submission": duplicates,
            "replay_duplicates": replay["duplicates"], "processed": processed, "batch_size": batch,
            "concurrency": workers, "retries": sum(retries for _, _, retries in responses) + replay_retries,
            "ingestion_seconds": round(ingest_seconds, 3), "elapsed_seconds": round(elapsed, 3),
            "processed_events_per_second": round(processed / elapsed, 1),
            "p50_submission_ms": round(median(latencies), 2),
            "p95_submission_ms": round(latencies[ceil(.95 * len(latencies)) - 1], 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--events", default=100_000, type=int)
    parser.add_argument("--batch", default=500, type=int)
    parser.add_argument("--concurrency", default=6, type=int)
    parser.add_argument("--processing-timeout", default=180, type=int)
    args = parser.parse_args()
    url = args.url.rstrip("/")
    parsed = urlsplit(url)
    if (parsed.scheme not in ("http", "https") or parsed.hostname not in ("localhost", "127.0.0.1", "::1")
            or parsed.path or parsed.query or parsed.username):
        parser.error("Use a localhost URL for an isolated test instance")
    if args.events <= 0 or not 1 <= args.batch <= 500 or not 1 <= args.concurrency <= 8:
        parser.error("Events must be positive, batch size must be 1–500 and concurrency must be 1–8")
    if args.processing_timeout <= 0:
        parser.error("Processing timeout must be positive")
    print(json.dumps(run(url, args.events, args.batch, args.concurrency, args.processing_timeout), indent=2))


if __name__ == "__main__":
    main()
