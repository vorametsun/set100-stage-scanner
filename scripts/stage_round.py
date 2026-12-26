"""Resolve a scheduled session and post its outcome, without a model or API key."""
from datetime import datetime, timedelta, timezone
import argparse
import json
import os
import sys

from market_calendar import is_open
from urllib.error import URLError

import check_market
import check_published
from notify_market import CHANNELS, REPO, delivery, github, notify

# Both scheduled UTC dates are also the trading date. The US watchdog runs
# after UTC midnight. Use the original creation time even on delayed reruns.
SCHEDULES = {
    "30 11 * * 1-5": ("th", 11, False),
    "30 22 * * 1-5": ("us", 22, False),
    "30 13 * * 1-5": ("th", 13, True),
    "30 0 * * 2-6": ("us", 0, True),
}


def session(cron, created):
    market, hour, watch = SCHEDULES[cron]
    stamp = datetime.fromisoformat(created.replace("Z", "+00:00")).astimezone(timezone.utc)
    slot = stamp.replace(hour=hour, minute=30, second=0, microsecond=0)
    if slot > stamp + timedelta(minutes=5):
        slot -= timedelta(days=1)
    target = (slot - timedelta(hours=2 if watch else 0)).date()
    return market, target, watch


def note(line):
    print(line)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            print(line + "\n", file=out)


def coverage(report):
    expected = report["expected"]
    parts = [f"ราคา {report['stocks']}/{expected}", f"กราฟ {report['charts']}/{expected}",
             f"พื้นฐาน {report['fundamentals']}/{expected}"]
    if "nasdaq100" in report:
        parts.append(f"Nasdaq-100 {report['nasdaq100']}")
    if "sec" in report:
        parts.append(f"งบ SEC {report['sec']}/{expected}")
    return " · ".join(parts)


def acknowledgement(comment):
    # Missing reactions never cause a resend or an incident.
    cid = comment.get("id")
    if type(cid) is not int or cid <= 0:
        return "ตรวจคำยืนยันไม่ได้"
    try:
        for page in range(1, 6):
            reactions = github(f"issues/comments/{cid}/reactions?per_page=100&page={page}")
            if any(r.get("content") == "+1" and (r.get("user") or {}).get("login") == "vorametsun"
                   and r.get("created_at", "") >= comment["created_at"] for r in reactions):
                return "เจ้าของยืนยันว่าเห็น Push แล้ว 👍"
            if len(reactions) < 100:
                return "รอยืนยันจาก iPhone"
    except (URLError, TimeoutError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return "ตรวจคำยืนยันไม่ได้"


def deliver(market, day, run_id, mode, result, verify=False):
    watching = mode == "watch"
    if not watching and result != "success":
        notify(market, day, "failed", run_id)
        return True

    counts = ""
    if verify:
        report = check_market.verify(market, day)
        counts = coverage(report)
        note(f"### STAGE · {CHANNELS[market][1]} · {day}")
        note(counts)
        if report["issues"]:
            print(json.dumps(report["issues"], ensure_ascii=False))
            note("ตรวจข้อมูลไม่ผ่าน")
            notify(market, day, "failed", run_id, audit=watching)
            return False
        # The normal report depends on a successful Pages check of this commit.
        # Independently recheck the public files in the watchdog.
        if watching and not check_published.verify(market, attempts=3, delay=8):
            note("ข้อมูลบนเว็บไม่ตรงกับรุ่นที่ตรวจ")
            notify(market, day, "failed", run_id, audit=True)
            return False
        note("ข้อมูลและเว็บผ่านการตรวจ")

    if not watching:
        notify(market, day, "ok", run_id, counts)
        return True

    history = delivery(market, day)
    if not history:
        print(f"::error::No completed report for {market} {day}")
        notify(market, day, "failed", run_id)
        return False

    if verify:
        mentions = [(n, c) for n, _, c in history if "@vorametsun " in c["body"]]
        note(f"จำนวนข้อความที่แท็กผู้รับในรอบจริง {len(mentions)}")
        if len(mentions) != 1:
            notify(market, day, "failed", run_id, audit=True)
            return False
        number, comment = mentions[0]
        note(f"[ข้อความรอบจริง](https://github.com/{REPO}/issues/{number}#issuecomment-{comment['id']}) · "
             + acknowledgement(comment))
        if any(kind in ("failed", "audit") for _, kind, _ in history):
            notify(market, day, "ok", run_id, counts)
    print(f"{market} {day}: delivery already recorded")
    return True


def main(mode, verify=False):
    run_id = os.environ["GITHUB_RUN_ID"]
    if not run_id.isdecimal():
        raise ValueError("Invalid run ID")
    run = github("actions/runs/" + run_id)
    if run["head_branch"] != "main" or run["event"] != "schedule":
        raise ValueError("Only scheduled main runs can issue production reports")
    market, target, watch = session(os.environ["STAGE_CRON"], run["created_at"])
    if watch != (mode == "watch"):
        raise ValueError("Unexpected workflow schedule")
    day = target.isoformat()
    try:
        status = "open" if is_open(market, target) else "closed"
    except ValueError:
        if mode != "plan":
            notify(market, day, "failed", run_id)
        raise
    print(market, day, status)
    if mode == "plan":
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print(f"market={market}\nday={day}\nstatus={status}", file=out)
    elif status == "open" and not deliver(market, day, run_id, mode, os.environ.get("UPDATE_RESULT"), verify):
        sys.exit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "report", "watch"))
    parser.add_argument("--verify", action="store_true", help="Validate the checkout and summarize coverage")
    args = parser.parse_args()
    main(args.mode, args.verify)
