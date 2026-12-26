"""Publish only public, structured market status. Issue discussions never control a run."""
import argparse
from datetime import date, timedelta
import json
import os
import re
import time
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.error import HTTPError, URLError

REPO = "vorametsun/set100-stage-scanner"
CHANNELS = {"th": (48, "ตลาดไทย"), "us": (49, "ตลาดสหรัฐฯ")}
INCIDENT = 50
STATES = {"drill": "🧪 ทดสอบระบบแจ้งเหตุ · จำลองข้อมูลผิดวันเท่านั้น",
          "test": "🔔 ทดสอบ · ตรวจข้อมูลย้อนหลังผ่าน", "ok": "✅ ตรวจข้อมูลและเว็บผ่าน",
          "failed": "⚠️ พบปัญหาในการอัปเดต", "recovered": "✅ ตรวจซ้ำผ่านหลังแก้ไข"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


urlopen = build_opener(NoRedirect).open


def retryable(exc):
    return not isinstance(exc, HTTPError) or exc.code in (429, 500, 502, 503, 504)


def github(path, payload=None, *, method=None):
    request = Request("https://api.github.com/repos/" + REPO + "/" + path,
                      method=method, headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                               "Accept": "application/vnd.github+json", "Content-Type": "application/json"},
                      data=json.dumps(payload).encode() if payload is not None else None)
    for attempt in range(3):
        try:
            with urlopen(request, timeout=12) as response:
                return json.load(response)
        except (URLError, TimeoutError) as exc:
            # A POST may have been accepted before a timeout. The caller must
            # verify its marker before retrying. Read-only requests can retry here.
            if payload is not None or not retryable(exc) or attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


def records(number, market, day):
    # Issue comments are oldest first. Never trust a marker posted by a user.
    since = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    path = f"issues/{number}/comments?per_page=100&since={since}T00:00:00Z"
    found = []
    for page in range(1, 6):
        comments = github(f"{path}&page={page}")
        for c in comments:
            if c["user"]["login"] != "github-actions[bot]":
                continue
            match = re.search(rf"<!-- stage:{market}:{day}:([a-z0-9:]+) -->$", c["body"])
            if match:
                found.append((match[1], c))
        if len(comments) < 100:
            return found
    raise RuntimeError("Unexpected number of issue comments")


def recorded(number, market, day):
    return {state for state, _ in records(number, market, day)}


def delivery(market, day):
    """Count physical bot comments, including incidents, without collapsing duplicates."""
    channel = CHANNELS[market][0]
    return [(number, state, comment) for number in (channel, INCIDENT)
            for state, comment in records(number, market, day)
            if state in {"ok", "failed", "recovered", "audit", "resolved"}]


def notify(market, day, state, run_id, coverage="", *, audit=False):
    if os.environ.get("GITHUB_REPOSITORY") != REPO or not re.fullmatch(r"[0-9]+", run_id):
        raise ValueError("Unexpected repository or run")
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("Invalid session")
    number, title = CHANNELS[market]
    event = state
    label = ""
    update_id = None
    tag = "@vorametsun "
    prior = ""
    if state in ("test", "drill"):
        event += ":" + run_id
        if state == "drill":
            number, title = INCIDENT, "ตลาดไทยและสหรัฐฯ"
        else:
            label = f" · {market.upper()}-{run_id[-4:]}"
        if event in recorded(number, market, day):
            print("Already tested this run")
            return
    else:
        # Both scheduled workflows hold the same concurrency lock. A session
        # keeps its first mention even when a watchdog wins the race.
        history = delivery(market, day)
        incidents = [(kind, c) for n, kind, c in history if n == INCIDENT and kind in ("failed", "audit")]
        if state == "failed":
            number = INCIDENT
            if history:
                if not audit or any(n == INCIDENT for n, _, _ in history):
                    print(f"{market} {day}: delivery already recorded")
                    return
                # A later independent check found a new issue after an OK.
                # Only the subscribed incident mailbox needs a new event.
                tag, event = "", "audit"
        elif incidents:
            kind, original = incidents[0]
            number, state = INCIDENT, "recovered"
            event = "resolved" if kind == "audit" else "recovered"
            if kind == "audit":
                tag = ""
            update_id = original["id"]
            if type(update_id) is not int or update_id <= 0:
                raise ValueError("Missing incident comment ID")
            source = re.search(re.escape(f"https://github.com/{REPO}/actions/runs/") + r"([0-9]+)", original["body"])
            if source:
                prior = f"[เหตุเดิม](https://github.com/{REPO}/actions/runs/{source[1]}) · "
        elif history:
            print(f"{market} {day}: delivery already recorded")
            return
        elif state != "ok":
            raise ValueError("Recovery requires a recorded incident")

    marker = f"<!-- stage:{market}:{day}:{event} -->"
    detail = coverage + "\n\n" if coverage and state in ("ok", "recovered") else ""
    message = (f"{tag}{STATES[state]} · STAGE {title}{label} {day}\n\n{detail}"
               f"{prior}[ผลตรวจ](https://github.com/{REPO}/actions/runs/{run_id})\n\n{marker}")
    path = f"issues/comments/{update_id}" if update_id else f"issues/{number}/comments"
    try:
        posted = github(path, {"body": message}, method="PATCH" if update_id else "POST")
        print(posted["html_url"])
    except (URLError, TimeoutError, ValueError) as exc:
        if not retryable(exc):
            raise
        # A timeout or unreadable response can follow a successful write.
        # Poll for the receipt. Never make a second blind POST.
        for delay in (5, 10, 20):
            time.sleep(delay)
            if event in recorded(number, market, day):
                print(f"{market} {day}: confirmed after lost response")
                return
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("market", choices=CHANNELS)
    parser.add_argument("day")
    parser.add_argument("state", choices=STATES)
    args = parser.parse_args()
    notify(args.market, args.day, args.state, os.environ["GITHUB_RUN_ID"])
