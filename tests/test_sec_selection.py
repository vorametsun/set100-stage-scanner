"""SEC selection regressions. Uses synthetic Companyfacts and Submissions only."""
import json
import os
from datetime import date
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_sec_fundamentals as sec


Q2 = dict(accn="0000000001-26-000001", form="10-Q", filed="2026-07-21",
          fy=2026, fp="Q2", start="2026-04-01", end="2026-06-30", val=90)
Q3 = dict(Q2, accn="0000000001-26-000002", fp="Q3", filed="2026-10-23",
          start="2026-07-01", end="2026-09-30", val=99)
SBC = "ShareBasedCompensation"
OCF = "NetCashProvidedByUsedInOperatingActivities"


def history(*rows):
    columns = {"form": "form", "accessionNumber": "accn", "filingDate": "filed",
               "reportDate": "end", "items": "items"}
    return {"cik": "0000000001", "filings": {"recent": {
        col: [row.get(key, "") for row in rows] for col, key in columns.items()}}}


def facts(**data):
    return {"cik": 1, "facts": {"us-gaap": {
        key: {"units": {"USD/shares" if "PerShare" in key else "USD": rows}}
        for key, rows in data.items()}}}


class FilingSelectionTest(unittest.TestCase):
    def test_newer_submission_blocks_old_metrics(self):
        row = sec.summarize(facts(NetIncomeLoss=[Q2]), 1, history(Q3, Q2))
        self.assertEqual(row["filingStatus"], "filing_without_matching_facts")
        self.assertEqual(row["periodOfReport"], Q3["end"])
        self.assertEqual(row["filedDate"], Q3["filed"])
        self.assertEqual(row["accession"], Q3["accn"])
        self.assertEqual(row["extractableFiling"]["factEnd"], Q2["end"])
        self.assertEqual(row["metrics"], {})
        self.assertNotIn("ttm", row)

    def test_newer_ytd_and_eps_prevent_silent_carry_forward(self):
        for tag, observation in [(OCF, dict(Q3, start="2026-01-01")), ("EarningsPerShareDiluted", Q3)]:
            doc = facts(NetIncomeLoss=[Q2], **{tag: [observation]})
            row = sec.summarize(doc, 1)
            self.assertEqual(row["filingStatus"], "newer_facts_candidate")
            self.assertEqual(row["end"], Q3["end"])
            self.assertIsNone(row["periodOfReport"])
            self.assertEqual(row["metrics"], {})
            self.assertEqual(sec.summarize(doc, 1, history(Q2))["filingStatus"], "submissions_behind_facts")

    def test_no_matching_metrics_or_wrong_cik(self):
        row = sec.summarize(facts(), 1, history(Q3))
        self.assertEqual(row["metrics"], {})
        self.assertIsNone(row["extractableFiling"])
        invalid = history(Q3)
        invalid["cik"] = 2
        row = sec.summarize(facts(NetIncomeLoss=[Q2]), 1, invalid)
        self.assertEqual(row["filingStatus"], "invalid_submissions")
        self.assertIsNone(row["latestFiling"])
        self.assertIsNone(row["filingWarnings"])

    def test_strict_accession_and_amendments(self):
        conflicting = dict(Q3, accn="0000000001-26-000099")
        row = sec.summarize(facts(NetIncomeLoss=[conflicting]), 1, history(Q3))
        self.assertEqual(row["accession"], Q3["accn"])
        self.assertEqual(row["metrics"], {})
        amended = dict(Q3, form="10-Q/A", accn="0000000001-26-000003", filed="2026-11-03")
        row = sec.summarize(facts(NetIncomeLoss=[Q3]), 1, history(Q2, amended, Q3))
        self.assertEqual(row["latestFiling"]["accession"], amended["accn"])
        self.assertEqual(row["metrics"], {})
        prior_amended = dict(amended, end=Q2["end"])
        row = sec.summarize(facts(NetIncomeLoss=[Q3]), 1, history(prior_amended, Q3))
        self.assertEqual(row["filingStatus"], "matched")
        self.assertEqual(row["metrics"]["netIncome"]["value"], 99)

    def test_warn_only_selected_recent_items(self):
        nt = dict(Q2, form="NT 10-Q", end="")
        event = dict(Q3, form="8-K", items="4.02, 1.05,3.01,9.01,14.02")
        row = sec.summarize(facts(Revenues=[Q3]), 1, history(Q3, nt, event, dict(event, items="2.02")))
        self.assertEqual([e["form"] for e in row["filingWarnings"]], ["NT 10-Q", "8-K"])
        self.assertEqual(row["filingWarnings"][1]["items"], ["1.05", "3.01", "4.02"])
        self.assertTrue(row["warningItemsChecked"])

    def test_sbc_period_and_currency(self):
        doc = facts(NetIncomeLoss=[Q3], **{SBC: [Q2, dict(Q3, val=0), dict(Q3, start="2026-01-01", val=34)]})
        row = sec.summarize(doc, 1, history(Q3))
        self.assertEqual(row["metrics"]["shareBasedComp"]["value"], 0)
        self.assertEqual(row["metrics"]["shareBasedCompYtd"]["value"], 34)
        units = doc["facts"]["us-gaap"][SBC]["units"]
        units["EUR"] = units.pop("USD")
        self.assertNotIn("shareBasedComp", sec.summarize(doc, 1, history(Q3))["metrics"])

    def test_submissions_preloaded_only(self):
        with TemporaryDirectory() as path, patch.dict(os.environ, SEC_SUBMISSIONS_DIR=path), \
                patch.object(sec, "download", return_value=facts(Revenues=[Q3])) as fetch:
            self.assertIsNone(sec.read_submissions(1))
            (Path(path) / "CIK0000000001.json").write_text(json.dumps(history(Q3)))
            row = sec.issuer_facts(1)
            self.assertEqual(row["filingStatus"], "matched")
            fetch.assert_called_once_with(sec.FACTS.format(cik=1))

    def test_404_with_preloaded_periodic_filing(self):
        absent = sec.HTTPError("offline", 404, "missing companyfacts", {}, None)
        with patch.object(sec, "read_submissions", return_value=history(Q3)), \
                patch.object(sec, "download", side_effect=absent) as fetch:
            row = sec.issuer_facts(1)
        fetch.assert_called_once_with(sec.FACTS.format(cik=1))
        self.assertEqual(row["filingStatus"], "filing_without_matching_facts")
        self.assertEqual(row["accession"], Q3["accn"])
        self.assertEqual(row["metrics"], {})

    def test_no_submissions_and_retained_row(self):
        year = dict(Q2, form="10-K", fy=2025, fp="FY", filed="2026-02-10",
                    start="2025-01-01", end="2025-12-31", val=210)
        current = dict(Q3, start="2026-01-01", val=175)
        previous = dict(Q3, start="2025-01-01", end="2025-09-30", val=130)
        doc = facts(NetIncomeLoss=[Q3], **{OCF: [year, current, previous]})
        row = sec.summarize(doc, 1)
        self.assertIsNone(row["latestFiling"])
        self.assertEqual(row["filingStatus"], "submissions_unavailable")
        self.assertEqual(row["metrics"]["netIncome"]["value"], 99)
        self.assertEqual(row["metrics"]["operatingCashFlowYtd"]["value"], 175)
        self.assertNotIn("operatingCashFlow", row["metrics"])
        self.assertEqual(row["ttm"]["operatingCashFlow"]["value"], 255)
        self.assertEqual(row["ttm"]["operatingCashFlow"]["start"], "2025-10-01")
        retained = sec.retained_filing(row)
        self.assertTrue(retained["stale"])
        self.assertEqual(retained["metrics"], {})
        self.assertEqual(retained["ttm"], {})
        self.assertEqual(retained["accession"], Q3["accn"])

    def test_no_bridge_using_conflicting_fiscal_period(self):
        year = dict(Q2, form="10-K", fy=2025, fp="FY", filed="2026-02-10",
                    start="2025-01-01", end="2025-12-31", val=210)
        previous = dict(Q3, start="2025-01-01", end="2025-09-30", val=130)
        for invalid in [dict(Q3, fp="Q2"), dict(Q3, fy=2025)]:
            current = dict(invalid, start="2026-01-01", val=175)
            doc = facts(NetIncomeLoss=[Q3, year, previous, current])
            self.assertNotIn("netIncome", sec.summarize(doc, 1, history(Q3))["ttm"])


