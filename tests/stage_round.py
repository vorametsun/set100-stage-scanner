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
        self.edits = []
        self.reactions = []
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
        elif path.endswith("/reactions"):
            self.assertEqual(request.get_method(), "GET")
            self.assertRegex(path, r"^issues/comments/[1-9][0-9]*/reactions$")
            response = self.reactions
        elif request.get_method() == "PATCH":
            self.assertRegex(path, r"^issues/comments/[1-9][0-9]*$")
            cid = int(path.split("/")[-1])
            response, = [c for c in self.threads[50] if c.get("id") == cid]
            self.assertEqual(response["user"]["login"], BOT)
            body = json.loads(request.data)["body"]
            self.assertEqual(body.count("@vorametsun"), response["body"].count("@vorametsun"))
            self.edits.append(cid)
            response["body"] = body
        else:
            self.assertRegex(path, r"^issues/(48|49|50)/comments$")
            number = int(path.split("/")[1])
            if request.get_method() == "POST":
                body = json.loads(request.data)["body"]
                self.posts.append((number, body))
                response = dict(comment(body), id=len(self.posts), created_at=DAY + "T11:32:00Z")
                self.threads[number].append(response)
            else:
                self.assertEqual(request.get_method(), "GET")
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
            with patch.dict(os.environ, GITHUB_RUN_ID="54321"):
                self.invoke("report", cron, stamp)
                self.invoke("report", cron, stamp)
            self.assertEqual(mobile.recorded(50, market, DAY), {"recovered"})
            self.assertFalse(self.threads[number])
            body = self.threads[50][-1]["body"]
            self.assertIn("/actions/runs/12345", body)
            self.assertIn("/actions/runs/54321", body)
            self.assertEqual(body.count("@vorametsun"), 1)
        self.assertEqual([number for number, _ in self.posts], [50, 50])
        self.assertEqual(self.edits, [1, 2])

    def test_success_then_failed_rerun_does_not_send_another_mention(self):
        for cron, hour, number in ((TH, "11", 48), (US, "22", 49)):
            for attempt, result in enumerate(("success", "failure", "success"), 1):
                with patch.dict(os.environ, GITHUB_RUN_ID=str(1000 + attempt)):
                    self.invoke("report", cron, f"{DAY}T{hour}:30:00Z", result)
            self.assertEqual(len(self.threads[number]), 1)
            self.assertIn("/actions/runs/1001", self.threads[number][0]["body"])
        self.assertEqual([n for n, body in self.posts if "@vorametsun" in body], [48, 49])
        self.assertFalse(self.threads[50])
        self.assertFalse(self.edits)

    def test_watchdog_then_delayed_success_and_next_session(self):
        with self.assertRaises(SystemExit) as failed:
            self.invoke("watch", WATCH_US, "2026-12-23T00:30:00Z")
        self.assertEqual(failed.exception.code, 1)
        self.assertEqual(mobile.recorded(50, "us", DAY), {"failed"})
        with patch.dict(os.environ, GITHUB_RUN_ID="22222"):
            self.invoke("report", US, "2026-12-23T00:31:00Z")
        self.invoke("watch", WATCH_US, "2026-12-23T00:40:00Z")
        self.assertEqual(mobile.recorded(50, "us", DAY), {"recovered"})
        self.assertEqual(self.edits, [1])
        with patch.dict(os.environ, GITHUB_RUN_ID="33333"):
            self.invoke("report", US, "2026-12-23T22:30:00Z")
        self.assertEqual(mobile.recorded(49, "us", "2026-12-23"), {"ok"})
        self.assertEqual([n for n, body in self.posts if "@vorametsun" in body], [50, 49])

    def test_audit_after_success_records_a_silent_incident(self):
        mobile.notify("th", DAY, "ok", "1001")
        for run_id in ("1002", "1003"):
            mobile.notify("th", DAY, "failed", run_id, audit=True)
        self.assertEqual(mobile.recorded(50, "th", DAY), {"audit"})
        mobile.notify("th", DAY, "ok", "1004")
        self.assertEqual(mobile.recorded(50, "th", DAY), {"resolved"})
        self.invoke("watch", WATCH_TH, DAY + "T13:30:00Z")
        self.assertEqual([n for n, _ in self.posts], [48, 50])
        self.assertEqual(self.edits, [2])
        self.assertNotIn("@vorametsun", self.threads[50][0]["body"])
        self.assertEqual(sum("@vorametsun" in c["body"] for _, _, c in mobile.delivery("th", DAY)), 1)

    def test_delivery_counts_duplicate_bot_comments(self):
        body = f"@vorametsun ok\n<!-- stage:us:{DAY}:ok -->"
        self.threads[49].extend([comment(body), comment(body), comment(body, "visitor")])
        self.assertEqual(len(mobile.delivery("us", DAY)), 2)
        mobile.notify("us", DAY, "ok", "12345")
        self.assertFalse(self.posts)

    def test_recovery_edits_only_a_valid_bot_incident(self):
        body = f"<!-- stage:th:{DAY}:failed -->"
        for cid in (-1, True, "12/other"):
            self.threads[50] = [dict(comment(body), id=cid)]
            with self.assertRaises(ValueError):
                mobile.notify("th", DAY, "ok", "12345")
        self.assertFalse(self.posts)
        self.assertFalse(self.edits)
        self.threads[50] = [dict(comment(body, "visitor"), id=200)]
        mobile.notify("th", DAY, "ok", "12345")
        self.assertEqual([n for n, _ in self.posts], [48])
        self.assertFalse(self.edits)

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

    def test_lost_post_response_then_delayed_visibility(self):
        hidden = False

        def delayed(request, timeout):
            nonlocal hidden
            if hidden and request.get_method() == "GET":
                hidden = False
                return BytesIO(b"[]")
            response = self.github(request, timeout)
            if request.get_method() == "POST":
                hidden = True
                raise TimeoutError("lost POST response")
            return response

        with patch.object(mobile, "urlopen", side_effect=delayed):
            mobile.notify("us", DAY, "ok", "12345")
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.sleep.call_count, 2)

    def test_unconfirmed_timeout_does_not_retry_post(self):
        def disconnected(request, timeout):
            if request.get_method() == "POST":
                raise TimeoutError("write outcome unknown")
            return self.github(request, timeout)

        with patch.object(mobile, "urlopen", side_effect=disconnected) as requests:
            with self.assertRaises(TimeoutError):
                mobile.notify("us", DAY, "failed", "12345")
        self.assertEqual(sum(c.args[0].get_method() == "POST" for c in requests.call_args_list), 1)
        self.assertEqual(self.sleep.call_count, 3)

    def test_lost_patch_response_keeps_one_incident(self):
        mobile.notify("th", DAY, "failed", "1001")

        def disconnect(request, timeout):
            response = self.github(request, timeout)
            if request.get_method() == "PATCH":
                raise TimeoutError("lost PATCH response")
            return response

        with patch.object(mobile, "urlopen", side_effect=disconnect):
            mobile.notify("th", DAY, "ok", "1002")
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.edits, [1])
        self.assertEqual(mobile.recorded(50, "th", DAY), {"recovered"})
        self.sleep.assert_called_once()

    def test_retries_exhausted_and_permission_errors(self):
        for code, count in ((503, 3), (403, 1)):
            error = HTTPError("https://example.invalid", code, "error", {}, None)
            with patch.object(mobile, "urlopen", side_effect=error) as request:
                with self.assertRaises(HTTPError):
                    mobile.recorded(50, "th", DAY)
                self.assertEqual(request.call_count, count)
        self.assertFalse(self.posts)

    def test_every_open_market_verified_before_reporting_and_again_afterwards(self):
        for market, cron, watch, stamp, later, number, size in [
            ("th", TH, WATCH_TH, DAY+"T11:30:00Z", DAY+"T13:30:00Z", 48, 100),
            ("us", US, WATCH_US, DAY+"T22:30:00Z", "2026-12-23T00:30:00Z", 49, 575),
        ]:
            data = dict(expected=size, stocks=size, charts=size, fundamentals=size, issues=[])
            if market == "us":
                data.update(nasdaq100=101, sec=573)
            with patch.object(stage, "note") as note, patch.object(stage.check_market, "verify", return_value=data) as validate, \
                    patch.object(stage.check_published, "verify", return_value=True) as online:
                self.run_info.update(created_at=stamp)
                with patch.dict(os.environ, STAGE_CRON=cron):
                    stage.main("report", verify=True)
                self.run_info.update(created_at=later)
                with patch.dict(os.environ, STAGE_CRON=watch):
                    stage.main("watch", verify=True)
                self.assertEqual(validate.call_count, 2)
                validate.assert_called_with(market, DAY)
                online.assert_called_once_with(market, attempts=3, delay=8)
                self.assertIn("รอยืนยันจาก iPhone", str(note.call_args_list))
                body = self.threads[number][0]["body"]
                self.assertIn(f"ราคา {size}/{size}", body)
                if market == "us":
                    self.assertIn("Nasdaq-100 101", body)
                    self.assertIn("งบ SEC 573/575", body)
        self.assertEqual([n for n, _ in self.posts], [48, 49])

    def test_only_owner_acknowledgement_no_phone_retry(self):
        self.invoke("report", TH, DAY+"T11:30:00Z")
        row = self.threads[48][0]
        owner = {"user": {"login": "vorametsun"}, "content": "+1", "created_at": DAY+"T11:37:00Z"}
        self.reactions = [dict(owner, user={"login": "someone"}), dict(owner, content="heart"),
                          dict(owner, created_at="2026-12-21T23:59:59Z")]
        self.assertIn("รอยืนยัน", stage.acknowledgement(row))
        self.reactions.append(owner)
        self.assertIn("เจ้าของยืนยัน", stage.acknowledgement(row))
        with patch.object(stage, "github", side_effect=TimeoutError()):
            self.assertIn("ตรวจคำยืนยันไม่ได้", stage.acknowledgement(row))
        self.assertEqual(len(self.posts), 1)

    def test_audit_stale_prices_public_mismatch_and_repair(self):
        data = dict(expected=575, stocks=574, charts=574, fundamentals=575, issues=["stale"])
        with patch.object(stage, "note"), patch.object(stage.check_market, "verify", return_value=data), \
                patch.object(stage.check_published, "verify", return_value=False) as online:
            def audit():
                return stage.deliver("us", DAY, "88888", "watch", None, verify=True)
            self.assertFalse(audit())
            online.assert_not_called()
            data.update(stocks=575, charts=575, issues=[])
            self.assertFalse(audit())
            online.return_value = True
            self.assertTrue(audit())
            self.assertTrue(audit())
            self.assertEqual(self.edits, [1])
            self.assertEqual(mobile.recorded(50, "us", DAY), {"recovered"})
            self.assertIn("575/575", self.threads[50][0]["body"])
            self.assertEqual(len(self.posts), 1)

    def test_audit_duplicate_and_holidays(self):
        self.invoke("report", TH, DAY+"T11:30:00Z")
        self.threads[48].append(dict(self.threads[48][0], id=243))
        data = dict(expected=100, stocks=100, charts=100, fundamentals=100, issues=[])
        with patch.object(stage, "note"), patch.object(stage.check_market, "verify", return_value=data) as validate, \
                patch.object(stage.check_published, "verify", return_value=True):
            for _ in range(2):
                self.assertFalse(stage.deliver("th", DAY, "12345", "watch", None, verify=True))
            self.assertEqual(len(self.threads[50]), 1)
            self.assertNotIn("@vorametsun", self.threads[50][0]["body"])
            validate.reset_mock()
            self.run_info.update(created_at="2026-12-26T00:30:00Z")
            with patch.dict(os.environ, STAGE_CRON=WATCH_US):
                stage.main("watch", verify=True)
            validate.assert_not_called()

    def test_untrusted_schedule(self):
        for branch, event in (("other", "schedule"), ("main", "workflow_dispatch")):
            self.run_info.update(head_branch=branch, event=event)
            with self.assertRaises(ValueError):
                stage.main("report")
        self.assertFalse(self.posts)


if __name__ == "__main__":
    unittest.main()
