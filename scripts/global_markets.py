"""Global overview. All dates are closed Friday buckets, prices in local units."""
import json
import math
from datetime import timedelta
from zoneinfo import ZoneInfo

# One primary per market. Regional and satellite indices are excluded from breadth.
INDICES = [
    ("USA", "สหรัฐฯ", "S&P 500", "^GSPC", "USD"),
    ("USA", "สหรัฐฯ", "Nasdaq 100", "^NDX", "USD"),
    ("USA", "สหรัฐฯ", "Russell 2000", "^RUT", "USD"),
    ("CHN", "จีน", "CSI 300", "000300.SS", "CNY"),
    ("CHN", "จีน", "Shanghai Composite", "000001.SS", "CNY"),
    ("HKG", "ฮ่องกง", "Hang Seng", "^HSI", "HKD"),
    ("HKG", "ฮ่องกง", "Hang Seng TECH", "HSTECH.HK", "HKD"),
    ("JPN", "ญี่ปุ่น", "Nikkei 225", "^N225", "JPY"),
    ("KOR", "เกาหลีใต้", "KOSPI", "^KS11", "KRW"),
    ("TWN", "ไต้หวัน", "TAIEX", "^TWII", "TWD"),
    ("IND", "อินเดีย", "Nifty 50", "^NSEI", "INR"),
    ("THA", "ไทย", "SET", "^SET.BK", "THB"),
    ("VNM", "เวียดนาม", "VN-Index", "^VNINDEX.VN", "VND"),
    ("SGP", "สิงคโปร์", "STI", "^STI", "SGD"),
    ("IDN", "อินโดนีเซีย", "JCI", "^JKSE", "IDR"),
    ("MYS", "มาเลเซีย", "KLCI", "^KLSE", "MYR"),
    ("EUR", "ยุโรป", "STOXX Europe 600", "^STOXX", "EUR"),
    ("DEU", "เยอรมนี", "DAX", "^GDAXI", "EUR"),
    ("GBR", "อังกฤษ", "FTSE 100", "^FTSE", "GBP"),
    ("FRA", "ฝรั่งเศส", "CAC 40", "^FCHI", "EUR"),
    ("AUS", "ออสเตรเลีย", "ASX 200", "^AXJO", "AUD"),
    ("CAN", "แคนาดา", "TSX Composite", "^GSPTSE", "CAD"),
    ("BRA", "บราซิล", "Bovespa", "^BVSP", "BRL"),
    ("MEX", "เม็กซิโก", "IPC", "^MXX", "MXN"),
    ("ZAF", "แอฟริกาใต้", "FTSE/JSE All Share", "^J203.JO", "ZAR"),
]
BENCHMARKS = ["ACWI", "SPY", "QQQ"]


# Yahoo symbol, trading currency and exposure. Country funds can follow a different basket.
ETF_BACKUPS = {
    "^GSPC": ("SPY", "USD", "S&P 500"),
    "^NDX": ("QQQ", "USD", "Nasdaq 100"),
    "^RUT": ("IWM", "USD", "Russell 2000"),
    "000300.SS": ("3188.HK", "HKD", "CSI 300"),
    "000001.SS": ("510210.SS", "CNY", "Shanghai Composite"),
    "^HSI": ("2800.HK", "HKD", "Hang Seng"),
    "HSTECH.HK": ("3067.HK", "HKD", "Hang Seng TECH"),
    "^N225": ("1321.T", "JPY", "Nikkei 225"),
    "^KS11": ("EWY", "USD", "หุ้นเกาหลีใต้"),
    "^TWII": ("EWT", "USD", "หุ้นไต้หวัน"),
    "^NSEI": ("NIFTYBEES.NS", "INR", "Nifty 50"),
    "^SET.BK": ("TDEX.BK", "THB", "SET50"),
    "^VNINDEX.VN": ("VNM", "USD", "MarketVector Vietnam Local"),
    "^STI": ("ES3.SI", "SGD", "STI"),
    "^JKSE": ("EIDO", "USD", "หุ้นอินโดนีเซีย"),
    "^KLSE": ("EWM", "USD", "หุ้นมาเลเซีย"),
    "^STOXX": ("EXSA.DE", "EUR", "STOXX Europe 600"),
    "^GDAXI": ("EXS1.DE", "EUR", "DAX"),
    "^FTSE": ("ISF.L", "GBp", "FTSE 100"),
    "^FCHI": ("CAC.PA", "EUR", "CAC 40"),
    "^AXJO": ("STW.AX", "AUD", "ASX 200"),
    "^GSPTSE": ("XIC.TO", "CAD", "S&P/TSX Capped Composite"),
    "^BVSP": ("BOVA11.SA", "BRL", "Ibovespa"),
    "^MXX": ("EWW", "USD", "หุ้นเม็กซิโก"),
    "^J203.JO": ("EZA", "USD", "หุ้นแอฟริกาใต้"),
}


def closed_friday(now):
    local = now.astimezone(ZoneInfo("America/New_York"))
    friday = local.date() - timedelta(days=(local.weekday() - 4) % 7)
    if local.weekday() == 4 and local.hour < 17:
        friday -= timedelta(days=7)
    return friday


def weekly(frame, cutoff):
    bars = {}
    if frame is None:
        return bars
    for row in frame.sort_index().itertuples():
        day = row.Index.date()
        friday = day + timedelta(days=4 - day.weekday())
        price = float(row.Close)
        if day.weekday() > 4 or friday > cutoff or not math.isfinite(price) or price <= 0:
            continue
        high = row.High if math.isfinite(row.High) else price
        low = row.Low if math.isfinite(row.Low) else price
        volume = row.Volume if math.isfinite(row.Volume) else 0
        bar = bars.setdefault(friday, [price, price, price, 0])
        bar[:] = [price, max(bar[1], high, price), min(bar[2], low, price), bar[3] + volume]
    return bars


