#!/usr/bin/env python3
"""Read-only live checks for the TCG perp oracle case study.

For each site this checks: SHA-256 of served static assets against the snapshot in
the case study, on-chain settlement flags for the ACTIVE network, callers of the
wallet signing helper, and /api/prices coverage and cache headers.
With --check-upstream it also queries api.pokemontcg.io for every listed card's
updatedAt date and edition buckets, and shows which bucket each site is serving.

It does NOT verify the economic model, the chart analysis, the historical
precedents, or the quoted UI text (except indirectly, through matching hashes).

Exit codes:
  0  every check completed (hash drift and missing quotes are reported, not fatal)
  1  a request failed, a response could not be parsed, or settlement is unknown
  3  checks completed but an asset differs from the snapshot (only with --strict-hashes)

Zero third-party dependencies (Python 3.9+ stdlib only).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DEFAULT_HOSTS = ["https://www.pokemarkets.org", "https://www.pokeperps.org"]
USER_AGENT = "tcg-perp-oracle-verifier/1.0"
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}
MAX_BACKOFF_SECONDS = 20.0

# The 24 cards listed by both sites at snapshot time.
SNAPSHOT_CARDS = [
    "base1-4", "swsh7-215", "neo1-9", "swsh7-218", "swsh7-192", "base3-4", "base5-4", "neo1-18",
    "swsh7-205", "swsh7-212", "sv3pt5-199", "base2-11", "swsh7-209", "base3-5", "swsh35-79", "swsh35-74",
    "base2-4", "base1-2", "base3-2", "base1-15", "base3-12", "base1-10", "sv3pt5-193", "base1-58",
]

# SHA-256 of assets served 2026-12-25/26 UTC (same values as the case study, section 6).
SNAPSHOT_HASHES: dict[str, dict[str, str]] = {
    "www.pokemarkets.org": {
        "/": "89a42915f51f34de5d1a19ff3a1f6d019c7f19ef6c71c677b1a62faafc672518",
        "/pool.html": "099bb16592baa7311ba96b4d7d66dfe6ce5a20bb4f96cc94d192a2b8b147dd42",
        "/js/app.js": "3b97f45f8c3f7846960135ebc4b4e4019201176ad3d1c1d8f1e05febfa693b8c",
        "/js/config.js": "87e8f607748faf76d281d73a8490ba717c1b9bf02fef26534818f047d29ba9be",
        "/js/feed.js": "b67bf76f4b079d4b99f301ff06bdbf180d62d12a793fb534815de60ddb5985df",
        "/js/chart.js": "c6e382e4cffa363a600a57c7068a1889188d52491ee1ab57c41ac7c9d73c113d",
        "/js/indicators.js": "52d59cafdad2acc08a8eb0f42555fc8473a7d5446d4c300282a85b31ddbc17e0",
        "/js/onchain-config.js": "d7184e305135d78ccd290fea4bf477b6abda0d9141979f490242132fac26b785",
        "/js/pool.js": "5e7f88b419d24e7f165e9ff7a37db724f8a4ec07c54d8429515e61dbdea0bedf",
        "/js/trade.js": "f3855f90ec41ca87c561031eea8dc028a1cb5f94c0af5f2d81a39c530ca6506a",
        "/js/wallet.js": "19145074f9b535d789d8e0aac0ab0ce7a1babb0be555c2d82212e5b5e0a466b1",
        "/js/vendor/lightweight-charts.js": "c0992580867c4912cc9385b3c2728315bcc1a76c7f1087dca908430fccdf31d7",
    },
    "www.pokeperps.org": {
        "/": "c88cf5c056a48103857addd5b0d525d52d7b6a42f5dfc9bc17c5d04ca1ccc666",
        "/pool.html": "1d578d8f9bf40a80564ca4fb425e59222876f83746d9bd19a1232f531f3503d8",
        "/promo.html": "a6db9202ebda8ee5c7daf2a1e7719047af822055a275fe861fe19cd6c89b650e",
        "/js/app.js": "9038b820963d1a47526ae9a8cb0ce2c42839bc017306a2c582612135dc05988b",
        "/js/config.js": "ea554eecd54f0e44ed20a2c196a64a2bf34a285ec176f74fc178ed96be32944b",
        "/js/feed.js": "b67bf76f4b079d4b99f301ff06bdbf180d62d12a793fb534815de60ddb5985df",
        "/js/chart.js": "a2c3f0274af66eecbbd8426eab320ee897dee6e620a63d8f3a40cfd232af8830",
        "/js/indicators.js": "52d59cafdad2acc08a8eb0f42555fc8473a7d5446d4c300282a85b31ddbc17e0",
        "/js/onchain-config.js": "30f25e4730c8cef7a68667b87d64f3e492e77afd61c7162ec75006eb1ad3e61f",
        "/js/pool.js": "ee3c1f95a6e101287a5ae9b3fd2ec3ac4e7d5b2a0f6701171a32e065c23de105",
        "/js/trade.js": "5a03260f86bffde943ece93ec885a2e90261bf8ee33153b8da1c83d31811eb55",
        "/js/wallet.js": "26ea6061b12959a7d8437a69385648f996a642791622cace7e68c095b793e29b",
        "/js/vendor/lightweight-charts.js": "c0992580867c4912cc9385b3c2728315bcc1a76c7f1087dca908430fccdf31d7",
    },
}
# Assets to fetch for a host that has no snapshot.
GENERIC_ASSETS = sorted(set(SNAPSHOT_HASHES["www.pokemarkets.org"]))


class FetchError(Exception):
    """A URL could not be retrieved with HTTP 200 after all attempts."""


def fetch(url: str, timeout: float, attempts: int) -> tuple[dict[str, str], bytes, int]:
    """GET a URL (following redirects). Returns (headers, body, attempts used)."""
    last = "no attempt made"
    for attempt in range(1, attempts + 1):
        retryable = True
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                if resp.status == 200 and body:
                    return {k.lower(): v for k, v in resp.headers.items()}, body, attempt
                last = f"HTTP {resp.status}, {len(body)} byte body"
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
            retryable = exc.code in RETRYABLE_STATUS
        except Exception as exc:  # DNS, TLS, timeout, reset, truncated body, bad URL
            last = f"{type(exc).__name__}: {exc}"
        if not retryable:
            break
        if attempt < attempts:
            time.sleep(min(2.0 ** (attempt - 1), MAX_BACKOFF_SECONDS))
    raise FetchError(last)


def parse_markets(config_js: str) -> list[dict[str, Any]]:
    pattern = re.compile(
        r"sym:\s*'([^']+)',\s*name:\s*'([^']+)',\s*set:\s*'([^']+)',\s*"
        r"card:\s*'([^']+)',\s*baseSpot:\s*([0-9.]+)"
    )
    return [
        {"sym": sym, "name": name, "set": set_label, "card": card, "baseSpot": float(seed)}
        for sym, name, set_label, card, seed in pattern.findall(config_js)
    ]


def _object_body(source: str, key: str) -> str | None:
    """Return the text inside `key: { ... }`, matching nested braces."""
    start = re.search(rf"\b{re.escape(key)}:\s*\{{", source)
    if not start:
        return None
    depth = 1
    for pos in range(start.end(), len(source)):
        depth += {"{": 1, "}": -1}.get(source[pos], 0)
        if depth == 0:
            return source[start.end():pos]
    return None


def parse_onchain_config(source: str) -> dict[str, Any]:
    """Read programId/vault for the ACTIVE network. Anything unparseable is 'unknown'."""
    result: dict[str, Any] = {"active": None, "program_id": None, "vault": None, "settles_live": "unknown"}
    active = re.search(r"\bACTIVE\s*=\s*['\"]([^'\"]+)['\"]", source)
    if not active:
        result["error"] = "ACTIVE network not found"
        return result
    result["active"] = active.group(1)
    block = _object_body(source, active.group(1))
    if block is None:
        result["error"] = f"no config block for ACTIVE network {active.group(1)!r}"
        return result
    program = re.search(r"\bprogramId:\s*(['\"])(.*?)\1", block)
    vault = re.search(r"\bvault:\s*(['\"])(.*?)\1", block)
    if not program or not vault:
        result["error"] = "programId or vault is not a string literal"
        return result
    result["program_id"], result["vault"] = program.group(2), vault.group(2)
    result["settles_live"] = bool(program.group(2) and vault.group(2))
    return result


def find_signing_callers(sources: dict[str, str]) -> list[str]:
    """Paths that reference signAndSend() outside its own definition."""
    callers = []
    for path, text in sources.items():
        without_definition = re.sub(r"function\s+signAndSend\s*\(", "", text)
        if re.search(r"\bsignAndSend\b", without_definition):
            callers.append(path)
    return callers


def parse_quotes(body: bytes) -> tuple[dict[str, float], Any]:
    payload = json.loads(body.decode("utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("quotes"), list):
        raise ValueError("unexpected /api/prices shape")
    quotes = {
        q["id"]: float(q["price"])
        for q in payload["quotes"]
        if isinstance(q, dict) and "id" in q and isinstance(q.get("price"), (int, float))
    }
    return quotes, payload.get("source")


def inspect_host(base_url: str, timeout: float, attempts: int) -> dict[str, Any]:
    result: dict[str, Any] = {
        "host": base_url,
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "errors": [],
        "assets": [],
        "onchain": {"active": None, "program_id": None, "vault": None, "settles_live": "unknown"},
        "sign_and_send_callers": "unknown",
        "prices": None,
        "markets": [],
    }
    errors = result["errors"]
    expected = SNAPSHOT_HASHES.get(urllib.parse.urlsplit(base_url).netloc, {})

    sources: dict[str, str] = {}
    paths = list(expected) or GENERIC_ASSETS
    for index, path in enumerate(paths):
        try:
            _, body, _ = fetch(base_url + path, timeout, attempts)
        except FetchError as exc:
            errors.append(f"{path}: {exc}")
            result["assets"].append({"path": path, "status": "ERROR", "sha256": None})
            if index == 0 and not str(exc).startswith("HTTP "):
                errors.append("host unreachable; remaining checks skipped")
                return result
            continue
        digest = hashlib.sha256(body).hexdigest()
        want = expected.get(path)
        status = "NO SNAPSHOT" if want is None else "MATCH" if digest == want else "DRIFT"
        result["assets"].append({"path": path, "status": status, "sha256": digest, "bytes": len(body)})
        sources[path] = body.decode("utf-8", errors="replace")

    if "/js/onchain-config.js" in sources:
        result["onchain"] = parse_onchain_config(sources["/js/onchain-config.js"])
        if result["onchain"]["settles_live"] == "unknown":
            errors.append(f"onchain-config.js: {result['onchain'].get('error')}")
    callers = find_signing_callers(sources)
    if callers or len(sources) == len(paths):
        result["sign_and_send_callers"] = callers

    markets = parse_markets(sources.get("/js/config.js", ""))
    if not markets:
        errors.append("config.js: no markets parsed; /api/prices check skipped")
        return result

    ids = urllib.parse.quote(",".join(m["card"] for m in markets), safe=",")
    try:
        headers, body, _ = fetch(f"{base_url}/api/prices?ids={ids}", timeout, attempts)
        quotes, source = parse_quotes(body)
    except (FetchError, ValueError) as exc:
        errors.append(f"/api/prices: {exc}")
        return result
    result["prices"] = {
        "source": source,
        "quotes_returned": sum(m["card"] in quotes for m in markets),
        "markets_listed": len(markets),
        "cache_control": headers.get("cache-control"),
        "x_vercel_cache": headers.get("x-vercel-cache"),
        "age_seconds": headers.get("age"),
    }
    for m in markets:
        live = quotes.get(m["card"])
        delta = round((live / m["baseSpot"] - 1.0) * 100.0, 1) if live is not None and m["baseSpot"] else None
        result["markets"].append({**m, "livePrice": live, "deltaPct": delta})
    return result


def inspect_card(card: str, timeout: float, attempts: int) -> dict[str, Any]:
    url = f"https://api.pokemontcg.io/v2/cards/{urllib.parse.quote(card)}?select=id,name,tcgplayer"
    entry: dict[str, Any] = {"card": card}
    try:
        _, body, used = fetch(url, timeout, attempts)
        data = json.loads(body.decode("utf-8"))["data"]
        tcg = data.get("tcgplayer") or {}
        entry["name"] = data.get("name")
        entry["attempts"] = used
        entry["updatedAt"] = tcg.get("updatedAt")
        updated = dt.datetime.strptime(tcg["updatedAt"], "%Y/%m/%d").date()
        entry["age_days"] = (dt.datetime.now(dt.timezone.utc).date() - updated).days
        entry["buckets"] = {
            k: v["market"]
            for k, v in (tcg.get("prices") or {}).items()
            if isinstance(v, dict) and isinstance(v.get("market"), (int, float)) and v["market"] > 0
        }
        if len(entry["buckets"]) > 1:
            values = entry["buckets"].values()
            entry["max_to_min_ratio"] = round(max(values) / min(values), 2)
    except (FetchError, ValueError, KeyError, TypeError, AttributeError) as exc:
        entry["error"] = f"{type(exc).__name__}: {exc}"
    return entry


def served_buckets(entry: dict[str, Any], hosts: list[dict[str, Any]]) -> dict[str, str]:
    """For each host, name the upstream bucket whose market price equals its quote."""
    out = {}
    for host in hosts:
        live = next((m["livePrice"] for m in host["markets"] if m["card"] == entry["card"]), None)
        if live is None:
            out[host["host"]] = "no quote"
            continue
        match = [k for k, v in entry.get("buckets", {}).items() if abs(v - live) < 0.005]
        out[host["host"]] = "/".join(match) or "no match"
    return out


def print_host(r: dict[str, Any]) -> None:
    print("=" * 88)
    print(f"HOST: {r['host']}  (checked {r['checked_at_utc']})")
    print("=" * 88)
    oc = r["onchain"]
    print(
        f"On-chain settlement: SETTLES={oc['settles_live']} "
        f"(ACTIVE={oc['active']}, programId={oc['program_id']!r}, vault={oc['vault']!r})"
    )
    callers = r["sign_and_send_callers"]
    shown = callers if isinstance(callers, str) else (", ".join(callers) or "none")
    print(f"signAndSend callers: {shown} (in the assets listed below)")
    matched = sum(a["status"] == "MATCH" for a in r["assets"])
    print(f"Snapshot hashes:     {matched}/{len(r['assets'])} match")
    for a in r["assets"]:
        print(f"  {a['status']:<11} {a['path']:<34} {(a['sha256'] or '-')[:16]}")
    p = r["prices"]
    if p:
        print(f"/api/prices:         source={p['source']} | quotes={p['quotes_returned']}/{p['markets_listed']}")
        print(f"Cache:               {p['cache_control']} | X-Vercel-Cache={p['x_vercel_cache']} | Age={p['age_seconds']}")
        print()
        print(f"{'SYM':<6} {'CARD':<11} {'NAME':<16} {'SEED':>10} {'LIVE':>10} {'DELTA':>8}")
        for m in r["markets"]:
            live = f"${m['livePrice']:,.2f}" if m["livePrice"] is not None else "MISSING"
            delta = f"{m['deltaPct']:+.1f}%" if m["deltaPct"] is not None else "-"
            print(f"{m['sym']:<6} {m['card']:<11} {m['name']:<16} {'$' + format(m['baseSpot'], ',.2f'):>10} {live:>10} {delta:>8}")
    for e in r["errors"]:
        print(f"ERROR: {e}")
    print()


def print_upstream(entries: list[dict[str, Any]]) -> None:
    print("=" * 88)
    print("UPSTREAM: api.pokemontcg.io (tcgplayer.updatedAt and price buckets)")
    print("=" * 88)
    ok = [e for e in entries if "error" not in e]
    print(f"Cards answering: {len(ok)}/{len(entries)}")
    for date in sorted({e["updatedAt"] for e in ok}):
        group = [e for e in ok if e["updatedAt"] == date]
        print(f"  updatedAt {date}: {len(group)}/{len(ok)} cards ({group[0]['age_days']} days old)")
    dual = [e for e in ok if "max_to_min_ratio" in e]
    print(f"Cards with more than one price bucket: {len(dual)}")
    for e in dual:
        buckets = ", ".join(f"{k}=${v:,.2f}" for k, v in e["buckets"].items())
        print(f"  {e['card']:<9} {e['name']:<15} {buckets} ({e['max_to_min_ratio']}x)")
        for host, bucket in e.get("served_bucket", {}).items():
            print(f"            {urllib.parse.urlsplit(host).netloc or host}: {bucket}")
    for e in entries:
        if "error" in e:
            print(f"ERROR: {e['card']}: {e['error']}")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only live checks for the TCG perp case study.")
    parser.add_argument("--host", action="append", help="Target host URL (repeatable). Defaults to both case-study sites.")
    parser.add_argument("--check-upstream", action="store_true", help="Also query api.pokemontcg.io for all 24 cards.")
    parser.add_argument("--timeout", type=float, default=30.0, help="Per-request timeout in seconds (default: 30).")
    parser.add_argument("--retries", type=int, default=8, help="Retries per upstream card (default: 8).")
    parser.add_argument("--strict-hashes", action="store_true", help="Exit 3 if any asset differs from the snapshot.")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print machine-readable JSON output.")
    args = parser.parse_args()
    if args.timeout <= 0 or args.retries < 0:
        parser.error("--timeout must be positive and --retries must not be negative")

    hosts = []
    for host in args.host or DEFAULT_HOSTS:
        host = host.rstrip("/")
        hosts.append(inspect_host(host if "://" in host else f"https://{host}", args.timeout, attempts=3))

    upstream = None
    if args.check_upstream:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            upstream = list(pool.map(lambda c: inspect_card(c, args.timeout, args.retries + 1), SNAPSHOT_CARDS))
        for entry in upstream:
            if "max_to_min_ratio" in entry:
                entry["served_bucket"] = served_buckets(entry, hosts)

    failed = any(h["errors"] for h in hosts) or any("error" in e for e in upstream or [])
    drift = any(a["status"] == "DRIFT" for h in hosts for a in h["assets"])
    code = 1 if failed else 3 if drift and args.strict_hashes else 0

    if args.as_json:
        print(json.dumps({"exit_code": code, "hash_drift": drift, "hosts": hosts, "upstream": upstream}, indent=2, allow_nan=False))
    else:
        for h in hosts:
            print_host(h)
        if upstream is not None:
            print_upstream(upstream)
        print(f"RESULT: {'ERRORS (see above)' if failed else 'all checks completed'}; "
              f"hash drift: {'yes' if drift else 'none'}; exit code {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
