"""Resolve a scheduled session and post its outcome, without a model or API key."""
from datetime import datetime, timedelta, timezone
import argparse
import os
import sys

from market_calendar import is_open
from notify_market import CHANNELS, INCIDENT, github, notify, recorded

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


def deliver(market, day, run_id, mode, result):
    if mode == "watch":
        # A previous test notification never satisfies a production round.
        if recorded(CHANNELS[market][0], market, day) & {"ok", "recovered"}:
            print(f"{market} {day}: delivery already recorded")
            return True
        if "failed" in recorded(INCIDENT, market, day):
            print(f"{market} {day}: incident already reported")
            return True
        print(f"::error::No completed report for {market} {day}")
        notify(market, day, "failed", run_id)
        return False
    notify(market, day, "ok" if result == "success" else "failed", run_id)
    return True


def main(mode):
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
    elif status == "open" and not deliver(market, day, run_id, mode, os.environ.get("UPDATE_RESULT")):
        sys.exit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "report", "watch"))
    main(parser.parse_args().mode)