class ReviewedIndexTest(unittest.TestCase):
    def setUp(self):
        class ReviewDay(date):
            @classmethod
            def today(cls):
                return cls(2026, 12, 31)

        self.ref = dict(sec.filing_ref(1, Q3), periodOfReport=Q3["end"], reviewedOn="2026-12-31")
        self.ref["url"] = self.ref["url"][:-1]
        for override in (patch.object(sec, "date", ReviewDay),
                         patch.object(sec, "_reference_table", return_value={"1": self.ref})):
            override.start()
            self.addCleanup(override.stop)

    def test_reviewed_index_and_exact_facts(self):
        with patch.object(sec, "download", return_value=facts(NetIncomeLoss=[Q2, Q3])) as get, \
                patch.object(sec, "read_submissions", return_value=None):
            row = sec.issuer_facts(1)
        get.assert_called_once_with(sec.FACTS.format(cik=1))
        self.assertEqual(row["filingStatus"], "reviewed_index")
        self.assertEqual(row["indexReviewedOn"], self.ref["reviewedOn"])
        self.assertEqual(row["periodOfReport"], Q3["end"])
        self.assertEqual(row["url"], self.ref["url"])
        self.assertEqual(row["metrics"]["netIncome"]["value"], Q3["val"])
        for key in ("latestFiling", "warningItemsChecked", "filingWarnings"):
            self.assertIsNone(row[key])

    def test_no_carry_over_from_prior_period(self):
        for doc in (facts(NetIncomeLoss=[Q2]), facts()):
            row = sec.summarize(doc, 1)
            self.assertEqual(row["filingStatus"], "filing_without_matching_facts")
            self.assertEqual(row["periodOfReport"], Q3["end"])
            self.assertEqual(row["accession"], Q3["accn"])
            self.assertEqual(row["metrics"], {})
            self.assertNotIn("ttm", row)

    def test_supplement_is_exact_and_never_substitutes_for_facts(self):
        metrics = {key: dict(value=0, label=key, start="2026-01-01" if key.endswith("Ytd") else Q3["start"],
                             basis="ytd" if key.endswith("Ytd") else "quarter", end=Q3["end"], currency="USD")
                   for key in ("revenue", "netIncome", "revenueYtd", "netIncomeYtd", "operatingCashFlowYtd")}
        url = self.ref["url"].rsplit("/", 1)[0]+"/statement.htm"
        self.ref["reviewedHTML"] = dict(scope="Consolidated", url=url, metrics=metrics)
        row = sec.summarize(facts(), 1)
        sec.add_statement_review(row)
        self.assertEqual(row["reviewedHTML"]["accession"], Q3["accn"])
        self.assertEqual(row["metrics"], {})
        self.assertNotIn("reviewedHTML", sec.retained_filing(row))
        for diff in (dict(estimated=True, stale=True), dict(cik=2), dict(accession=Q2["accn"]),
                     dict(end=Q2["end"]), dict(metrics=metrics), dict(filedDate="2026-11-15")):
            other = dict(row, **diff)
            sec.add_statement_review(other)
            self.assertNotIn("reviewedHTML", other)
        self.ref["reviewedHTML"]["jointFilerCik"] = "2"
        sec.add_statement_review(row)
        self.assertNotIn("reviewedHTML", row)
        self.ref["reviewedHTML"]["url"] = url.replace("/data/1/", "/data/2/")
        sec.add_statement_review(row)
        self.assertIn("reviewedHTML", row)
        metrics["netIncome"]["end"] = Q2["end"]
        sec.add_statement_review(row)
        self.assertNotIn("reviewedHTML", row)

    def test_protect_other_evidence(self):
        conflicting = dict(Q3, accn="0000000001-26-000009")
        amendment = dict(conflicting, form="10-Q/A", filed="2026-10-25")
        later = dict(Q3, end="2026-10-03", accn="0000000001-26-000004", filed="2026-10-29")
        for selected in (conflicting, amendment, later):
            row = sec.summarize(facts(NetIncomeLoss=[selected]), 1)
            self.assertEqual(row["accession"], selected["accn"])
            self.assertNotIn("indexReviewedOn", row)
        row = sec.summarize(facts(NetIncomeLoss=[Q2], EarningsPerShareDiluted=[later]), 1)
        self.assertEqual(row["filingStatus"], "newer_facts_candidate")
        self.assertEqual(row["accession"], later["accn"])
        row = sec.summarize(facts(NetIncomeLoss=[Q2]), 1, history(Q2))
        self.assertEqual(row["filingStatus"], "matched")
        self.assertEqual(row["accession"], Q2["accn"])

    def test_validate_issuer_accession_and_dates(self):
        for invalid in (dict(url=sec.filing_ref(2, Q3)["url"]), dict(accession=Q2["accn"]),
                        dict(periodOfReport="2026-02-30"), dict(reviewedOn="2027-01-01"),
                        dict(reviewedOn="2026-01-01"), dict(form="8-K")):
            with patch.dict(self.ref, invalid):
                self.assertIsNone(sec.reviewed_index(1, Q2, Q2))
        self.assertIsNone(sec.reviewed_index(2, Q2, Q2))


if __name__ == "__main__":
    unittest.main()
