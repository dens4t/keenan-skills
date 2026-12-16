#!/usr/bin/env python3
"""pump.fun new-coin scanner: discovery + enrichment (DexScreener + RugCheck) + scoring.

Usage:
    python3 scan.py [--limit 50] [--min-mc 8000] [--max-mc 150000] [--hours 6] [--top 12]
                       [--sort created_timestamp|market_cap]

All APIs used are free and keyless. Forces IPv4 (some crypto APIs reject IPv6).
"""
import argparse
import json
import socket
import sys
import time
import urllib.request
from datetime import datetime, timezone

# --- force IPv4 (GMGN/RugCheck/DexScreener may reject IPv6 egress) ---
_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_first(*args, **kwargs):
    return sorted(_orig_getaddrinfo(*args, **kwargs),
                  key=lambda r: r[0] != socket.AF_INET)


socket.getaddrinfo = _ipv4_first

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}


def get(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def fetch_new_coins(limit=50, sort="created_timestamp", offset=0):
    url = (f"https://frontend-api-v3.pump.fun/coins?offset={offset}&limit={limit}"
           f"&sort={sort}&order=DESC&includeNsfw=false")
    return get(url)


def fetch_boosts(limit=15):
    d = get("https://api.dexscreener.com/token-boosts/top/v1")
    sol = [t for t in d if t.get("chainId") == "solana"]
    out = []
    for t in sol[:limit]:
        mint = t.get("tokenAddress")
        try:
            c = get(f"https://frontend-api-v3.pump.fun/coins/{mint}")
        except Exception:
            c = {}
        out.append({"mint": mint, "name": c.get("name"), "symbol": c.get("symbol"),
                    "usd_market_cap": c.get("usd_market_cap"),
                    "created_timestamp": c.get("created_timestamp"),
                    "complete": c.get("complete"),
                    "twitter": c.get("twitter"), "telegram": c.get("telegram"),
                    "website": c.get("website"),
                    "boost_desc": (t.get("description") or "")[:120]})
    return out


def fetch_dex(mint):
    try:
        d = get(f"https://api.dexscreener.com/latest/dex/tokens/{mint}")
        pairs = d.get("pairs") or []
        for p in pairs:  # prefer the pump.fun / raydium solana pair with most liquidity
            if p.get("chainId") == "solana":
                return p
        return pairs[0] if pairs else None
    except Exception:
        return None


def fetch_rug(mint):
    try:
        return get(f"https://api.rugcheck.xyz/v1/tokens/{mint}/report/summary")
    except Exception:
        return None


def score(coin, dex, rug):
    """Return (total 0-100, breakdown dict, red_flags list)."""
    b = {}
    mc = coin.get("usd_market_cap") or 0

    # --- momentum: volume/mc 24h (20) ---
    vol24 = (dex.get("volume", {}) or {}).get("h24", 0) if dex else 0
    ratio = (vol24 / mc) if mc else 0
    b["vol_mc"] = 20 if ratio >= 3 else 15 if ratio >= 1.5 else 10 if ratio >= 0.7 else 6 if ratio >= 0.3 else 2

    # --- buy pressure h1 (15) ---
    tx = (dex.get("txns", {}) or {}).get("h1", {}) if dex else {}
    buys, sells = tx.get("buys", 0), tx.get("sells", 0)
    bs = (buys / sells) if sells else (3 if buys else 0)
    b["buy_pressure"] = 15 if bs >= 2 else 11 if bs >= 1.5 else 8 if bs >= 1.2 else 5 if bs >= 1 else 2

    # --- price momentum h1 (15) ---
    chg = (dex.get("priceChange", {}) or {}).get("h1", 0) if dex else 0
    b["momentum"] = 15 if chg >= 100 else 12 if chg >= 40 else 8 if chg >= 10 else 4 if chg >= 0 else 0

    # --- rugcheck safety (25) ---
    flags = []
    rs = (rug.get("score_normalised", 50)) if rug else 50
    b["safety"] = 25 if rs == 0 else 20 if rs <= 10 else 15 if rs <= 25 else 8 if rs <= 50 else 3
    for r in (rug.get("risks") or []):
        flags.append(f"{r.get('level')}: {r.get('name')}")
    if not rug:
        flags.append("info: rugcheck tidak merespons")

    # --- holder concentration via rug risks already; liquidity (15) ---
    liq = (dex.get("liquidity", {}) or {}).get("usd", 0) if dex else 0
    b["liquidity"] = 15 if liq >= 50000 else 11 if liq >= 20000 else 7 if liq >= 8000 else 3

    # --- socials (10) ---
    b["socials"] = (4 if coin.get("twitter") else 0) + (3 if coin.get("telegram") else 0) + (3 if coin.get("website") else 0)

    total = sum(b.values())
    return total, b, flags, {"vol24": vol24, "ratio": ratio, "buys": buys, "sells": sells,
                            "chg_h1": chg, "liq": liq, "rug_score": rs}


def verdict(total):
    if total >= 75:
        return "POTENSIAL 🔥"
    if total >= 55:
        return "MENARIK 👀"
    if total >= 35:
        return "WASPADA ⚠️"
    return "SKIP 🚫"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--min-mc", type=float, default=8000)
    ap.add_argument("--max-mc", type=float, default=150000)
    ap.add_argument("--hours", type=float, default=6)
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--sort", default="created_timestamp",
                    choices=["created_timestamp", "market_cap"])
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--source", default="new", choices=["new", "boosts"],
                    help="new=scan coin terbaru pump.fun, boosts=token berbayar di DexScreener")
    a = ap.parse_args()

    now_ms = int(time.time() * 1000)
    if a.source == "boosts":
        coins = fetch_boosts(a.top)
        cands = coins
    else:
        coins = fetch_new_coins(a.limit, a.sort, a.offset)
        fresh = [c for c in coins
                 if (now_ms - c.get("created_timestamp", 0)) <= a.hours * 3600 * 1000
                 and a.min_mc <= (c.get("usd_market_cap") or 0) <= a.max_mc]
        fresh.sort(key=lambda c: c.get("usd_market_cap") or 0, reverse=True)
        cands = fresh[:a.top]

    rows = []
    for c in cands:
        mint = c["mint"]
        dex = fetch_dex(mint)
        rug = fetch_rug(mint)
        total, b, flags, m = score(c, dex, rug)
        age_min = (now_ms - c.get("created_timestamp", 0)) // 60000 if c.get("created_timestamp") else None
        mc = c.get("usd_market_cap") or (dex.get("marketCap") if dex else 0) or 0
        bt = (dex.get("baseToken") or {}) if dex else {}
        rows.append({"name": c.get("name") or bt.get("name"), "symbol": c.get("symbol") or bt.get("symbol") or "???",
                     "mint": mint,
                     "mc": round(mc), "age_min": age_min,
                     "complete": c.get("complete"), "total": total, "breakdown": b,
                     "flags": flags, "m": m,
                     "boost_desc": c.get("boost_desc"),
                     "socials": {"tw": bool(c.get("twitter")), "tg": bool(c.get("telegram")),
                                 "web": bool(c.get("website"))},
                     "dex_url": (dex.get("url") if dex else None)})
        time.sleep(0.3)

    rows.sort(key=lambda r: r["total"], reverse=True)
    out = {"scanned_at": datetime.now(timezone.utc).isoformat(),
           "filters": {"limit": a.limit, "sort": a.sort, "offset": a.offset, "min_mc": a.min_mc, "max_mc": a.max_mc,
                       "hours": a.hours, "candidates": len(rows)},
           "rows": [{**r, "verdict": verdict(r["total"])} for r in rows]}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
