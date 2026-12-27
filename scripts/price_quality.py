"""Validate a market batch before publishing any of its price files."""
from collections import Counter
from datetime import date, datetime, timedelta
import math
from zoneinfo import ZoneInfo

import pandas as pd
import requests


class OlderSession(ValueError):
    """An older batch may be discarded if we already have the final close."""


def closed_day(now, market):
    local = now.astimezone(ZoneInfo({"th": "Asia/Bangkok", "us": "America/New_York"}[market]))
    day = local.date() - timedelta(days=int(local.hour < 17))
    return day - timedelta(days=max(day.weekday() - 4, 0))


def clean(frame, limit):
    if frame is None or frame.empty:
        return None
    # Yahoo's daily index represents exchange-local dates, even when tz-aware.
    frame = frame.copy()
    frame.index = frame.index.tz_localize(None).normalize()
    frame = frame.loc[(frame.index <= pd.Timestamp(limit)) & (frame["Close"] > 0)]
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    return None if frame.empty else frame


def last(frame):
    return frame.index[-1].date().isoformat() if frame is not None else ""


def segment_start(frame):
    """A missing weekly bar inside recent history must not compress the SMA."""
    if frame is None or len(frame) < 2:
        return 0
    dates = frame.index.to_period("W-FRI").asi8
    breaks = ((dates[1:] - dates[:-1]) > 1).nonzero()[0]
    return int(breaks[-1]) + 1 if len(breaks) else 0


def repair(frame, recent):
    """Join overlapping price series only when the price bases agree."""
    if recent is None or last(recent) < last(frame):
        return frame
    if frame is None:
        return recent
    common = frame.index.intersection(recent.index)[-5:]
    if len(common) == 0 or ((frame.loc[common, "Close"] / recent.loc[common, "Close"] - 1).abs() > .001).any():
        return recent if last(recent) > last(frame) else frame
    joined = pd.concat([frame, recent]).sort_index(kind="stable")
    return joined[~joined.index.duplicated(keep="last")]


def daily_quotes(tickers, region):
    """One batch. The newest candle may still be trading."""
    fields = ("time", "open", "high", "low", "close", "volume")
    columns = [field + suffix for suffix in ("", "[1]", "[2]") for field in fields]
    res = requests.post(f"https://scanner.tradingview.com/{region}/scan",
                        headers={"User-Agent": "Mozilla/5.0"}, timeout=15,
                        json={"symbols": {"tickers": list(tickers)}, "columns": columns})
    res.raise_for_status()
    return res.json().get("data") or []


def valid_bar(bar, session, index=False):
    if not isinstance(bar, list) or len(bar) != 6:
        return False
    day, op, high, low, close, volume = bar
    try:
        when = date.fromisoformat(day)
    except (TypeError, ValueError):
        return False
    numbers = (op, high, low, close) if index and volume is None else (op, high, low, close, volume)
    return (when.weekday() < 5 and when.isoformat() == day <= session
            and all(type(x) in (float, int) and math.isfinite(x) for x in numbers)
            and (volume is None or volume >= 0) and 0 < low <= min(op, close) <= max(op, close) <= high)


def us_close(frame, symbol, meta, now):
    """Use only the same Yahoo response's dated regular quote for a missing final close."""
    if (frame.empty or not pd.isna(frame["Close"].iloc[-1]) or meta.get("symbol") != symbol
            or meta.get("exchangeTimezoneName") != "America/New_York"
            or meta.get("instrumentType") not in ("EQUITY", "ETF", "INDEX")):
        return frame
    stamp = meta.get("regularMarketTime")
    zone = ZoneInfo("America/New_York")
    try:
        if type(stamp) in (int, float):
            stamp = datetime.fromtimestamp(stamp, zone)
        if not isinstance(stamp, datetime) or not stamp.tzinfo or stamp > now:
            return frame
        stamp = stamp.astimezone(zone)
        day = frame.index[-1].date()
        if stamp.date() != day or stamp.hour < 16 or day > closed_day(now, "us"):
            return frame
        bar = frame.iloc[-1]
        close = meta.get("regularMarketPrice")
        values = [day.isoformat(), float(bar.Open), float(bar.High), float(bar.Low), close, float(bar.Volume)]
        if not valid_bar(values, closed_day(now, "us").isoformat()) or values[-1] <= 0:
            return frame
    except (ValueError, TypeError, OverflowError, OSError):
        return frame
    frame = frame.copy()
    frame.loc[frame.index[-1], "Close"] = close
    return frame


