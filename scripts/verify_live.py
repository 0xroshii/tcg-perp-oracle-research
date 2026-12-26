#!/usr/bin/env python3
"""Read-only live verification script for TCG perp oracle case study.

Independently inspects publicly served config, on-chain settlement flags,
HTTP caching headers, /api/prices coverage, and (optionally) upstream
pokemontcg.io freshness and edition-bucket spreads.

Zero third-party dependencies (Python 3.9+ stdlib only).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DEFAULT_HOSTS = [
    "https://www.pokemarkets.org",
    "https://www.pokeperps.org",
]

UPSTREAM_SAMPLE_CARDS = ["base1-4", "neo1-18", "swsh7-215", "base5-4"]

USER_AGENT = "tcg-perp-oracle-research/1.0 (+https://github.com/0xroshii/tcg-perp-oracle-research)"


def http_get(url: str, timeout: int = 20) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, headers, resp.read()
    except urllib.error.HTTPError as exc:
        headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        body = exc.read() if exc.fp else b""
        return exc.code, headers, body


def parse_markets(config_js: str) -> list[dict[str, Any]]:
    pattern = re.compile(
        r"sym:\s*'([^']+)',\s*name:\s*'([^']+)',\s*set:\s*'([^']+)',\s*"
        r"card:\s*'([^']+)',\s*baseSpot:\s*([0-9.]+),\s*iv:\s*([0-9.]+)"
    )
    out = []
    for sym, name, set_label, card_id, base_spot, iv in pattern.findall(config_js):
        out.append(
            {
                "sym": sym,
                "name": name,
                "set": set_label,
                "card": card_id,
                "baseSpot": float(base_spot),
                "iv": float(iv),
            }
        )
    return out


def parse_onchain_config(onchain_js: str) -> dict[str, Any]:
    mainnet_block = re.search(r"mainnet:\s*\{(.*?)\n\s*\},", onchain_js, re.S)
    block = mainnet_block.group(1) if mainnet_block else onchain_js
    prog = re.search(r"programId:\s*'([^']*)'", block)
    vault = re.search(r"vault:\s*'([^']*)'", block)
    active = re.search(r"ACTIVE\s*=\s*'([^']*)'", onchain_js)
    program_id = prog.group(1) if prog else ""
    vault_addr = vault.group(1) if vault else ""
    return {
        "active": active.group(1) if active else None,
        "mainnet_program_id": program_id,
        "mainnet_vault": vault_addr,
        "settles_live": bool(program_id and vault_addr),
    }


def inspect_host(base_url: str, timeout: int) -> dict[str, Any]:
    result: dict[str, Any] = {
        "host": base_url,
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    # 1. Fetch js/config.js
    status, _, cfg_bytes = http_get(f"{base_url}/js/config.js", timeout=timeout)
    result["config_js_status"] = status
    result["config_js_sha256"] = hashlib.sha256(cfg_bytes).hexdigest()
    markets = parse_markets(cfg_bytes.decode("utf-8", errors="replace")) if status == 200 else []
    result["markets_count"] = len(markets)

    # 2. Fetch js/onchain-config.js
    oc_status, _, oc_bytes = http_get(f"{base_url}/js/onchain-config.js", timeout=timeout)
    result["onchain_config_status"] = oc_status
    result["onchain_config_sha256"] = hashlib.sha256(oc_bytes).hexdigest()
    result["onchain"] = (
        parse_onchain_config(oc_bytes.decode("utf-8", errors="replace"))
        if oc_status == 200
        else {"error": f"HTTP {oc_status}"}
    )

    # 3. Fetch js/feed.js hash
    fd_status, _, fd_bytes = http_get(f"{base_url}/js/feed.js", timeout=timeout)
    result["feed_js_status"] = fd_status
    result["feed_js_sha256"] = hashlib.sha256(fd_bytes).hexdigest()

    # 4. Query /api/prices for all configured markets
    if markets:
        ids_param = urllib.parse.quote(",".join(m["card"] for m in markets), safe=",")
        p_status, p_headers, p_bytes = http_get(f"{base_url}/api/prices?ids={ids_param}", timeout=timeout)
        result["prices_api_status"] = p_status
        result["cache_control"] = p_headers.get("cache-control")
        result["cdn_cache_control"] = p_headers.get("cdn-cache-control")
        result["x_vercel_cache"] = p_headers.get("x-vercel-cache")
        try:
            payload = json.loads(p_bytes.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            payload = {}
        quotes = {q["id"]: q["price"] for q in payload.get("quotes", []) if "id" in q}
        result["prices_source"] = payload.get("source")
        result["quotes_returned"] = len(quotes)
        rows = []
        for m in markets:
            live_px = quotes.get(m["card"])
            delta_pct = (
                round((live_px - m["baseSpot"]) / m["baseSpot"] * 100.0, 2)
                if live_px is not None and m["baseSpot"]
                else None
            )
            rows.append(
                {
                    "sym": m["sym"],
                    "card": m["card"],
                    "name": m["name"],
                    "baseSpot": m["baseSpot"],
                    "livePrice": live_px,
                    "deltaPct": delta_pct,
                }
            )
        result["markets"] = rows
    else:
        result["markets"] = []

    return result


def inspect_upstream(card_ids: list[str], timeout: int) -> list[dict[str, Any]]:
    today = dt.datetime.now(dt.timezone.utc).date()
    out = []
    for cid in card_ids:
        url = f"https://api.pokemontcg.io/v2/cards/{urllib.parse.quote(cid)}?select=id,name,tcgplayer"
        entry: dict[str, Any] = {"card": cid, "url": url}
        try:
            status, _, body = http_get(url, timeout=timeout)
            entry["http_status"] = status
            if status == 200 and body:
                data = json.loads(body.decode("utf-8", errors="replace")).get("data", {})
                tcg = data.get("tcgplayer", {}) or {}
                updated_at = tcg.get("updatedAt")
                entry["name"] = data.get("name")
                entry["updatedAt"] = updated_at
                if updated_at:
                    try:
                        u_date = dt.datetime.strptime(updated_at, "%Y/%m/%d").date()
                        entry["stale_days"] = (today - u_date).days
                    except ValueError:
                        entry["stale_days"] = None
                prices = tcg.get("prices", {}) or {}
                buckets = {k: v.get("market") for k, v in prices.items() if isinstance(v, dict)}
                entry["market_buckets"] = buckets
                valid_vals = [v for v in buckets.values() if isinstance(v, (int, float)) and v > 0]
                if len(valid_vals) >= 2:
                    entry["bucket_max_to_min_ratio"] = round(max(valid_vals) / min(valid_vals), 2)
            else:
                entry["error"] = f"HTTP {status} / empty body"
        except Exception as exc:
            entry["error"] = str(exc)
        out.append(entry)
    return out


def print_report(host_results: list[dict[str, Any]], upstream_results: list[dict[str, Any]] | None) -> None:
    for r in host_results:
        print("=" * 78)
        print(f"HOST: {r['host']}  (checked {r['checked_at_utc']})")
        print("=" * 78)
        oc = r.get("onchain", {})
        print(
            f"On-chain settlement: SETTLES={oc.get('settles_live')} "
            f"(active={oc.get('active')}, programId={oc.get('mainnet_program_id')!r}, "
            f"vault={oc.get('mainnet_vault')!r})"
        )
        print(f"feed.js SHA-256:     {r.get('feed_js_sha256')}")
        print(
            f"/api/prices:         HTTP {r.get('prices_api_status')} | "
            f"source={r.get('prices_source')} | "
            f"quotes={r.get('quotes_returned')}/{r.get('markets_count')}"
        )
        print(f"Cache-Control:       {r.get('cache_control')}")
        if r.get("cdn_cache_control"):
            print(f"CDN-Cache-Control:   {r.get('cdn_cache_control')}")
        print()
        print(f"{'SYM':<6} {'CARD':<11} {'NAME':<16} {'SEED':>9} {'LIVE':>9} {'DELTA':>9}")
        print("-" * 66)
        for m in r.get("markets", []):
            live_str = f"${m['livePrice']:,.2f}" if m["livePrice"] is not None else "MISSING"
            delta_str = f"{m['deltaPct']:+.1f}%" if m["deltaPct"] is not None else "MISSING"
            print(
                f"{m['sym']:<6} {m['card']:<11} {m['name']:<16} "
                f"${m['baseSpot']:>8,.2f} {live_str:>9} {delta_str:>9}"
            )
        print()

    if upstream_results is not None:
        print("=" * 78)
        print("UPSTREAM CHECK: api.pokemontcg.io (TCGplayer freshness & edition buckets)")
        print("=" * 78)
        for u in upstream_results:
            if "error" in u:
                print(f"  {u['card']:<10} ERROR: {u['error']}")
                continue
            stale = f" ({u['stale_days']} days stale)" if u.get("stale_days") is not None else ""
            ratio = (
                f" | max/min bucket ratio: {u['bucket_max_to_min_ratio']}x"
                if "bucket_max_to_min_ratio" in u
                else ""
            )
            print(
                f"  {u['card']:<10} {u.get('name', ''):<14} "
                f"updatedAt={u.get('updatedAt')}{stale} | "
                f"buckets={u.get('market_buckets')}{ratio}"
            )
        print()


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify live TCG perp frontend config & oracle endpoints.")
    parser.add_argument("--host", action="append", help="Target host URL (repeatable). Defaults to both case-study domains.")
    parser.add_argument("--check-upstream", action="store_true", help="Also query api.pokemontcg.io directly for updatedAt and edition buckets.")
    parser.add_argument("--timeout", type=int, default=20, help="HTTP timeout in seconds (default: 20).")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print machine-readable JSON output.")
    args = parser.parse_args()

    hosts = args.host or DEFAULT_HOSTS
    host_results = []
    for h in hosts:
        try:
            host_results.append(inspect_host(h.rstrip("/"), timeout=args.timeout))
        except Exception as exc:
            host_results.append({"host": h, "error": str(exc)})

    upstream_results = inspect_upstream(UPSTREAM_SAMPLE_CARDS, timeout=args.timeout) if args.check_upstream else None

    if args.as_json:
        print(json.dumps({"hosts": host_results, "upstream": upstream_results}, indent=2))
    else:
        print_report(host_results, upstream_results)
    return 0


if __name__ == "__main__":
    sys.exit(main())
