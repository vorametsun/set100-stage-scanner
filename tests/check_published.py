"""Offline GitHub Pages publication checks. No network access required."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_published as pages


def check(market, attempts, responses):
    calls = Counter()

    def request(method, path, headers):
        assert method == "GET" and path.startswith(pages.PREFIX)
        assert not any("auth" in k.lower() for k in headers)
        name = path.split("?")[0][len(pages.PREFIX):]
        calls[name] += 1
        body = (pages.DATA / name).read_bytes()
        result = responses.get((name, calls[name]), 200)
        if result == "timeout":
            raise TimeoutError("private detail")
        if result == "stale":
            body = b"!" + body[1:]
            result = 200
        response.status = result
        response.read.side_effect = lambda n: body[:n]

    log = StringIO()
    with patch.object(pages, "HTTPSConnection") as connect, patch.object(pages.time, "sleep") as sleep, \
            redirect_stdout(log):
        client = connect.return_value
        client.request.side_effect = request
        response = client.getresponse.return_value
        ok = pages.verify(market, attempts, 10)
        assert all(c.args == ("vorametsun.github.io",) and 0 < c.kwargs["timeout"] <= 30
                   for c in connect.call_args_list)
        assert client.close.call_count == connect.call_count
        assert "private detail" not in log.getvalue()
        return ok, calls, [c.args[0] for c in sleep.call_args_list]


ok, calls, waits = check("us", 1, {})
assert ok and not waits and set(calls) == {"health.json", "us.json", "fund_us.json",
    "portfolio-us.json", "replay/us.json", "global.json", "fundamentals-us.json"}
ok, calls, waits = check("th", 4, {("health.json", 1): "stale", ("th.json", 1): "timeout",
                                     ("fund_th.json", 1): 404, ("th.json", 2): "stale"})
assert ok and waits == [10, 20, 30]
assert calls == {"health.json": 4, "th.json": 3, "fund_th.json": 2,
                 "portfolio-th.json": 1, "replay/th.json": 1}
ok, calls, waits = check("us", 2, {("health.json", 1): 302, ("health.json", 2): 500})
assert not ok and calls == {"health.json": 2} and waits == [10]
assert not check("th", 1, {("replay/th.json", 1): "stale"})[0]
print("Published snapshot checks passed")