def ema(values, n):
    value = values[0]
    for price in values[1:]:
        value += 2 / (n + 1) * (price - value)
    return round(value, 4) if len(values) >= n else None


def year_close(frame, year):
    if frame is None:
        return None
    for row in frame.sort_index(ascending=False).itertuples():
        if row.Index.year == year and row.Index.month == 12 and math.isfinite(row.Close) and row.Close > 0:
            return float(row.Close)
    return None


def sufficient(bars, cutoff):
    # 52 weeks for Mansfield plus 4 for momentum and 11 for the longest trail.
    if cutoff not in bars or len(bars) < 67:
        return False
    for offset in range(67):
        day = cutoff - timedelta(weeks=offset)
        if day not in bars and day - timedelta(weeks=1) not in bars:
            return False
    return True


def build_global(frames, cutoff, orbit):
    result = {"week": cutoff.isoformat(), "indices": [], "fx": {}, "benchmarks": {}, "yearFx": {"USD": 1}}
    seen = {"EUR"}
    for code, country, name, symbol, currency in INDICES:
        item = dict(code=code, country=country, name=name, symbol=symbol, currency=currency,
                    primary=code not in seen, history=[])
        seen.add(code)
        result["indices"].append(item)
        frame = frames.get(symbol)
        bars = weekly(frame, cutoff)
        if not sufficient(bars, cutoff):
            ticker, quote, exposure = ETF_BACKUPS[symbol]
            fund = frames.get(ticker)
            if quote == "GBp" and fund is not None:
                fund = fund.copy()
                for field in ("High", "Low", "Close"):
                    fund[field] = fund[field] / 100
                quote = "GBP"
            alternative = weekly(fund, cutoff)
            if sufficient(alternative, cutoff):
                frame, bars = fund, alternative
                item.update(etf=ticker, exposure=exposure, localCurrency=currency, currency=quote)
        if not bars:
            continue
        item["yearClose"] = year_close(frame, cutoff.year - 1)
        dates = list(bars)
        closes, highs, lows, volumes = map(list, zip(*bars.values()))
        stages = orbit(dates, closes, highs, lows, volumes, cutoff, history=104)
        by_date = {entry["week"]: entry for entry in stages}
        for day, price, high in zip(dates, closes, highs):
            stage = by_date.get(day.isoformat(), {})
            item["history"].append([day.isoformat(), round(price, 6), stage.get("stage"), round(high, 6)])
        item["orbit"] = stages[-1] if stages else None
        daily = [float(row.Close) for row in frame.sort_index().itertuples()
                 if row.Index.date() <= cutoff and math.isfinite(row.Close) and row.Close > 0]
        item["ema"] = {str(n): ema(daily, n) for n in (10, 20, 50, 100, 200)}
    for group, pairs in [("benchmarks", [(b, b) for b in BENCHMARKS]),
                         ("fx", [(c, "USD" + c + "=X") for c in sorted({i[4] for i in INDICES} - {"USD"})])]:
        for key, symbol in pairs:
            if group == "fx":
                result["yearFx"][key] = year_close(frames.get(symbol), cutoff.year - 1)
            result[group][key] = {day.isoformat(): round(bar[0], 8)
                                  for day, bar in weekly(frames.get(symbol), cutoff).items()}
    return result


def refresh_global(root, now, download, orbit):
    cutoff = closed_friday(now)
    symbols = [item[3] for item in INDICES] + BENCHMARKS
    symbols += ["USD" + currency + "=X" for currency in sorted({item[4] for item in INDICES} - {"USD"})]
    frames = download(symbols)
    missing = [s for s in symbols if cutoff not in weekly(frames.get(s), cutoff)]
    if missing:
        frames.update(download(missing))
    needed = [ticker for symbol, (ticker, _, _) in ETF_BACKUPS.items()
              if not sufficient(weekly(frames.get(symbol), cutoff), cutoff) and ticker not in frames]
    if needed:
        frames.update(download(needed))
    data = build_global(frames, cutoff, orbit)
    path = root / "data/global.json"
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if old["week"] > data["week"]:
            return
        previous = {item["symbol"]: item for item in old["indices"]}
        for i, item in enumerate(data["indices"]):
            prior = previous.get(item["symbol"])
            if prior and prior["history"] and (not item["history"] or
                    item["history"][-1][0] < prior["history"][-1][0] or
                    (not item.get("orbit") and prior.get("orbit"))):
                data["indices"][i] = prior
        if old["week"][:4] == data["week"][:4]:
            for currency, rate in old.get("yearFx", {}).items():
                if not data["yearFx"].get(currency):
                    data["yearFx"][currency] = rate
        for group in ("fx", "benchmarks"):
            for key, series in data[group].items():
                data[group][key] = dict(sorted({**old[group].get(key, {}), **series}.items())[-170:])
    absent = [i["symbol"] for i in data["indices"] if not i["history"] or i["history"][-1][0] != data["week"]]
    print("ETF sources:", [(i["symbol"], i["etf"]) for i in data["indices"] if i.get("etf")])
    print("Global markets", data["week"], "unavailable:", absent)
    if len(absent) > len(INDICES) // 2:
        raise ValueError("Insufficient global index coverage")
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    temp.replace(path)
