"""Wait for public GitHub Pages files to match this checkout byte-for-byte."""
import argparse
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
import sys
import time

DATA = Path(__file__).resolve().parents[1] / "data"
HOST = "vorametsun.github.io"
PREFIX = "/set100-stage-scanner/data/"


def files(market):
    if market not in ("th", "us"):
        raise ValueError("Invalid market")
    return [f"{market}.json", f"fund_{market}.json", f"portfolio-{market}.json",
            f"replay/{market}.json"] + (["global.json", "fundamentals-us.json"] if market == "us" else [])


def matches(name, expected, attempt):
    size, digest = expected
    # Direct HTTPS requests never follow redirects or use GitHub credentials.
    client = HTTPSConnection(HOST, timeout=12)
    try:
        client.request("GET", f"{PREFIX}{name}?snapshot={digest}&attempt={attempt}",
                       headers={"Cache-Control": "no-cache", "Accept-Encoding": "identity",
                                "User-Agent": "STAGE-publication-check"})
        response = client.getresponse()
        if response.status != 200:
            return False
        body = response.read(size + 1)
        return len(body) == size and sha256(body).hexdigest() == digest
    except (OSError, HTTPException):
        return False
    finally:
        client.close()


def verify(market, attempts, delay):
    pending = files(market)
    expected = {}
    for name in ["health.json", *pending]:
        data = (DATA / name).read_bytes()
        expected[name] = len(data), sha256(data).hexdigest()

    for attempt in range(1, attempts + 1):
        # Check the small health marker before downloading any large files.
        if matches("health.json", expected["health.json"], attempt):
            pending = [name for name in pending if not matches(name, expected[name], attempt)]
            if not pending:
                print(f"Pages {market}: SHA-256 verified for {len(expected)} files")
                return True
            waiting = ", ".join(pending)
        else:
            waiting = "health.json"
        print(f"Pages {market} {attempt}/{attempts}: awaiting {waiting}", flush=True)
        if attempt < attempts:
            time.sleep(min(60, delay * attempt))
    return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("market", choices=("th", "us"))
    parser.add_argument("--attempts", type=int, default=10)
    parser.add_argument("--delay", type=int, default=10, help="Initial retry delay in seconds")
    args = parser.parse_args()
    if not 1 <= args.attempts <= 30 or not 0 <= args.delay <= 60:
        parser.error("Use 1–30 attempts and a delay of 0–60 seconds")
    try:
        if not verify(args.market, args.attempts, args.delay):
            sys.exit("Pages deployment not verified")
    except OSError:
        sys.exit("Could not read the local snapshot")
