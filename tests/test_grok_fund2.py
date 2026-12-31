"""Offline preview.3 coverage for periods and issuer calendar provenance."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_fundamentals as fund


class FundPreview2(unittest.TestCase):
    base = {"eps": 1, "epsG": 0, "revG": -0.2, "ocf": None, "equity": 30, "yahoo": ["revG"],
            "asof": "2026-12-30", "next": "2027-01-14"}
    announcement = {"date": "2027-01-14", "url": "https://ir.example.com/press/123",
                    "verifiedOn": "2026-12-31", "session": "AMC"}

    def test_metric_level_override_and_missing_period(self):
        self.assertEqual(fund.snapshot_metadata()["schemaVersion"], "1.1.0-preview.3")
        item = fund.annotate_row(self.base)
        self.assertEqual(item["fieldBasis"], {"eps": "TTM", "epsG": "TTM_YoY",
                                               "revG": "quarterly_revenue_YoY", "equity": "FQ"})
        self.assertEqual(item["fieldPeriod"], {})
        self.assertIsNone(item["reportedQuarter"])
        self.assertNotIn("fieldBasis", self.base)

    def test_only_direct_periods(self):
        item = fund.annotate_row({**self.base, "reportedQuarter": "Q3 2026",
                                  "yahooQuarterEnd": "2026-09-30", "fieldPeriod": {
                                      "epsG": "2026-09-30", "eps": "2026-13-01", "revG": "2027-01-01",
                                      "ocf": "2026-09-30", "asof": "2026-12-30"}})
        self.assertEqual(item["fieldPeriod"], {"epsG": "2026-09-30"})
        self.assertEqual(item["reportedQuarterSource"], "tradingview")
        self.assertEqual(item["reportedQuarter"], "Q3 2026")
        self.assertEqual(item["yahooQuarterEnd"], "2026-09-30")
        self.assertNotIn("equity", item["fieldPeriod"])
        for label in ("Q5 2026", "2026-12-30", "unknown", 20260930, None):
            self.assertIsNone(fund.annotate_row({**self.base, "reportedQuarter": label})["reportedQuarter"])

    def test_review_after_snapshot_does_not_rewrite_retrieval_day(self):
        self.assertEqual(fund.annotate_row(self.base, self.announcement)["nextStatus"], "unknown")
        item = fund.annotate_row(self.base, self.announcement, review_asof="2026-12-31")
        self.assertEqual(item["nextConfirmationUrl"], self.announcement["url"])
        self.assertEqual(item["nextStatus"], "confirmed")
        self.assertEqual(item["nextSession"], "AMC")
        self.assertEqual(item["nextVerifiedOn"], "2026-12-31")
        self.assertEqual(item["asof"], "2026-12-30")
        self.assertEqual(fund.annotate_row(item)["nextStatus"], "unknown")
        self.assertEqual(fund.annotate_row(item)["nextSession"], "unknown")
        self.assertNotIn("nextConfirmationUrl", fund.annotate_row(item))

    def test_malformed_and_stale_evidence(self):
        for url in ("https://user:pass@example.com/notice", "https://example.com", "https://[",
                    "http://ir.example.com/notice", "https://ir.example.com/bad link", None):
            item = fund.annotate_row(self.base, {**self.announcement, "url": url}, review_asof="2026-12-31")
            self.assertEqual(item["nextStatus"], "unknown")
        for row in ({"stale": True}, {"next": "2027-01-13"}, {"next": None}, {"asof": "not-a-date"}):
            item = fund.annotate_row({**self.base, **row}, self.announcement, review_asof="2026-12-31")
            self.assertEqual(item["nextStatus"], "unknown")
        item = fund.annotate_row(self.base, self.announcement, review_asof="2027-01-15")
        self.assertEqual(item["nextStatus"], "unknown")

    def test_separate_session_evidence(self):
        row = {**self.base, "nextSession": "BMO", "nextSessionSource": "tradingview"}
        for override in ({"nextSession": "12:30"}, {"nextSessionSource": "issuer"},
                         {"nextSessionSource": None}, {"next": None}, {"stale": True}):
            self.assertEqual(fund.annotate_row({**row, **override})["nextSession"], "unknown")
        item = fund.annotate_row(row, {**self.announcement, "session": None}, review_asof="2026-12-31")
        self.assertEqual(item["nextStatus"], "confirmed")
        self.assertEqual(item["nextSession"], "BMO")
        self.assertEqual(item["nextSessionSource"], "tradingview")


if __name__ == "__main__":
    unittest.main()
