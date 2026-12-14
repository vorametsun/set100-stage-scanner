"""Write only public status codes, never credentials or provider response bodies."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
TARGET = DATA / "health.json"
FILES = {"th": "data/th.json", "thFund": "data/fund_th.json",
         "members": "config/sp500.txt", "us": "data/us.json",
         "usFund": "data/fund_us.json", "sec": "data/fundamentals-us.json"}


def report(steps, now):
    old = json.loads(TARGET.read_text())["sources"] if TARGET.exists() else {}
    sources = {}
    for name, path in FILES.items():
        outcome = steps.get(name, {}).get("outcome", "failure")
        file = ROOT / path
        if outcome == "skipped" and name == "sec":
            sources[name] = old.get(name, {"state": "Stale" if file.exists() else "Pending"})
            continue
        ok = outcome == "success" and file.is_file()
        status = "Updated" if ok else "Stale" if file.exists() else "Failed"
        missing = []
        if ok and name != "members":
            doc = json.loads(file.read_text())
            if name == "sec":
                if doc["refreshed"] < len(doc["rows"]):
                    status = "Partial"
            elif name.endswith("Fund"):
                if any(x.get("stale") for x in doc["rows"].values()):
                    status = "Partial"
            else:
                missing = doc.get("missing", []) + doc.get("drMissing", [])
                if doc.get("missing") or doc.get("drMissing") or doc.get("cfnaiMonthlyStale"):
                    status = "Partial"
        sources[name] = {"state": status, "checked": now}
        if missing:
            sources[name]["missing"] = missing
        if name == "sec" and not ok and steps.get("sec", {}).get("outputs", {}).get("reason") == "contact":
            sources[name]["reason"] = "contact"
    if steps.get("us", {}).get("outcome") == "success":
        us = json.loads((DATA / "us.json").read_text())
        week = (us.get("breadth") or [{}])[-1].get("week")
        world = DATA / "global.json"
        data = json.loads(world.read_text()) if world.exists() else {}
        risk = us.get("risk") or {}
        sources["risk"] = {"state": "Failed" if not risk else "Stale" if us.get("riskStale") or
                           not week or risk["history"][-1]["week"] != week else "Updated", "checked": now}
        sources["global"] = {"state": "Failed" if not data else "Stale" if not week or
                             data.get("week") != week or us.get("globalStale") else "Partial" if any(
                                 not x["history"] or x["history"][-1][0] != week
                                 for x in data["indices"]) else "Updated", "checked": now}
    else:
        for name in ("global", "risk"):
            sources[name] = {"state": "Stale" if name in old else "Failed", "checked": now}
    return {"updated": now, "sources": sources}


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