def supplement_us(frames, session, ysym, old, result):
    """Fill a missing last US candle only with a complete bar and overlapping prior close."""
    keys = {exchange + ":" + sym: key for sym, key in ysym.items()
            if frames[key] is not None and last(frames[key]) < session
            for exchange in ("NYSE", "NASDAQ", "AMEX", "CBOE")}
    if not keys or len(keys) > 200:
        return
    try:
        quotes = daily_quotes(keys, "america")
    except (requests.RequestException, ValueError, AttributeError) as exc:
        print(f"::warning::US price fallback unavailable ({type(exc).__name__})")
        return
    zone = ZoneInfo("America/New_York")
    for row in quotes:
        if not isinstance(row, dict) or not isinstance(row.get("s"), str) or row["s"] not in keys:
            continue
        key = keys[row["s"]]
        frame, values = frames[key], row.get("d")
        if not isinstance(values, list) or last(frame) >= session:
            continue
        for pos in (0, 6):
            if len(values) < pos + 12:
                break
            try:
                day = datetime.fromtimestamp(values[pos], zone).date().isoformat()
                overlap = datetime.fromtimestamp(values[pos+6], zone).date().isoformat()
            except (TypeError, ValueError, OverflowError, OSError):
                continue
            bar = [day, *values[pos+1:pos+6]]
            prior = old.get(key, {})
            previous_close = values[pos+10]
            if (day != session or overlap != last(frame) or not valid_bar(bar, session) or bar[-1] <= 0
                    or type(previous_close) not in (float, int)
                    or not math.isclose(previous_close, frame.Close.iloc[-1], abs_tol=.0005)
                    or (prior.get("date") == session and prior.get("c") is not None
                        and not math.isclose(prior["c"], bar[4], abs_tol=.0005))):
                continue
            extra = pd.DataFrame([bar[1:]], columns=["Open", "High", "Low", "Close", "Volume"],
                                 index=[pd.Timestamp(day)])
            frames[key] = pd.concat([frame, extra])
            result.setdefault("fallbackBars", {})[key] = [bar]
            break


def supplement_thai(frames, session, previous, result, starts=None, trading_days=None):
    """Retain dated SET observations when Yahoo returns a rolling spot only."""
    starts = starts or {}
    saved = previous.get("fallbackBars", {})
    tracked = {"^SET.BK", *starts}
    tickers, bars = {}, {}
    for key, frame in frames.items():
        if not key.endswith(".BK"):
            continue
        if (last(frame) < session or (key in tracked and len(frame) < 215)
                or segment_start(frame.tail(262))):
            tickers["SET:" + key[:-3].lstrip("^")] = key
        bars[key] = {bar[0]: bar for bar in saved.get(key, [])
                     if valid_bar(bar, session, index=key == "^SET.BK")
                     and bar[0] >= starts.get(key, "")}
    try:
        quotes = daily_quotes(tickers, "thailand") if tickers else []
    except (requests.RequestException, ValueError, AttributeError) as exc:
        print(f"::warning::Thai price fallback unavailable ({type(exc).__name__})")
        quotes = []
    conflicts = set()
    for row in quotes:
        if not isinstance(row, dict) or not isinstance(row.get("s"), str) or row["s"] not in tickers:
            continue
        key = tickers[row["s"]]
        values = row.get("d")
        if not isinstance(values, list):
            continue
        for i in range(0, min(len(values), 18), 6):
            try:
                day = datetime.fromtimestamp(values[i], ZoneInfo("Asia/Bangkok")).date().isoformat()
            except (TypeError, ValueError, OverflowError, OSError):
                continue
            bar = [day, *values[i+1:i+6]]
            if not valid_bar(bar, session, index=key == "^SET.BK") or day < starts.get(key, ""):
                continue
            if key in tracked and day in bars[key] and not math.isclose(
                    bars[key][day][4], bar[4], rel_tol=0, abs_tol=.0005):
                conflicts.add(key)
                continue
            if key == "^SET.BK" and day == session:
                result["spot"] = dict(sym=key, date=day, c=bar[4], source="TradingView")
            bars[key].setdefault(day, bar)
    cache = {}
    for key, by_date in bars.items():
        frame = frames[key]
        if not by_date:
            continue
        if key in tracked:
            # A single Yahoo observation disappears from the next download.
            # Keep even overlapping TV bars, but never override Yahoo or join
            # histories across a disagreement, a missing session or a relisting.
            overlap = False
            if trading_days is not None:
                by_date = {day: bar for day, bar in by_date.items() if day in trading_days}
            if frame is not None:
                for day, bar in by_date.items():
                    stamp = pd.Timestamp(day)
                    if stamp not in frame.index:
                        continue
                    overlap = True
                    if not math.isclose(frame.at[stamp, "Close"], bar[4], rel_tol=0, abs_tol=.0005):
                        conflicts.add(key)
                        break
            if key in conflicts:
                print(f"::warning::{key} conflicting close, ignored TradingView supplement")
                if key == "^SET.BK":
                    result.pop("spot", None)
                # Do not publish or carry a disputed series into a future run.
                continue
            if not by_date:
                continue
            cache[key] = [by_date[d] for d in sorted(by_date)[-520:]]
            if frame is not None and not overlap:
                # Without a matching anchor a complete current TV series may
                # stand alone, but it must not be spliced onto a Yahoo series.
                if session not in by_date:
                    continue
                frame = None
        supplement = [bar for day, bar in sorted(by_date.items())
                      if frame is None or pd.Timestamp(day) not in frame.index][-520:]
        if not supplement:
            continue
        if key not in tracked:
            cache[key] = supplement
        if supplement[-1][0] != session and last(frame) != session:
            continue
        extra = pd.DataFrame(supplement, columns=["Date", "Open", "High", "Low", "Close", "Volume"])
        extra.index = pd.to_datetime(extra.pop("Date"))
        if key == "^SET.BK":
            extra["Volume"] = extra["Volume"].astype(float)
        combined = extra if frame is None else pd.concat([frame, extra]).sort_index()
        if key in tracked and trading_days is not None:
            absent = trading_days.difference(combined.index.strftime("%Y-%m-%d"))
            if absent:
                combined = combined.loc[combined.index > pd.Timestamp(max(absent))]
        combined.attrs["thai_fallback_close"] = supplement[-1][0] == session
        frames[key] = combined
    if cache:
        result["fallbackBars"] = cache


