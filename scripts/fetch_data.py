#!/usr/bin/env python3
"""Fetch IPO, market and news data into data/*.json.

Runs on a schedule in GitHub Actions (see .github/workflows/update-data.yml).
Doing the fetching server-side avoids the browser CORS problem: the web page
only ever reads JSON files from its own site.

Standard library only, so the workflow needs no pip install.
"""
import datetime as dt
import email.utils
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
CONFIG = os.path.join(ROOT, "scripts", "config.json")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def now_iso():
    return dt.datetime.now(IST).isoformat(timespec="seconds")


def log(*a):
    print(*a, file=sys.stderr)


# ---------------------------------------------------------------- IPOs ----

def investorgain_url(today=None):
    d = today or dt.datetime.now(IST)
    fy_start = d.year if d.month >= 4 else d.year - 1
    fy = f"{fy_start}-{(fy_start + 1) % 100:02d}"
    return ("https://webnodejs.investorgain.com/cloud/v2/report/data-read/331/1/"
            f"{d.month}/{d.year}/{fy}/0/all?search=&v={int(time.time())}")


def fetch_ipos():
    """Raw InvestorGain rows for this month and last month, merged.

    Last month's report is included so IPOs that listed in the past 30 days
    (and the GMP shown for them) are available. The page does the parsing.
    """
    today = dt.datetime.now(IST)
    last_month = (today.replace(day=1) - dt.timedelta(days=1))
    rows, seen, errors = [], set(), []
    for i, d in enumerate((today, last_month)):
        try:
            raw = json.loads(http_get(investorgain_url(d)))
        except Exception as e:  # noqa: BLE001
            if i == 0:
                raise
            errors.append(f"previous month: {e}")
            continue
        for r in raw.get("reportTableData") or []:
            key = r.get("~id") or r.get("~ipo_name") or r.get("Name")
            if key in seen:
                continue
            seen.add(key)
            rows.append(r)
    if not rows:
        raise RuntimeError("InvestorGain returned no rows")
    return {"source": "investorgain.com", "updated": now_iso(), "rows": rows, "errors": errors}


# -------------------------------------------------------------- Market ----

def yahoo_chart(symbol, rng="1mo", interval="1d"):
    sym = urllib.parse.quote(symbol)
    last_err = None
    for host in ("query1", "query2"):
        url = (f"https://{host}.finance.yahoo.com/v8/finance/chart/{sym}"
               f"?range={rng}&interval={interval}")
        try:
            data = json.loads(http_get(url))
            res = (data.get("chart") or {}).get("result") or []
            if res:
                return res[0]
            last_err = RuntimeError(f"no result for {symbol}")
        except Exception as e:  # noqa: BLE001 - try the other host
            last_err = e
    raise last_err


def summarize_chart(res):
    """Price, day change and a short closing-price history from a chart result."""
    meta = res.get("meta") or {}
    ts = res.get("timestamp") or []
    quote = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    closes = quote.get("close") or []
    points = [(t, c) for t, c in zip(ts, closes) if c is not None]
    if len(points) < 2:
        raise RuntimeError("not enough price history")
    price = meta.get("regularMarketPrice") or points[-1][1]
    prev = points[-2][1]
    # If the last daily bar is from an earlier day than the live price, the
    # last bar itself is the previous close.
    live_t = meta.get("regularMarketTime")
    if live_t and dt.datetime.fromtimestamp(live_t, IST).date() > \
            dt.datetime.fromtimestamp(points[-1][0], IST).date():
        prev = points[-1][1]
    change = price - prev
    hi52, lo52 = meta.get("fiftyTwoWeekHigh"), meta.get("fiftyTwoWeekLow")
    return {
        "price": round(price, 2),
        "prevClose": round(prev, 2),
        "change": round(change, 2),
        "changePct": round(change / prev * 100, 2) if prev else None,
        "high52": hi52, "low52": lo52,
        "asOf": dt.datetime.fromtimestamp(live_t or points[-1][0], IST)
                  .isoformat(timespec="minutes"),
        "history": [round(c, 2) for _, c in points[-22:]],
    }


