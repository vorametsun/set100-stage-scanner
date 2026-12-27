"""Offline regression tests. Uses synthetic prices only and writes to a temporary root."""
import json
from datetime import datetime, timezone
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_data as app
from price_quality import checked_prices, closed_day, repair


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 23, 7, tzinfo=timezone.utc)  # 14:00 Bangkok


now = Clock.now()
assert closed_day(now, "th").isoformat() == "2026-12-22"
assert closed_day(now.replace(hour=11), "th").isoformat() == "2026-12-23"
assert closed_day(now.replace(hour=20), "us").isoformat() == "2026-12-22"
assert closed_day(now.replace(hour=23), "us").isoformat() == "2026-12-23"
dates = pd.bdate_range(end="2026-12-23", periods=2350)
price = pd.Series(range(100, 100+len(dates)), index=dates, dtype=float)
daily = pd.DataFrame(dict(Open=price, High=price+1, Low=price-1, Close=price, Volume=100))
recent = daily.iloc[-200:-1]
assert len(repair(daily.iloc[:-20], recent)) == len(daily)-1
assert len(repair(daily.iloc[:-20], recent*2)) == len(recent)
names = list("ABCDE")
ysym = {s:s for s in names}
data = {s:daily for s in names + ["REF"]}
short = {}
calls = []


def download(keys, period):
    calls.append((keys, period))
    src = data if period == "10y" else short
    return {s:src[s] for s in keys if s in src}


data["B"] = pd.concat([daily.iloc[:-80], daily.iloc[-10:]])
prices, session = checked_prices("th", now, names, ysym, ["REF"], {}, download)
assert session == "2026-12-22" and len(prices["B"]) == 9
assert app.summarize(prices["B"], "th", now)[0]["h52"] is None
short["B"] = recent
prices, _ = checked_prices("th", now, names, ysym, ["REF"], {}, download)
assert len(prices["B"]) == len(daily)-1 and (["B"], "2y") in calls
data["B"] = daily
short.clear()
prices, _ = checked_prices("th", now, names, ysym, [], {}, download, {"B":"2026-08-04"})
assert prices["B"].index[0].date().isoformat() == "2026-08-04"
assert not app.summarize(prices["B"], "th", now)[0]["orbitWeeks"]
data["ONE"] = daily.tail(2)

with TemporaryDirectory() as tmp, patch.object(app, "ROOT", Path(tmp)), \
        patch.object(app, "datetime", Clock), patch.object(app, "download", download), \
        patch.object(sys, "argv", ["fetch_data.py", "th"]):
    root = Path(tmp)
    (root/"config").mkdir()
    cfg = {"th":{"universe_file":"stocks.txt", "indices":[["ONE","One"], ["REF", "Reference"]], "benchmark":["ONE","REF"]}}
    (root/"config/markets.json").write_text(json.dumps(cfg))
    (root/"stocks.txt").write_text("\n".join(names))
    read = lambda path: json.loads((root/"data"/path).read_text())
    snapshot = lambda: {p:p.read_bytes() for p in (root/"data").rglob("*.json")}
    app.main()
    before = read("th.json")
    assert before["sessionDate"] == "2026-12-22"
    assert before["benchmark"] == read("portfolio-th.json")["benchmark"] == "REF"
    assert before["missing"] == ["ONE"]
    first = before["rows"][0]
    assert first["c"] == price.iloc[-2]
    replay = read("replay/th-0.json")["A"]
    assert replay[-1][2] == first["orbitWeeks"][-1]["age"] > 170
    chart = read("charts/th/A.json")
    assert chart["c"][-1] == first["c"] and len(chart["c"]) == 170
    data["A"] = daily.iloc[:-5]
    app.main()
    after = read("th.json")
    assert after["rows"][0] == dict(first, stale=True) and after["missing"] == ["A", "ONE"]
    assert read("charts/th/A.json") == chart and read("replay/th-0.json")["A"] == replay
    assert read("portfolio-th.json")["assets"]["A"]["stale"]
    saved = snapshot()
    for lost in (2, 5):
        for symbol in names[:lost]:
            data[symbol] = daily.iloc[:-5]
        try:
            app.main()
        except ValueError:
            pass
        else:
            raise AssertionError("market coverage/regression did not block publication")
        assert snapshot() == saved
