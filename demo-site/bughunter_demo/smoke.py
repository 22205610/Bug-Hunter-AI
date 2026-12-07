"""Smoke check of a running demo shop with all bugs on, at real speed.

Catches packaging and configuration mistakes the unit tests cannot see: templates or static
files missing from the image, bugs switched off, or planted delays scaled away.

Usage (inside the container): ``python -m bughunter_demo.smoke [base_url] [--scale 1.0]``
Exit code 1 on any problem.
"""

import argparse
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from bughunter_demo.bugs import PLANTED_DELAYS

# Pages and assets that must load, with a fragment the response must contain.
MUST_LOAD: dict[str, str] = {
    "/": "Made slowly, used daily",
    "/products": "All products",
    "/products/1": "Linen tea towel set",
    "/cart": "Your cart",
    "/signup": "Create an account",
    "/contact": "Contact us",
    "/shipping": "Shipping &amp; returns",
    "/static/css/site.css": ".hero-title",
    "/static/img/product-1.svg": "<svg",
    "/healthz": '"ok"',
}
# Deterministic signs that the planted bugs are switched on.
MUST_FAIL: dict[str, int] = {"/products/4": 500, "/search?q=it%27s": 500}
BUG_MARKUP: dict[str, str] = {"/": 'href="/shipping-returns"', "/products": "card-title--one-line"}
SLOW_PAGES: dict[str, str] = {
    "PERF-1": "/deals",
    "PERF-2": "/account/orders",
    "PERF-3": "/assets/store-map.js",
}
TOLERANCE_S = 1.5


def fetch(url: str) -> tuple[int, str, float]:
    if not url.startswith(("http://", "https://")):  # never file: or a custom scheme
        raise ValueError(f"not an http(s) URL: {url}")
    start = time.perf_counter()
    try:
        # The scheme is checked above (bandit cannot see that).
        with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310  # nosec B310
            status, body = response.status, response.read().decode()
    except urllib.error.HTTPError as err:
        status, body = err.code, ""
    return status, body, time.perf_counter() - start


def check(base_url: str, scale: float = 1.0) -> list[str]:
    base = base_url.rstrip("/")
    errors: list[str] = []
    for path, fragment in MUST_LOAD.items():
        status, body, _ = fetch(base + path)
        if status != 200 or fragment not in body:
            errors.append(f"{path}: status {status}, expected 200 containing {fragment!r}")
    for path, expected in MUST_FAIL.items():
        status, _, _ = fetch(base + path)
        if status != expected:
            errors.append(f"{path}: status {status}, expected {expected} (bug switched off?)")
    for path, fragment in BUG_MARKUP.items():
        _, body, _ = fetch(base + path)
        if fragment not in body:
            errors.append(f"{path}: {fragment!r} missing (bug switched off?)")
    with ThreadPoolExecutor(max_workers=len(SLOW_PAGES)) as pool:
        timings = dict(
            zip(SLOW_PAGES, pool.map(lambda p: fetch(base + p), SLOW_PAGES.values()), strict=True)
        )
    for bug_id, (status, _, elapsed) in timings.items():
        delay = PLANTED_DELAYS[bug_id] * scale
        if status != 200 or not delay <= elapsed < delay + TOLERANCE_S:
            errors.append(
                f"{SLOW_PAGES[bug_id]} ({bug_id}): status {status}, took {elapsed:.2f} s, "
                f"expected {delay:.1f} s"
            )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url", nargs="?", default="http://localhost:8080")
    parser.add_argument("--scale", type=float, default=1.0, help="expected DEMO_SLOW_SCALE")
    args = parser.parse_args(argv)
    errors = check(args.base_url, args.scale)
    for error in errors:
        print("ERROR:", error)
    if not errors:
        print(f"demo shop OK: {len(MUST_LOAD)} pages, bugs on, real delays {dict(PLANTED_DELAYS)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
