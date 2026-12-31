"""Write only public status codes, never credentials or provider response bodies."""
from collections import Counter
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path

from nasdaq100 import additional_ndx_stocks
from us_dr import additional_dr_stocks

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
TARGET = DATA / "health.json"
FILES = {"th": "data/th.json", "thFund": "data/fund_th.json",
         "ndxMembers": "config/nasdaq100.json", "members": "config/sp500.txt", "us": "data/us.json",
         "usFund": "data/fund_us.json", "sec": "data/fundamentals-us.json"}


def expected_symbols(market):
    """Use the configured universe, not the subset that survived a download."""
    config = json.loads((ROOT / "config/markets.json").read_text())[market]
    lines = (ROOT / config["universe_file"]).read_text().splitlines()
    primary = {line.strip() for line in lines if line.strip() and not line.strip().startswith("#")}
    extra = set(additional_dr_stocks(primary)) if market == "us" else set()
    if market == 'us' and config.get('nasdaq_file'):
        extra.update(additional_ndx_stocks(primary, extra, ROOT / config['nasdaq_file']))
    indices = {row[0] for row in config.get("indices", [])}
    return primary, extra, indices


def price_coverage(doc, expected):
    primary, extra, indices = expected
    rows = doc.get("rows", [])
    dates = Counter({row["sym"]: row["date"] for row in rows if row["sym"] in primary
                     and not row.get("stale") and row.get("date")}.values())
    # Older snapshots lack sessionDate. Only a majority of the primary universe can set it.
    session = next((day for day, count in dates.items() if count > len(primary) / 2), None)
    if session != doc.get("sessionDate", session):
        session = None
    try:
        date.fromisoformat(session or "")
    except (ValueError, TypeError):
        session = None
    missing = set(doc.get("missing", [])) | set(doc.get("drMissing", [])) | set(doc.get("ndxMissing", []))
    for symbols, group in ((primary, rows), (extra, doc.get("drRows", []) + doc.get("ndxRows", [])),
                           (indices, doc.get("indices", []))):
        missing.update(symbols.difference(row["sym"] for row in group))
        missing.update(row["sym"] for row in group
                       if not session or row.get("stale") or row.get("date") != session)
    partial = not session or any(doc.get(flag) for flag in
                                  ("cfnaiMonthlyStale", "portfolioStale", "replayStale"))
    return missing, partial


def fund_coverage(doc, expected, sec):
    primary, extra, _ = expected
    rows = doc.get("rows", {})
    missing = (primary | extra).difference(rows)
    asof = doc.get("updated", "")[:10]
    for symbol, row in rows.items():
        if not row or row.get("stale") or (not sec and asof and row.get("asof") != asof):
            missing.add(symbol)
    # EDGAR can retain an earlier filing after an individual request fails.
    return missing, not rows or (sec and doc.get("refreshed", 0) < len(rows))


def report(steps, now):
    old = json.loads(TARGET.read_text())["sources"] if TARGET.exists() else {}
    sources = {}
    us = None
    for name, path in FILES.items():
        outcome = steps.get(name, {}).get("outcome", "failure")
        file = ROOT / path
        if outcome == "skipped":
            sources[name] = old.get(name, {"state": "Stale" if file.exists() else "Pending"})
            continue
        ok = outcome == "success" and file.is_file()
        status = "Updated" if ok else "Stale" if file.exists() else "Failed"
        missing = set()
        if ok and name not in ("members", "ndxMembers"):
            doc = json.loads(file.read_text())
            expected = expected_symbols("th" if name.startswith("th") else "us")
            if name == "sec" or name.endswith("Fund"):
                missing, partial = fund_coverage(doc, expected, name == "sec")
            else:
                missing, partial = price_coverage(doc, expected)
                if name == "us":
                    us = doc
            if missing or partial:
                status = "Partial"
        sources[name] = {"state": status, "checked": now}
        if ok and name == "th" and "^SET.BK" in missing:
            # Keep Partial while the full index history is missing, even with a good spot.
            spot = doc.get("spot") or {}
            fresh = (spot.get("sym") == "^SET.BK" and spot.get("date") == doc.get("sessionDate")
                     and bool(spot.get("date")) and type(spot.get("c")) in (float, int) and spot["c"] > 0)
            fallback = next((r for r in doc.get("indices", []) if r.get("sym") == "TDEX.BK"
                             and not r.get("stale") and r.get("date") == doc.get("sessionDate")
                             and r.get("orbitWeeks") and r.get("p6") is not None), None)
            sources[name]["setIndex"] = {
                "spotDate": spot["date"] if fresh else None, "history": "unavailable",
                "benchmark": "TDEX.BK" if fallback and doc.get("benchmark") == "TDEX.BK" else None}
        if steps.get(name, {}).get("outputs", {}).get("retained") == "true":
            sources[name]["reason"] = "retained"
            sources[name]["state"] = "Partial"
        if missing:
            sources[name]["missing"] = sorted(missing)
        if ok and name == "sec":
            target = expected[0] | expected[1]
            sources[name]["coverage"] = [len(target - missing), len(target)]
        if name == "sec" and not ok and steps.get("sec", {}).get("outputs", {}).get("reason") == "contact":
            sources[name]["reason"] = "contact"
    if steps.get("us", {}).get("outcome") == "skipped" or sources["us"].get("reason") == "retained":
        for name in ("global", "risk"):
            sources[name] = old.get(name, {"state": "Pending"})
    elif us is not None:
        week = (us.get("breadth") or [{}])[-1].get("week")
        world = DATA / "global.json"
        data = json.loads(world.read_text()) if world.exists() else {}
        risk = us.get("risk") or {}
        sources["risk"] = {"state": "Failed" if not risk.get("history") else "Stale" if us.get("riskStale") or
                           not week or risk["history"][-1]["week"] != week else "Updated", "checked": now}
        sources["global"] = {"state": "Failed" if not data.get("indices") else "Stale" if not week or
                             data.get("week") != week or us.get("globalStale") else "Partial" if any(
                                 not x["history"] or x["history"][-1][0] != week
                                 for x in data["indices"]) else "Updated", "checked": now}
    else:
        for name in ("global", "risk"):
            sources[name] = {"state": "Stale" if name in old else "Failed", "checked": now}
    return {"schemaVersion": "1.1.0-preview.3", "updated": now, "sources": sources}


if __name__ == "__main__":
    steps = json.loads(os.environ["OUTCOMES"])
    result = report(steps, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    TARGET.write_text(json.dumps(result, indent=2) + "\n")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print("|Source|Status|\n|---|---|", file=out)
        for key, item in result["sources"].items():
            print(f"|{key}|{item['state']}|", file=out)
            if item["state"] != "Updated":
                print(f"::warning::{key}: {item['state']}")
    failed = any(steps.get(k, {}).get("outcome") not in ("success", "skipped") for k in FILES)
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("failed=" + str(failed).lower(), file=out)