print("Market session, retry, gap, replay, portfolio, and stale-price checks passed")


# Confirm one batched POST with a still-open session, completed sessions, invalid
# prices/volumes, a spot-only index and a TDEX overlap that must not replace Yahoo.
from price_quality import supplement_thai, valid_bar

def candle(day, close, volume=45):
    ts = int(pd.Timestamp(day + " 09:55:00", tz="Asia/Bangkok").timestamp())
    return [ts, close, close+1, close-1, close, volume]


assert not valid_bar(["2026-12-22", 12, 10, 8, 9, 5], session)
assert not valid_bar(["2026-12-22", 9, 10, 8, 9, -1], session)
assert not valid_bar(["2026-12-22", 9, 10, 8, 9, None], session)
assert not valid_bar(["2026-12-22", 9, 10, 8, float("nan"), 4], session)
feed = {"data": [
    {"s": "SET:BANPU", "d": candle("2026-12-23", 12.1) + candle("2026-12-22", 12.15)
                             + candle("2026-12-21", 12.15)},
    {"s": "SET:SET", "d": candle("2026-12-23", 1455, None) + candle("2026-12-22", 1454, None)},
    {"s": "SET:TDEX", "d": candle("2026-12-22", 9.90) + candle("2026-12-21", 9.88)
                            + candle("2026-12-18", 91)},
    {"s": "SET:OTHER", "d": candle("2026-12-22", 8)},
]}
with TemporaryDirectory() as tmp, patch.object(app, "ROOT", Path(tmp)), \
        patch.object(app, "datetime", Clock), patch.object(app, "download", download), \
        patch.object(sys, "argv", ["fetch_data.py", "th"]), patch("price_quality.requests.post") as post:
    post.return_value.json.return_value = feed
    root = Path(tmp)
    (root/"config").mkdir()
    cfg = {"th":{"universe_file":"stocks.txt", "indices":[["^SET.BK","SET"], ["TDEX.BK","ETF"]],
                 "benchmark":["^SET.BK","TDEX.BK"], "tradingview_fallback":True, "yahoo_suffix":".BK",
                 "history_starts":{"BANPU":"2026-08-04"}}}
    (root/"config/markets.json").write_text(json.dumps(cfg))
    (root/"stocks.txt").write_text("BANPU\nA\nB\nC\nD")
    data = {s+".BK":daily for s in "ABCD"}
    data["BANPU.BK"] = daily.loc[:"2026-08-11"]
    data["TDEX.BK"] = daily.loc[:"2026-12-18"]
    app.main()
    assert post.call_count == 1
    assert set(post.call_args.kwargs["json"]["symbols"]["tickers"]) == {"SET:BANPU","SET:TDEX","SET:SET"}
    published = read("th.json")
    assert published["sessionDate"] == session == "2026-12-22"
    assert published["spot"] == {"sym":"^SET.BK", "date":session, "c":1454, "source":"TradingView"}
    assert published["benchmark"] == "TDEX.BK" and published["missing"] == ["^SET.BK"]
    assert published["indices"][0]["source"] == published["rows"][0]["source"] == "TradingView"
    assert published["rows"][0]["c"] == 12.15 and published["rows"][0]["orbitWeeks"] == []
    assert read("charts/th/BANPU.json")["v"] == [90]
    assert read("portfolio-th.json")["prices"]["2026-12-18"] == price.loc["2026-12-18"]
    assert read("portfolio-th.json")["prices"][session] == 9.90
    assert len(published["fallbackBars"]["TDEX.BK"]) == 2
    post.return_value.json.return_value = {"data":[{"s":"SET:BANPU","d":candle("2026-12-23", 12.10)}]}
    next_frames, updated = {"BANPU.BK":None}, {}
    supplement_thai(next_frames, "2026-12-23", published, updated)
    assert len(updated["fallbackBars"]["BANPU.BK"]) == len(next_frames["BANPU.BK"]) == 3
    assert next_frames["BANPU.BK"]["Close"].iloc[-1] == 12.10
print("Thai fallback cutoff, validation, benchmark, source, and history checks passed")