def checked_prices(market, now, names, ysym, indices, previous, download, history_starts=None, supplement=None):
    limit = closed_day(now, market)
    primary = [ysym[n] for n in names]
    starts = {ysym[n]: day for n, day in (history_starts or {}).items() if n in ysym}
    old = {ysym.get(r["sym"], r["sym"]): r
           for field in ("rows", "drRows", "ndxRows", "indices") for r in previous.get(field, [])}
    keys = list(dict.fromkeys(indices + list(ysym.values()) + (["USDTHB=X"] if market == "us" else [])))
    raw = download(keys, "10y")
    frames = {s: clean(raw.get(s), limit) for s in keys}
    counts = Counter(last(frames[k]) for k in primary if frames[k] is not None)
    if not counts or max(counts.values()) <= len(names) / 2:
        raise ValueError("No majority price session; keeping previous market files")
    session = counts.most_common(1)[0][0]
    prior = Counter(r["date"] for r in previous.get("rows", []) if not r.get("stale") and r.get("date"))
    previous_session = previous.get("sessionDate") or (prior.most_common(1)[0][0] if prior else "")
    if session < previous_session and previous_session == limit.isoformat():
        raise OlderSession(f"Received {session}, already have {previous_session}")
    if session < previous_session or (limit - pd.Timestamp(session).date()).days > 7:
        raise ValueError(f"Outdated market session {session}; keeping previous market files")

    def needs_retry(key, frame):
        row = old.get(key, {})
        return (last(frame) != session or segment_start(frame.tail(262))
                or (key in indices and len(frame) < 215)
                or (row.get("pY") is not None and len(frame) <= 252))

    # Retry missing long histories as a batch. Bound the separate shorter requests
    # even when the vendor drops a whole chunk. Indices have priority.
    missing = [k for k in keys if frames[k] is None]
    if missing:
        for key, frame in download(missing, "10y").items():
            frames[key] = clean(frame, limit)
    retries = 0
    good = {}
    for key, frame in frames.items():
        if needs_retry(key, frame) and retries < 8:
            retries += 1
            recent = clean(download([key], "2y").get(key), limit)
            frames[key] = repair(frame, recent)
    if market == "th" and supplement is not None:
        # Infer actual SET sessions from the same primary-stock majority as
        # the batch date. Do not fill holidays with proxy or repeated closes.
        history = Counter(day for k in primary if frames[k] is not None
                          for day in frames[k].tail(520).index)
        trading_days = {day.date().isoformat() for day, n in history.items()
                        if n > len(primary) / 2 and day.date().isoformat() <= session}
        supplement_thai(frames, session, previous, supplement, starts, trading_days)
    if market == "us" and supplement is not None:
        supplement_us(frames, session, ysym, old, supplement)
    for key, frame in frames.items():
        if last(frame) == session and session >= old.get(key, {}).get("date", ""):
            # Keep the latest real quote but do not bridge a suspension or vendor gap.
            if key in starts:
                frame = frame.loc[starts[key]:]
                if frame.empty:
                    continue
            start = segment_start(frame)
            good[key] = frame.iloc[start:] if start else frame
    count = sum(k in good for k in primary)
    if market == "us" and session == previous_session == limit.isoformat():
        required = set(ysym.values()) | set(indices) | {"USDTHB=X"}
        if not required.issubset(good):
            raise OlderSession(f"Incomplete repeat of {session}")
    if count < len(names) * .8:
        raise ValueError(f"Only {count}/{len(names)} current quotes for {session}; keeping previous files")
    return good, session
