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


def github(path, payload=None):
    request = Request("https://api.github.com/repos/" + REPO + "/" + path,
                      headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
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


def recorded(number, market, day):
    # Issue comments are oldest first. Never trust a marker posted by a user.
    since = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    path = f"issues/{number}/comments?per_page=100&since={since}T00:00:00Z"
    found = set()
    for page in range(1, 6):
        comments = github(f"{path}&page={page}")
        for c in comments:
            if c["user"]["login"] != "github-actions[bot]":
                continue
            match = re.search(rf"<!-- stage:{market}:{day}:([a-z0-9:]+) -->$", c["body"])
            if match:
                found.add(match[1])
        if len(comments) < 100:
            return found
    raise RuntimeError("Unexpected number of issue comments")


def notify(market, day, state, run_id):
    if os.environ.get("GITHUB_REPOSITORY") != REPO or not re.fullmatch(r"[0-9]+", run_id):
        raise ValueError("Unexpected repository or run")
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("Invalid session")
    number, title = CHANNELS[market]
    if state in ("failed", "drill"):
        number = INCIDENT
    if state == "drill":
        title = "ตลาดไทยและสหรัฐฯ"
    if state == "ok" and "failed" in recorded(INCIDENT, market, day):
        state = "recovered"
    key = f"stage:{market}:{day}:{state}"
    if state in ("test", "drill"):
        key += ":" + run_id
    marker = f"<!-- {key} -->"
    label = f" · {market.upper()}-{run_id[-4:]}" if state == "test" else ""
    message = (f"@vorametsun {STATES[state]} · STAGE {title}{label} {day}\n\n"
               f"[ผลตรวจ](https://github.com/{REPO}/actions/runs/{run_id})\n\n{marker}")
    path = f"issues/{number}/comments"
    for attempt in range(3):
        if key.split(":", 3)[3] in recorded(number, market, day):
            print(f"Already notified: {key}")
            return
        try:
            posted = github(path, {"body": message})
            print(posted["html_url"])
            return
        except (URLError, TimeoutError) as exc:
            if not retryable(exc) or attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("market", choices=CHANNELS)
    parser.add_argument("day")
    parser.add_argument("state", choices=STATES)
    args = parser.parse_args()
    notify(args.market, args.day, args.state, os.environ["GITHUB_RUN_ID"])
