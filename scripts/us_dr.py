"""Load US-listed DR underlyings that are outside the primary scanner universe."""
import json
from pathlib import Path

CATALOG = Path(__file__).resolve().parent.parent / "config" / "us-dr.json"


def additional_dr_stocks(primary_symbols):
    primary = {symbol.replace("-", ".") for symbol in primary_symbols}
    stocks = json.loads(CATALOG.read_text(encoding="utf-8"))["stocks"]
    return {symbol: entry for symbol, entry in stocks.items() if symbol not in primary}
