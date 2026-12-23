"""Shared Nasdaq-100 membership, without network or data-provider dependencies."""
from datetime import date
import json
from pathlib import Path
import re


CATALOG = Path(__file__).resolve().parents[1] / "config/nasdaq100.json"
SOURCE = "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies"
SECTORS = {"Information Technology", "Communication Services", "Materials", "Energy",
           "Industrials", "Consumer Discretionary", "Consumer Staples", "Health Care",
           "Financials", "Real Estate", "Utilities"}


def validate(catalog):
    if catalog["source"] != SOURCE:
        raise ValueError("Unexpected Nasdaq-100 source")
    if date.fromisoformat(catalog["effectiveDate"]) > date.fromisoformat(catalog["asOf"]):
        raise ValueError("Nasdaq-100 changes are not effective yet")
    stocks = catalog["stocks"]
    if not 100 <= len(stocks) <= 105 or len(stocks) != catalog["securityCount"]:
        raise ValueError("Incomplete Nasdaq-100 security list")
    for symbol, fields in stocks.items():
        if not re.fullmatch(r"[A-Z][A-Z0-9]{0,5}(?:\.[A-Z])?", symbol):
            raise ValueError("Invalid Nasdaq-100 symbol")
        if fields["sector"] not in SECTORS:
            raise ValueError("Unknown Nasdaq-100 sector")
        for key in ("name", "industry"):
            value = fields[key]
            if not isinstance(value, str) or not 1 <= len(value.strip()) <= 180 or not value.isprintable():
                raise ValueError("Invalid Nasdaq-100 company or industry")
    return catalog


def load_catalog(path=None):
    return validate(json.loads(Path(path or CATALOG).read_text(encoding="utf-8")))


def load_members(path=None):
    return load_catalog(path)["stocks"]


def additional_ndx_stocks(primary_symbols, dr_symbols, path=None):
    """Only extend the US price universe with previously untracked securities."""
    seen = {s.replace("-", ".") for group in (primary_symbols, dr_symbols) for s in group}
    return {s: item for s, item in load_members(path).items() if s not in seen}