# A verified closing session may survive a provider rollback. Its update time is unchanged.
with TemporaryDirectory() as tmp, patch.dict(app.os.environ, {"GITHUB_OUTPUT": ""}):
    path = Path(tmp) / "us.json"
    folder = path.parent / "replay"
    folder.mkdir()
    days = ["2026-12-11", "2026-12-18"]
    (folder / path.name).write_text(json.dumps({"weeks": days, "parts":["part.json"]}))
    (folder / "part.json").write_text(json.dumps({"X":[[100,2,190],[102,2,191]]}))
    row = dict(sym="X", date=session, c=103, radar=dict(week=days[-1],age=115),
               orbitWeeks=[dict(week=d,stage=2,age=114+i) for i,d in enumerate(days)])
    previous = dict(rows=[row], updated="original")
    assert app.retain_current(path, previous, session)
    saved = json.loads(path.read_text())
    assert saved["updated"] == "original" and saved["rows"][0]["c"] == 103
    assert saved["rows"][0]["radar"]["age"] == saved["rows"][0]["orbitWeeks"][-1]["age"] == 191
    assert not app.retain_current(path, previous, "2026-12-23")
print("Prior close and legacy Stage age checks passed")

# A null close with intact OH(L)V is common in Yahoo's last US daily candle.
from price_quality import us_close, supplement_us, OlderSession
ts = pd.Timestamp("2026-12-22 16:00:02", tz="America/New_York")
meta = dict(symbol="LNG", exchangeTimezoneName="America/New_York", instrumentType="EQUITY",
            regularMarketTime=ts, regularMarketPrice=311.44)
bar = pd.DataFrame([[319.33, 319.78, 310.89, float("nan"), 2700000]],
                   columns=["Open","High","Low","Close","Volume"], index=[ts.normalize()])
for stamp in (ts, int(ts.timestamp())):
    closed = us_close(bar, "LNG", dict(meta, regularMarketTime=stamp), now)
    assert closed.Close.iloc[-1] == 311.44 and pd.isna(bar.Close.iloc[-1])
for reject in [dict(regularMarketTime=ts-pd.Timedelta(minutes=1)), dict(regularMarketTime=ts-pd.Timedelta(days=1)),
               dict(regularMarketTime=None), dict(symbol="OTHER"), dict(regularMarketPrice=320),
               dict(instrumentType="CURRENCY"), dict(exchangeTimezoneName="UTC")]:
    assert us_close(bar, "LNG", dict(meta, **reject), now) is bar
assert us_close(bar, "LNG", meta, ts) is bar  # 16:00 in New York, cutoff not reached
assert us_close(closed, "LNG", dict(meta, regularMarketPrice=315), now) is closed
assert pd.isna(us_close(bar.assign(Open=325), "LNG", meta, now).Close.iloc[-1])

def us_bar(day, price):
    return [int(pd.Timestamp(day+" 09:30", tz="America/New_York").timestamp()), price, price+1, price-1, price, 20]

prior = pd.DataFrame({"Close":[88.0]}, index=pd.to_datetime(["2026-12-21"]))
for previous_price, stored, expected in [(88,86.36,True),(89,86.36,False),(88,87,False)]:
    today = us_bar(session,86.36) + us_bar("2026-12-21",previous_price)
    for candles in [today, us_bar("2026-12-23",90)+today]:
        with patch("price_quality.daily_quotes", return_value=[{"s":"NYSE:CRH","d":candles}]):
            result, prices = {}, {"CRH":prior}
            supplement_us(prices,session,{"CRH":"CRH"},{"CRH":{"date":session,"c":stored}},result)
            assert bool(result) == expected
            assert prices["CRH"].Close.iloc[-1] == (86.36 if expected else 88)
data = {s:daily for s in names + ["REF","USDTHB=X"]}
data["B"] = daily.iloc[:-5]
try:
    checked_prices("us", now, names, ysym, ["REF"], {"sessionDate":session}, download)
except OlderSession:
    pass
else:
    raise AssertionError("incomplete same-day replacement should be retained")
print("US dated close, overlap, session and coverage checks passed")


# A rolling one-day Yahoo response must not erase the previous effective SET
# candle. Keep Yahoo's actual quote when the two sources agree at its precision.
def quote(day, close):
    return pd.DataFrame([[close, close+1, close-1, close, 100]],
                        columns=["Open", "High", "Low", "Close", "Volume"],
                        index=[pd.Timestamp(day)])


def stored(day, close=1467, volume=None):
    return [day, close, close+1, close-1, close, volume]


