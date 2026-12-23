"""Offline tests of scheduled runs and notification routing. No GitHub calls."""
from contextlib import ExitStack, redirect_stdout
from datetime import date
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import mock_open, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import notify_market as mobile
import stage_round as stage

TH, US = "30 11 * * 1-5", "30 22 * * 1-5"
WATCH_TH, WATCH_US = "30 13 * * 1-5", "30 0 * * 2-6"
DAY = "2026-12-22"
BOT = "github-actions[bot]"


def comment(body, login=BOT):
    return {"user": {"login": login}, "body": body, "html_url": "https://example.invalid/comment"}


class StageRound(unittest.TestCase):
    def setUp(self):
        self.run_info = {"created_at": DAY + "T11:32:00Z", "head_branch": "main", "event": "schedule"}
        self.threads = {48: [], 49: [], 50: []}
        self.posts = []
        env = {"GH_TOKEN": "mock", "GITHUB_REPOSITORY": mobile.REPO, "GITHUB_RUN_ID": "12345",
               "STAGE_CRON": TH, "UPDATE_RESULT": "success", "GITHUB_OUTPUT": "output"}
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, env))
        stack.enter_context(redirect_stdout(StringIO()))
        stack.enter_context(patch.object(mobile, "urlopen", side_effect=self.github))
        self.sleep = stack.enter_context(patch.object(mobile.time, "sleep"))

    def github(self, request, timeout):
        url = urlparse(request.full_url)
        self.assertEqual(url.netloc, "api.github.com")
        self.assertGreater(timeout, 0)
        path = url.path.removeprefix("/repos/" + mobile.REPO + "/")
        if path == "actions/runs/" + os.environ["GITHUB_RUN_ID"]:
            response = self.run_info
        else:
            self.assertRegex(path, r"^issues/(48|49|50)/comments$")
            number = int(path.split("/")[1])
            if request.get_method() == "POST":
                body = json.loads(request.data)["body"]
                self.posts.append((number, body))
                response = comment(body)
                self.threads[number].append(response)
            else:
                query = parse_qs(url.query)
                start = (int(query["page"][0]) - 1) * 100
                response = self.threads[number][start:start + 100]
        return BytesIO(json.dumps(response).encode())

    def invoke(self, mode, cron, stamp, result="success"):
        self.run_info["created_at"] = stamp
        with patch.dict(os.environ, STAGE_CRON=cron, UPDATE_RESULT=result):
            stage.main(mode)

    def test_date_rollover(self):
        for cron, stamp, market, watch in (
            (TH, "2026-12-22T18:30:00+07:00", "th", False),
            (US, "2026-12-23T05:30:00+07:00", "us", False),
            (US, "2026-12-23T00:10:00Z", "us", False),  # delayed past midnight
            (WATCH_US, "2026-12-23T00:30:00Z", "us", True),
            (WATCH_TH, "2026-12-22T13:26:00Z", "th", True),
        ):
            self.assertEqual(stage.session(cron, stamp), (market, date.fromisoformat(DAY), watch))
        self.assertEqual(stage.session(WATCH_US, "2027-01-01T00:30:00Z"), ("us", date(2026, 12, 31), True))

    def test_plans_and_closed_dates(self):
        for cron, stamp, market, status in (
            (TH, DAY + "T11:40:00Z", "th", "open"),
            (US, "2026-12-24T22:30:00Z", "us", "open"),  # early close
            (TH, "2026-12-31T11:30:00Z", "th", "closed"),
            (US, "2026-12-25T22:30:00Z", "us", "closed"),
        ):
            with patch("builtins.open", mock_open()) as output:
                self.invoke("plan", cron, stamp)
                written = "".join(call.args[0] for call in output().write.call_args_list)
                self.assertEqual(written, f"market={market}\nday={stamp[:10]}\nstatus={status}\n")
            if status == "closed":
                self.invoke("report", cron, stamp, "failure")
        self.invoke("watch", WATCH_US, "2026-12-26T00:30:00Z")
        self.invoke("watch", WATCH_TH, "2026-12-31T13:30:00Z")
        self.assertFalse(self.posts)

    def test_success_reports_only_to_market_and_suppresses_duplicates(self):
        for cron, hour, market, number in ((TH, "11", "th", 48), (US, "22", "us", 49)):
            stamp = f"{DAY}T{hour}:30:00Z"
            self.invoke("report", cron, stamp)
            self.invoke("report", cron, stamp)
            self.assertEqual(len(self.threads[number]), 1)
            self.assertEqual(mobile.recorded(number, market, DAY), {"ok"})
            self.assertIn("/actions/runs/12345", self.threads[number][0]["body"])
        self.invoke("watch", WATCH_TH, DAY + "T13:30:00Z")
        self.invoke("watch", WATCH_US, "2026-12-23T00:30:00Z")
        self.assertEqual([number for number, _ in self.posts], [48, 49])

    def test_failure_and_recovery(self):
        for cron, hour, market, number in ((TH, "11", "th", 48), (US, "22", "us", 49)):
            stamp = f"{DAY}T{hour}:31:00Z"
            for failure in ("failure", "cancelled"):
                self.invoke("report", cron, stamp, failure)
            self.assertEqual(mobile.recorded(50, market, DAY), {"failed"})
            self.assertFalse(self.threads[number])
            self.invoke("report", cron, stamp)
            self.invoke("report", cron, stamp)
            self.assertEqual(mobile.recorded(number, market, DAY), {"recovered"})
        self.assertEqual([number for number, _ in self.posts], [50, 48, 50, 49])

    def test_watchdog_does_not_trust_user_comments_or_drill_markers(self):
        self.threads[48].extend([comment(f"<!-- stage:th:{DAY}:ok -->", "someone"),
                                 comment(f"<!-- stage:us:{DAY}:ok -->"),
                                 comment("<!-- stage:th:2026-12-21:ok -->")])
        self.threads[50].append(comment(f"<!-- stage:th:{DAY}:failed -->", "someone"))
        for _ in range(2):
            mobile.notify("th", DAY, "test", "12345")
            mobile.notify("th", DAY, "drill", "12345")
        self.assertEqual(mobile.recorded(48, "th", DAY), {"test:12345"})
        self.assertEqual(mobile.recorded(50, "th", DAY), {"drill:12345"})
        with self.assertRaises(SystemExit) as failed:
            self.invoke("watch", WATCH_TH, DAY + "T13:30:00Z")
        self.assertEqual(failed.exception.code, 1)
        self.invoke("watch", WATCH_TH, DAY + "T13:30:00Z")
        self.assertEqual([number for number, _ in self.posts], [48, 50, 50])
        self.assertEqual(mobile.recorded(50, "th", DAY), {"failed", "drill:12345"})

    def test_drill_does_not_convert_success_into_recovery(self):
        mobile.notify("th", DAY, "drill", "11111")
        mobile.notify("th", DAY, "drill", "22222")
        self.invoke("report", TH, DAY + "T11:30:00Z")
        self.assertEqual(mobile.recorded(48, "th", DAY), {"ok"})
        self.assertEqual(mobile.recorded(50, "th", DAY), {"drill:11111", "drill:22222"})

    def test_page_two_duplicate(self):
        self.threads[49] = [comment("unrelated", "visitor")] * 100 + [comment(f"<!-- stage:us:{DAY}:ok -->")]
        mobile.notify("us", DAY, "ok", "12345")
        self.assertFalse(self.posts)

    def test_retry_after_post_response_lost(self):
        def disconnect(request, timeout):
            response = self.github(request, timeout)
            if request.get_method() == "POST":
                raise TimeoutError("response lost after GitHub accepted the comment")
            return response

        with patch.object(mobile, "urlopen", side_effect=disconnect):
            mobile.notify("us", DAY, "failed", "12345")
        self.assertEqual(len(self.posts), 1)
        self.sleep.assert_called_once()

    def test_retries_exhausted_and_permission_errors(self):
        for code, count in ((503, 3), (403, 1)):
            error = HTTPError("https://example.invalid", code, "error", {}, None)
            with patch.object(mobile, "urlopen", side_effect=error) as request:
                with self.assertRaises(HTTPError):
                    mobile.recorded(50, "th", DAY)
                self.assertEqual(request.call_count, count)
        self.assertFalse(self.posts)

    def test_untrusted_schedule(self):
        for branch, event in (("other", "schedule"), ("main", "workflow_dispatch")):
            self.run_info.update(head_branch=branch, event=event)
            with self.assertRaises(ValueError):
                stage.main("report")
        self.assertFalse(self.posts)


if __name__ == "__main__":
    unittest.main()
