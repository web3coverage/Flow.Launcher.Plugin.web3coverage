"""web3coverage crypto for Flow Launcher.

JSON-RPC plugin that needs only the Python standard library.
Flow Launcher runs: python main.py '{"method": "query", "parameters": ["btc"]}'
"""

import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

ENDPOINT = "https://web3coverage.com/mcp"
USER_AGENT = "web3coverage-flowlauncher/1.0"
ICON = "images\\icon.png" if os.name == "nt" else "images/icon.png"
CACHE_FILE = os.path.join(tempfile.gettempdir(), "web3coverage-flowlauncher-cache.json")
CACHE_SECONDS = 120
SITE = "https://web3coverage.com/en/"


def _load_cache():
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_cache(cache):
    now = time.time()
    cache = {k: v for k, v in cache.items() if now - v.get("at", 0) < CACHE_SECONDS}
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    except OSError:
        pass


def call_tool(name, arguments):
    """Call one MCP tool and return result.structuredContent, cached for 2 minutes on disk."""
    key = name + json.dumps(arguments, sort_keys=True)
    cache = _load_cache()
    hit = cache.get(key)
    if hit and time.time() - hit.get("at", 0) < CACHE_SECONDS:
        return hit["data"]
    body = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    ).encode("utf-8")
    req = urllib.request.Request(
        ENDPOINT,
        data=body,
        method="POST",
        headers={
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
            "user-agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        text = resp.read().decode("utf-8").strip()
    if not text.startswith("{"):
        text = next((l[5:] for l in text.splitlines() if l.startswith("data:")), "{}")
    payload = json.loads(text)
    data = (payload.get("result") or {}).get("structuredContent")
    if payload.get("error") or data is None:
        raise RuntimeError((payload.get("error") or {}).get("message", "No data"))
    cache[key] = {"at": time.time(), "data": data}
    _save_cache(cache)
    return data


def tag(url, campaign):
    """Set utm_source to this plugin on links to the site."""
    try:
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        query.update({"utm_source": "flowlauncher", "utm_medium": "addon", "utm_campaign": campaign})
        return urllib.parse.urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query), parts.fragment)
        )
    except ValueError:
        return url


def usd(n):
    if n is None:
        return ""
    if n >= 1e12:
        return "${:.2f}T".format(n / 1e12)
    if n >= 1e9:
        return "${:.2f}B".format(n / 1e9)
    if n >= 1e6:
        return "${:.2f}M".format(n / 1e6)
    if n >= 1:
        return "${:,.2f}".format(n)
    return "${:.4g}".format(n)


def pct(n):
    if n is None:
        return ""
    return "{}{:.2f}%".format("+" if n > 0 else "", n)


def item(title, subtitle, url=None, score=0):
    result = {"Title": title, "SubTitle": subtitle, "IcoPath": ICON, "Score": score}
    if url:
        result["JsonRPCAction"] = {"method": "open_url", "parameters": [url], "dontHideAfterAction": False}
    return result


def coin_item(c, score=0):
    return item(
        "{}  {}  {}".format(c["symbol"], usd(c.get("price_usd")), pct(c.get("change_24h_pct"))),
        "{}. Market cap {}. Enter opens the chart.".format(c.get("name", ""), usd(c.get("market_cap_usd"))),
        tag(c.get("url") or SITE + "charts", "prices"),
        score,
    )


def news_results(lang="en"):
    data = call_tool("get_crypto_news", {"limit": 20, "lang": lang})
    out = []
    for i, n in enumerate(data.get("items", [])):
        when = (n.get("published_utc") or "")[:16].replace("T", " ")
        out.append(item(n["headline"], "{}, {} UTC. Enter opens the summary.".format(n.get("outlet", ""), when),
                        tag(n["summary_url"], "news"), 100 - i))
    return out


def price_results(term):
    sym = term.strip().lstrip("$").upper()
    top = call_tool("get_crypto_prices", {"limit": 100}).get("coins", [])
    exact = [c for c in top if c["symbol"].upper() == sym]
    starts = [c for c in top if c["symbol"].upper().startswith(sym) and c not in exact]
    by_name = [c for c in top if sym.lower() in c.get("name", "").lower() and c not in exact and c not in starts]
    found = exact + starts + by_name
    if not exact and sym.isalnum() and 2 <= len(sym) <= 15:
        extra = call_tool("get_crypto_prices", {"symbols": [sym]}).get("coins", [])
        found = extra + found
    if not found:
        return [item("No coin found for {}".format(sym), "Try a ticker such as BTC, ETH or SOL.")]
    return [coin_item(c, 100 - i) for i, c in enumerate(found[:10])]


def query(term):
    term = (term or "").strip()
    try:
        if not term:
            top = call_tool("get_crypto_prices", {"limit": 10}).get("coins", [])
            return [item("crypto news", "Type news for the latest headlines.", None, 200)] + [
                coin_item(c, 100 - i) for i, c in enumerate(top)
            ]
        low = term.lower()
        if low in ("news", "news en"):
            return news_results("en")
        if low == "news ru":
            return news_results("ru")
        return price_results(term)
    except urllib.error.HTTPError as err:
        msg = "Too many requests, try again in a few minutes." if err.code == 429 else "HTTP {}.".format(err.code)
        return [item("web3coverage is unavailable", msg)]
    except Exception as err:  # noqa: BLE001  network errors must not crash the launcher
        return [item("web3coverage is unavailable", str(err))]


def open_url(url):
    if url.startswith("https://web3coverage.com/"):
        webbrowser.open(url)


def main():
    request = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {"method": "query", "parameters": [""]}
    method = request.get("method")
    params = request.get("parameters") or []
    if method == "query":
        print(json.dumps({"result": query(params[0] if params else "")}))
    elif method == "open_url" and params:
        open_url(params[0])


if __name__ == "__main__":
    main()
