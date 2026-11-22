"""HTTP helper with rate-limit aware retry."""
from __future__ import annotations

import sys
import time

import httpx


def request_with_retry(client: httpx.Client, method: str, url: str, *, max_tries: int = 6,
                       verbose: bool = False, sleep=time.sleep, now=time.time, **kw) -> httpx.Response:
    delay = 2.0
    resp = None
    for attempt in range(max_tries):
        try:
            resp = client.request(method, url, **kw)
        except httpx.TransportError:
            if attempt == max_tries - 1:
                raise
            sleep(delay)
            delay = min(delay * 2, 60)
            continue
        if resp.status_code in (403, 429):
            wait = None
            if "retry-after" in resp.headers:
                wait = float(resp.headers["retry-after"])
            elif resp.headers.get("x-ratelimit-remaining") == "0":
                wait = max(0.0, float(resp.headers.get("x-ratelimit-reset", now())) - now()) + 1
            elif "rate limit" in resp.text.lower():
                wait = delay
            if wait is None:
                return resp  # genuine 403 (e.g. blocked repo)
            wait = min(wait, 900)
            if verbose:
                print(f"[rate-limit] sleeping {wait:.0f}s", file=sys.stderr)
            sleep(wait)
            delay = min(delay * 2, 60)
            continue
        if resp.status_code >= 500:
            sleep(delay)
            delay = min(delay * 2, 60)
            continue
        return resp
    return resp
