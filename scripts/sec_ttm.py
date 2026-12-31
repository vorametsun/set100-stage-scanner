"""Derive trailing fiscal-year values from like-for-like EDGAR duration facts."""
from datetime import date, timedelta
import math
import re


def _one(values):
    by_value = {(v['start'], v['end'], v['val']): v for v in values}
    return next(iter(by_value.values())) if len(by_value) == 1 else None


def _days(fact):
    return (date.fromisoformat(fact["end"]) - date.fromisoformat(fact["start"])).days + 1


def _valid(v, asof):
    try:
        return (type(v.get("val")) in (int, float) and math.isfinite(v["val"])
                and re.fullmatch(r"(?:10-Q|10-K|20-F|40-F)(?:/A)?", v["form"])
                and re.fullmatch(r"\d{10}-\d{2}-\d{6}", v["accn"])
                and all(date.fromisoformat(v[k]).isoformat() == v[k] for k in ("start", "end", "filed"))
                and v["end"] <= v["filed"] <= asof and 75 <= _days(v) <= 380)
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def _trail(filing, series):
    """No old guidance, mismatched periods, mixed currencies or double-counted YTD."""
    e = filing["end"]
    acc = filing["accn"]
    current = [v for v in series if v["accn"] == acc and v["filed"] == filing["filed"]
               and v["form"] == filing["form"]
               and (not filing.get("fiscalPeriod") or v.get("fp") in (None, filing["fiscalPeriod"]))
               and (not filing.get("fiscalYear") or v.get("fy") in (None, filing["fiscalYear"]))]
    if filing["form"].split("/")[0] in {"10-K", "20-F", "40-F"}:
        fy = _one(v for v in current if v["end"] == e and v["start"] == filing["start"]
                  and 357 <= _days(v) <= 374)
        if fy:
            return "fiscal_year", fy["start"], [(1, fy)]
        return None
    span = {"Q1": (76, 105), "Q2": (166, 200), "Q3": (256, 290)}.get(filing.get("fiscalPeriod"))
    if span:
        ytd = _one(v for v in current if v["end"] == e and span[0] <= _days(v) <= span[1]
                   and v["start"] <= filing["start"]
                   and (filing["fiscalPeriod"] != "Q1" or v["start"] == filing["start"]))
        if ytd:
            # FY must end precisely before the current fiscal YTD begins.
            annual_end = (date.fromisoformat(ytd['start'])-timedelta(days=1)).isoformat()
            annual = [v for v in series if v["form"].split("/")[0] == "10-K"
                      and v.get("fp") in (None, "FY")
                      and v["end"] == annual_end and 357 <= _days(v) <= 374]
            if annual:
                stamp = max(v["filed"] for v in annual)
                fy = _one(v for v in annual if v["filed"] == stamp)
                if fy:
                    prev = _one(v for v in current if v["start"] == fy["start"]
                                and abs(_days(v) - _days(ytd)) <= 8
                                and 357 <= (date.fromisoformat(e)-date.fromisoformat(v["end"])).days <= 374)
                    if prev:
                        start = (date.fromisoformat(prev["end"])+timedelta(days=1)).isoformat()
                        return "prior_fy_plus_ytd_minus_prior_ytd", start, [(1, fy), (1, ytd), (-1, prev)]
    # Accept four consecutive standalone quarters if all are separately tagged.
    parts = []
    day = e
    for i in range(4):
        values = [v for v in (current if i == 0 else series)
                  if v["end"] == day and 76 <= _days(v) <= 105
                  and (i or _days(filing) > 105 or v["start"] == filing["start"])]
        if not values:
            return None
        stamp = max(v["filed"] for v in values)
        quarter = _one(v for v in values if v["filed"] == stamp)
        if not quarter:
            return None
        parts.append((1, quarter))
        day = (date.fromisoformat(quarter["start"])-timedelta(days=1)).isoformat()
    if 357 <= (date.fromisoformat(e)-date.fromisoformat(day)).days <= 374:
        return "four_quarters", parts[-1][1]["start"], parts[::-1]
    return None


def attach_ttm(row, document):
    result = row["ttm"] = {}
    if row.get("stale") or not row.get("metrics") or not row.get("start"):
        return
    for key in ("netIncome", "operatingCashFlow", "revenue"):
        metric = row["metrics"].get(key) or row["metrics"].get(key+"Ytd")
        if not metric or not metric.get("concept"):
            continue
        tax, tag = metric["concept"].split(":", 1)
        data = document.get("facts", {}).get(tax, {}).get(tag, {}).get("units", {}).get(metric["currency"], [])
        selection = _trail(row, [x for x in data if _valid(x, row["filed"])])
        if selection:
            method, start, parts = selection
            result[key] = dict(value=sum(sign*v["val"] for sign, v in parts),
                               concept=metric["concept"],currency=metric["currency"],basis="ttm",
                               method=method,start=start,end=row["end"],
                               components=[dict(sign=sign,accession=v["accn"],filed=v["filed"],
                                                start=v["start"],end=v["end"],value=v["val"]) for sign,v in parts])