def fetch_market(cfg):
    indices, stocks, errors = [], [], []
    for item in cfg["indices"]:
        try:
            s = summarize_chart(yahoo_chart(item["symbol"]))
            indices.append({**item, **s})
        except Exception as e:  # noqa: BLE001
            errors.append(f"{item['symbol']}: {e}")
        time.sleep(0.3)
    for item in cfg["stocks"]:
        try:
            s = summarize_chart(yahoo_chart(item["symbol"], rng="1mo"))
            s.pop("history", None)
            stocks.append({**item, **s})
        except Exception as e:  # noqa: BLE001
            errors.append(f"{item['symbol']}: {e}")
        time.sleep(0.3)
    if not indices and not stocks:
        raise RuntimeError("no market data: " + "; ".join(errors[:3]))

    movers = [s for s in stocks if s.get("changePct") is not None]
    movers.sort(key=lambda s: s["changePct"], reverse=True)
    big = cfg.get("bigMovePct", 3)
    alerts = []
    for s in stocks:
        pct = s.get("changePct")
        if pct is not None and abs(pct) >= big:
            alerts.append({"symbol": s["symbol"], "name": s["name"], "type": "big_move",
                           "text": f"{'up' if pct > 0 else 'down'} {abs(pct):.1f}% today"})
        if s.get("high52") and s["price"] >= 0.98 * s["high52"]:
            alerts.append({"symbol": s["symbol"], "name": s["name"], "type": "near_high",
                           "text": "near its 52-week high"})
        if s.get("low52") and s["price"] <= 1.02 * s["low52"]:
            alerts.append({"symbol": s["symbol"], "name": s["name"], "type": "near_low",
                           "text": "near its 52-week low"})
    advancers = sum(1 for s in movers if s["changePct"] > 0)
    decliners = sum(1 for s in movers if s["changePct"] < 0)
    return {
        "source": "Yahoo Finance",
        "updated": now_iso(),
        "indices": indices,
        "gainers": movers[:5],
        "losers": list(reversed(movers[-5:])) if len(movers) >= 5 else [],
        "breadth": {"advancers": advancers, "decliners": decliners,
                    "unchanged": len(movers) - advancers - decliners},
        "alerts": alerts,
        "stocks": stocks,
        "errors": errors,
    }


# ---------------------------------------------------------------- News ----

TAG_RE = re.compile(r"<[^>]+>")


def clean(text):
    return re.sub(r"\s+", " ", TAG_RE.sub("", text or "")).strip()


def parse_date(text):
    if not text:
        return None
    try:
        d = email.utils.parsedate_to_datetime(text)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(IST).isoformat(timespec="minutes")
    except (TypeError, ValueError):
        return None


def parse_rss(xml_bytes, source):
    root = ET.fromstring(xml_bytes)
    items = []
    for it in root.iter("item"):
        title = clean(it.findtext("title"))
        link = (it.findtext("link") or "").strip()
        if not title or not link.startswith("http"):
            continue
        src = it.find("source")  # Google News puts the publisher here
        items.append({
            "title": title,
            "link": link,
            "source": clean(src.text) if src is not None and src.text else source,
            "published": parse_date(it.findtext("pubDate")),
        })
    return items


def tag_stocks(title, stocks):
    t = title.lower()
    hits = []
    for s in stocks:
        for kw in s.get("keywords", [s["name"]]):
            if re.search(r"\b" + re.escape(kw.lower()) + r"\b", t):
                hits.append(s["symbol"])
                break
    return hits


def fetch_news(cfg):
    items, errors, seen = [], [], set()
    for feed in cfg["newsFeeds"]:
        try:
            for it in parse_rss(http_get(feed["url"]), feed["name"]):
                key = re.sub(r"\W+", "", it["title"].lower())[:80]
                if key in seen:
                    continue
                seen.add(key)
                it["category"] = feed.get("category", "market")
                it["stocks"] = tag_stocks(it["title"], cfg["stocks"])
                items.append(it)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{feed['name']}: {e}")
    if not items:
        raise RuntimeError("no news: " + "; ".join(errors[:3]))
    items.sort(key=lambda x: x["published"] or "", reverse=True)
    return {"updated": now_iso(), "items": items[:150], "errors": errors}


# ---------------------------------------------------------------- main ----

def write(name, payload):
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    log(f"wrote {path}")


def main():
    with open(CONFIG, encoding="utf-8") as f:
        cfg = json.load(f)
    ok = 0
    for name, fn in (("ipos.json", fetch_ipos),
                     ("market.json", lambda: fetch_market(cfg)),
                     ("news.json", lambda: fetch_news(cfg))):
        try:
            write(name, fn())
            ok += 1
        except Exception as e:  # noqa: BLE001 - keep the last good file
            log(f"FAILED {name}: {e}")
    # Fail the run only if every source failed, so one flaky site
    # doesn't stop the others from updating.
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
