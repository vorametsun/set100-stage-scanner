"""Offline checks for STAGE 1.1.0-preview.3. No live downloads."""
import json
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_data as app


NOW = datetime(2026, 12, 29, 23, tzinfo=timezone.utc)
END = date(2026, 12, 25)


def daily():
    dates = pd.bdate_range("2023-01-02", "2026-12-29").difference([pd.Timestamp(END)])
    amounts = pd.Series(range(len(dates)), index=dates, dtype=float)
    close = 100 + amounts / 100
    return pd.DataFrame({"Close": close, "Open": close, "Low": close-1, "High": close+1,
                         "Adj Close": close * .94, "Volume": 1000 + amounts,
                         "Stock Splits": 0.0})


def summary(d):
    return app.summarize(d, "us", NOW, outcomes=[])


class GrokTechnical(unittest.TestCase):
    def test_ohlcv_pivot_adjusted_and_partial_week(self):
        d = daily()
        d.loc["2026-07-08", "High"] = 170.125  # not the final observation
        d.loc["2026-06-19", "High"] = 290
        d.loc["2026-12-23", ["High", "Low"]] = [200., 85.]
        row, chart = summary(d)
        self.assertTrue(row["rowIncludesOpenWeek"])
        self.assertEqual(row["priceBasis"], "provider_close_auto_adjust_false")
        self.assertEqual(row["schemaVersion"], "1.1.0-preview.3")
        self.assertEqual({len(chart[k]) for k in ("t", "h", "l", "c", "v")}, {170})
        self.assertEqual((chart["h"][-2], chart["l"][-2]), (200., 85.))
        bar = row["orbitWeeks"][-1]
        self.assertEqual(bar["pivotStatus"], "available")
        self.assertEqual(bar["adjustedBasis"], "provider_adj_close")
        self.assertEqual((bar["week"], bar["lastTradeDate"]), ("2026-12-25", "2026-12-24"))
        self.assertEqual((bar["high"], bar["low"], bar["h26_prior"]), (200., 85., 170.125))
        self.assertEqual(bar["gap26Pct"], round(100*(bar["close"]/170.125-1), 4))
        w = d.loc[:"2026-12-24"].resample("W-FRI").agg(
            {"Volume": "sum", "Adj Close": "last", "Close": "last"})
        self.assertEqual(bar["volume"], w.Volume.iloc[-1])
        self.assertEqual(bar["vr30"], round(w.Volume.iloc[-1]/w.Volume.iloc[-31:-1].mean(), 2))
        self.assertEqual(bar["s30Adjusted"], round(w["Adj Close"].tail(30).mean(), 4))
        self.assertEqual(bar["pctAboveS30"], round(100*(bar["close"]/w.Close.tail(30).mean()-1), 4))
        self.assertEqual(bar["rsi14"], 100.)
        d.loc["2026-12-28":, :] = 1000000
        changed, _ = summary(d)
        self.assertEqual(changed["orbitWeeks"], row["orbitWeeks"])
        self.assertNotEqual(changed["s30"], row["s30"])
        friday = summary(d.loc[:"2026-12-18"])[0]
        self.assertFalse(friday["rowIncludesOpenWeek"])
        self.assertEqual(friday["orbitWeeks"][-1], row["orbitWeeks"][-2])
        json.dumps(row, allow_nan=False)

    def test_missing_inputs_are_not_substituted(self):
        d = daily()
        d.loc["2026-12-24", "Adj Close"] = float("nan")
        d.loc["2026-12-01", "High"] = float("nan")
        d.loc["2026-12-21", "Volume"] = float("nan")
        d.loc["2026-12-22", "Low"] = float("nan")
        row, chart = summary(d)
        self.assertEqual(row["orbitWeeks"][-1]["pivotStatus"], "unavailable")
        self.assertIsNone(chart["l"][-2])
        self.assertIsNone(chart["h"][-5])
        for key in ("s30Adjusted", "h26_prior", "gap26Pct", "breakout26", "low", "vr30", "volume"):
            self.assertIsNone(row["orbitWeeks"][-1][key], key)
        self.assertIsNotNone(row["orbitWeeks"][-2]["s30Adjusted"])
        no_adj, _ = summary(d.drop(columns=["Adj Close"]))
        for key in ("s30Adjusted", "closeAdjusted", "h26_priorAdjusted",
                    "gap26PctAdjusted", "slope5wAdjusted", "breakout26Adjusted"):
            self.assertIsNone(no_adj["orbitWeeks"][-1][key], key)
        self.assertIsNone(no_adj["orbitWeeks"][-1]["adjustedBasis"])
        json.dumps([row, chart], allow_nan=False)

    def test_adjust_each_day_before_pivot_exclude_current_and_future(self):
        d = daily()
        d.loc["2026-06-19", "High"] = 600.  # outside t-26
        d.loc["2026-12-14", "High"] = 200.
        d.loc["2026-12-17", "High"] = 180.
        d.loc["2026-12-23", "High"] = 500.  # inside current week
        for day, factor in (("2026-12-14", .5), ("2026-12-17", .9),
                            ("2026-12-18", .98), ("2026-12-24", .97)):
            d.loc[day, "Adj Close"] = d.loc[day, "Close"] * factor
        row, _ = summary(d)
        bar = row["orbitWeeks"][-1]
        self.assertEqual(bar["h26_prior"], 200.)
        self.assertEqual(bar["h26_priorAdjusted"], 162.)
        close = d.loc["2026-12-24", "Adj Close"]
        self.assertEqual(bar["closeAdjusted"], round(close, 4))
        self.assertEqual(bar["gap26PctAdjusted"], round(100 * (close/162-1), 4))
        last = d.loc[:"2026-12-24", "Adj Close"].resample("W-FRI").last()
        slope = 100 * (last.iloc[-30:].sum()/last.iloc[-35:-5].sum()-1)
        self.assertEqual(bar["slope5wAdjusted"], round(slope, 4))
        d.loc["2026-12-28":, ["High", "Adj Close"]] = 100000.
        self.assertEqual(summary(d)[0]["orbitWeeks"], row["orbitWeeks"])

    def test_adjusted_pivot_requires_every_prior_observation(self):
        for value in (float("nan"), 0., -1., float("inf")):
            d = daily()
            d.loc["2026-10-14", "Adj Close"] = value
            bar = summary(d)[0]["orbitWeeks"][-1]
            self.assertIsNotNone(bar["s30Adjusted"])  # Wednesday, not the weekly close
            self.assertIsNotNone(bar["h26_prior"])
            self.assertIsNone(bar["h26_priorAdjusted"])
            self.assertIsNone(bar["gap26PctAdjusted"])
            self.assertIsNone(bar["breakout26Adjusted"])
        d = daily()
        d.loc["2026-12-24", "Adj Close"] = float("nan")
        bar = summary(d)[0]["orbitWeeks"][-1]
        self.assertIsNotNone(bar["h26_priorAdjusted"])
        for key in ("closeAdjusted", "s30Adjusted", "slope5wAdjusted", "gap26PctAdjusted"):
            self.assertIsNone(bar[key])
        d = daily().drop(pd.bdate_range("2026-10-12", "2026-10-16"))
        bar = summary(d)[0]["orbitWeeks"][-1]
        self.assertIsNone(bar["h26_priorAdjusted"])
        self.assertIsNone(bar["slope5wAdjusted"])
        self.assertIsNone(bar["breakout26Adjusted"])

    def test_adjusted_breakout_has_its_own_price_pivot_and_slope(self):
        def bar(raw, adjusted, oldest=90., daily_volume=150.):
            d = daily()
            d.loc[:, ["Close", "Open", "Low", "High", "Adj Close", "Volume"]] = [
                100., 100., 99., 101., 90., 80.]
            d.loc["2026-05-01", "Adj Close"] = oldest  # t-34, outside pivot window
            d.loc["2026-12-21":"2026-12-24", "Volume"] = daily_volume
            d.loc["2026-12-24", ["Close", "High", "Adj Close"]] = [raw, raw+1., adjusted]
            return summary(d)[0]["orbitWeeks"][-1]
        a, b = bar(100., 95.), bar(105., 90.)
        self.assertEqual((a["breakout26"], a["breakout26Adjusted"]), (False, True))
        self.assertEqual((b["breakout26"], b["breakout26Adjusted"]), (True, False))
        # A displayed tie can conceal a strictly positive adjusted price gap.
        tiny = bar(100., 90.900001)
        self.assertEqual(tiny["closeAdjusted"], tiny["h26_priorAdjusted"])
        self.assertTrue(tiny["breakout26Adjusted"])
        for oldest, expected in ((95.0001, False), (94.9999, True)):
            value = bar(105., 95., oldest=oldest)
            self.assertTrue(value["breakout26"])
            self.assertEqual(value["slope5wAdjusted"], 0.)
            self.assertIs(value["breakout26Adjusted"], expected)
        self.assertFalse(bar(105., 95., daily_volume=149.99)["breakout26Adjusted"])
        self.assertIsNone(bar(105., 95., daily_volume=float("nan"))["breakout26Adjusted"])
        self.assertIsNone(bar(105., float("nan"))["breakout26Adjusted"])

    def test_five_week_slope_wins_conflicts_in_both_directions(self):
        dates = [END-timedelta(weeks=i) for i in reversed(range(60))]
        def bar(oldest, next_oldest=100.):
            c = [100.]*59 + [105.]
            c[-35], c[-34] = oldest, next_oldest
            return app.orbit_weeks(dates, c, [v+1 for v in c], [v-1 for v in c],
                                   [100.]*59+[150.], END, details=True)[-1]
        down, up = bar(110.), bar(90., 110.)
        self.assertTrue(down["slope"] > 0 > down["slope5w"])
        self.assertTrue(up["slope"] < 0 < up["slope5w"])
        self.assertFalse(down["breakout26"])
        self.assertTrue(up["breakout26"])
        self.assertTrue(down["breakout"] and up["breakout"])
        for old, expected in ((105., False), (104.9999, True), (105.0001, False)):
            value = bar(old)
            self.assertEqual(value["slope5w"], 0.)
            self.assertIs(value["breakout26"], expected)

    def test_breakout26_is_independent_and_unrounded(self):
        dates = [END-timedelta(weeks=i) for i in reversed(range(60))]
        def bars(closes, volume=150., details=True):
            return app.orbit_weeks(dates, closes, [v+1 for v in closes], [v-1 for v in closes],
                                   [100.]*59+[volume], END, details=details)
        rising = [100.]*58 + [102., 105.]
        current = bars(rising)[-1]
        self.assertTrue(current["breakout26"])
        self.assertFalse(current["breakout"])
        self.assertFalse(current["priceCross"])
        self.assertEqual(bars(rising, 149.99)[-1]["rvol"], 1.5)
        self.assertFalse(bars(rising, 149.99)[-1]["breakout26"])
        self.assertFalse(bars(rising[:-1]+[103.])[-1]["breakout26"])  # close == pivot
        falling = [300.]*33 + [100.]*26 + [105.]
        self.assertTrue(bars(falling)[-1]["breakout"])
        self.assertGreater(bars(falling)[-1]["gap26Pct"], 0)
        self.assertFalse(bars(falling)[-1]["breakout26"])
        for old, new in zip(bars(rising, details=False), bars(rising)):
            self.assertNotIn("breakout26", old)
            self.assertEqual(old, {k: new[k] for k in old})

    def test_wilder_seed_smoothing_and_edge_cases(self):
        self.assertIsNone(app.weekly_rsi14([1.]*14))
        self.assertIsNone(app.weekly_rsi14([1.]*18))
        self.assertEqual(app.weekly_rsi14(list(range(20, 1, -1))), 0.)
        prices = [100., 101.]*7+[100.]
        self.assertEqual(app.weekly_rsi14(prices), 50.)
        self.assertEqual(app.weekly_rsi14(prices+[102.]), round(100*8.5/15, 2))

    def test_source_action_flags_and_schema(self):
        d = daily()
        d.loc["2026-12-24", "Stock Splits"] = .25
        with patch.object(app.yf, "Ticker") as ticker:
            ticker.return_value.history.return_value = d
            frame = app.download_us(["EXAMPLE"], "10y", now=NOW)["EXAMPLE"]
            ticker.return_value.history.assert_called_once_with(
                period="10y", interval="1d", auto_adjust=False, actions=True)
        flags = app.action_flags(frame)
        self.assertEqual(flags["split"], "reported")
        self.assertEqual(flags["splits"], [{"date":"2026-12-24", "ratio":.25}])
        self.assertEqual(flags["spinOff"], "unknown")
        d.loc["2026-12-24", "Stock Splits"] = float("inf")
        self.assertEqual(app.action_flags(d)["split"], "unknown")
        doc = {"market":"us", "rows":[], "sessionDate":"2026-12-29"}
        app.publish_weekly_fields(doc, END, {}, 0)
        self.assertEqual(doc["schemaVersion"], "1.1.0-preview.3")
        self.assertFalse(doc["priceBasisDetails"]["autoAdjust"])


if __name__ == "__main__":
    unittest.main()