index_key = "^SET.BK"
banpu = "BANPU.BK"
begins = {banpu: "2026-08-04"}
sessions = {"2026-12-23", "2026-12-24", "2026-12-25"}
friday = {index_key: quote("2026-12-25", 1467.00003), banpu: quote("2026-12-25", 12)}
previous = {"fallbackBars": {banpu: [stored("2026-08-03", 15, 43)]}}
saved = {}
quotes = [{"s": "SET:SET", "d": candle("2026-12-25", 1467, None)
           + candle("2026-12-24", 1464, None) + candle("2026-12-23", 1453, None)},
          {"s": "SET:BANPU", "d": candle("2026-12-25", 12) + candle("2026-12-24", 12.1)}]
with patch("price_quality.daily_quotes", return_value=quotes) as batch:
    supplement_thai(friday, max(sessions), previous, saved, begins, sessions)
    assert batch.call_count == 1
assert len(friday[index_key]) == len(saved["fallbackBars"][index_key]) == 3
assert friday[index_key]["Close"].iloc[-1] == 1467.00003
assert not friday[index_key].attrs["thai_fallback_close"]
assert len(saved["fallbackBars"][banpu]) == len(friday[banpu]) == 2
assert saved["spot"]["c"] == 1467

monday = "2026-12-28"
following = {index_key: quote(monday, 1470), banpu: None}
another = {}
with patch("price_quality.daily_quotes", return_value=[
        {"s":"SET:SET", "d":candle(monday, 1470, None)},
        {"s":"SET:BANPU", "d":candle(monday, 12.2)}]):
    supplement_thai(following, monday, saved, another, begins, sessions | {monday})
assert following[index_key]["Close"].tolist() == [1453, 1464, 1467, 1470]
assert following[banpu]["Close"].tolist() == [12.1, 12, 12.2]
assert following[banpu].attrs["thai_fallback_close"]
assert not app.summarize(following[banpu], "th", now.replace(day=28))[0]["orbitWeeks"]

# Reject a mismatched current close. Never use a proxy or cached disputed series.
conflicting = {index_key: quote("2026-12-25", 1700)}
without = {}
with patch("price_quality.daily_quotes", return_value=quotes):
    supplement_thai(conflicting, max(sessions), saved, without, begins, sessions)
assert not without and len(conflicting[index_key]) == 1

# The real index needs an unbroken calendar AND the existing ORBIT and p6 gates.
history = pd.bdate_range(end="2026-12-25", periods=215).strftime("%Y-%m-%d").tolist()
for skip, expected_count in [(None, 215), (history[4], 210), (history[-2], 1)]:
    prior_bars = [stored(day) for day in history if day != skip]
    ready = {index_key: quote(history[-1], 1467)}
    with patch("price_quality.daily_quotes", return_value=[]):
        supplement_thai(ready, history[-1], {"fallbackBars": {index_key: prior_bars}}, {},
                        trading_days=set(history))
    assert len(ready[index_key]) == expected_count
    stats, _ = app.summarize(ready[index_key], "th", now.replace(day=26))
    assert bool(stats["orbitWeeks"]) == (expected_count == 215)
    assert (stats["p6"] is not None) == (expected_count >= 127)
unverified = {index_key: quote(history[-1], 1467)}
with patch("price_quality.daily_quotes", return_value=[]):
    supplement_thai(unverified, history[-1],
                    {"fallbackBars": {index_key: [stored(day) for day in history[:-1]]}}, {},
                    trading_days=set(history))
assert len(unverified[index_key]) == 1
print("SET history persistence, source conflicts, trading-day gaps and relisting checks passed")

# A stale relisting response with no overlap must never be spliced onto TV.
separate = {banpu: quote("2026-12-23", 12)}
with patch("price_quality.daily_quotes", return_value=quotes):
    supplement_thai(separate, max(sessions), previous, {}, begins, sessions)
assert separate[banpu]["Close"].tolist() == [12.1, 12]
# A date outside the observed market sessions cannot anchor a join.
ignored = {banpu: quote("2026-12-23", 12)}
cache = {}
with patch("price_quality.daily_quotes", return_value=quotes):
    supplement_thai(ignored, max(sessions), previous, cache, begins, {max(sessions)})
assert len(ignored[banpu]) == len(cache["fallbackBars"][banpu]) == 1
assert ignored[banpu].attrs["thai_fallback_close"]
