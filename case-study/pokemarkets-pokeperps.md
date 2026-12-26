# Case Study: Forensic Oracle & Frontend Audit of `pokemarkets.org` and `pokeperps.org`

- **Inspection Window:** December 25–26, 2026 UTC
- **Target Domains:** `https://www.pokemarkets.org` (`@pokemarketsfun_`) and `https://www.pokeperps.org` (`@TryPokePerps`)
- **Methodology:** Read-only HTTP inspection of publicly served HTML, client-side ES modules (`/js/*.js`), `/api/prices` responses, HTTP cache headers, and upstream `api.pokemontcg.io` responses. No private infrastructure was accessed and no exploits were attempted.

---

## 1. Executive Summary

Both `pokemarkets.org` and `pokeperps.org` deploy virtually identical static frontends on Vercel (sharing a **byte-for-byte identical** `js/feed.js`, SHA-256 `b67bf76f...5985df`) advertising a Solana USDC perpetual futures exchange for 24 Pokemon TCG cards with up to `10x` leverage.

Direct inspection of the served frontend modules and live `/api/prices` API establishes four primary findings:

1. **Claimed Oracle vs. Actual Feed:** The landing page (`#oracle`) describes a 4-source graded-card oracle published on-chain every block. In reality, `/api/prices` proxies a single third-party endpoint (`pokemontcg.io`) returning **raw (ungraded)** TCGplayer market prices whose upstream `updatedAt` timestamp was observed at **`2026/10/15`** (**72 days stale** as of December 26, 2026 UTC).
2. **Synthetic Charts, Volume, and Funding:** All 80 historical candles, `400K–1.2M` volume bars, intraday ticks, funding rates, and `LONG % / SHORT %` open-interest ratios are generated client-side using `Math.random()`.
3. **The Viral `ZARD-PERP` "God Candle" Is a Client-Side Startup Artifact:** Because `config.js` hardcodes `ZARD`'s fallback seed at `$800` while `/api/prices` returns `$954.65`, every visitor's browser generates 80 synthetic candles around `$800` and then walks the single rightmost candle vertically toward `$954.65` with zero real trades.
4. **On-Chain Settlement Is Not Live (and Wallet Code Appears Benign):** In both sites' `js/onchain-config.js`, `programId` and `vault` are empty strings (`SETTLES = false`), `poolStats()` returns `{ tvl: 0, oi: 0 }`, and `openPosition()` unconditionally throws `NOT_LIVE`. Inspection of `js/wallet.js` shows standard Solana wallet-connect code with **no drainer or malicious transaction construction observed** as of the snapshot date.

---

## 2. Claimed Architecture vs. Verified Implementation

| Component | Claimed in Landing Page (`#how` / `#oracle` / `pool.html`) | Verified in Served Code & Live API (Dec 25–26, 2026 UTC) |
| --- | --- | --- |
| **Oracle sources** | 4 weighted feeds: Marketplace sales (45%, 12s lag), Auction house settlements (30%, 60s lag), Grading pop-report deltas (15%, hourly), Dealer bid/ask survey (10%, hourly) | Single source: `/api/prices` → `pokemontcg.io` (`"source":"pokemontcg"`). None of the four claimed feeds exist in the client or API response. |
| **Card grade / condition** | "Every market tracks a live index built from real graded-card sales" | **Raw (ungraded)** TCGplayer market prices. `config.js` itself comments: *"prices are raw TCG market, so never a fabricated PSA grade."* |
| **Update frequency / freshness** | "Publishes a fresh mark on-chain every block" (12s–60s lag) | Upstream `api.pokemontcg.io` returned `tcgplayer.updatedAt: "2026/10/15"` (**72 days stale** as of Dec 26, 2026 UTC). `feed.js` notes TCGplayer updates ~daily and polls `/api/prices` every 60s. `pokemarkets.org` also caches at Vercel CDN (`s-maxage=600, stale-while-revalidate=3600`). |
| **Charts & Volume** | Live trading terminal with candlestick OHLCV (`400K–1.2M` bars) | `chart.js` (`synthCandles`) synthesizes 80 historical candles backward via Box-Muller `Math.random()` and invents volume as `Math.round(1e5 * (0.5 + Math.random()) * (spot / 100))`. |
| **Funding & L/S Ratio** | "When longs crowd a card, they pay shorts... LONG 58% / SHORT 42%" | Open interest is `0`. `feed.js` derives `s.funding` from the synthetic random-walk day move; `app.js` derives the L/S bar purely from `Math.min(72, Math.max(28, 50 + s.funding * 4000))`. |
| **On-Chain Vault & Trading** | Solana USDC cross-margin LP vault, up to `10x` leverage, `6 bps` taker fee, `8%` MMR | `onchain-config.js` has `programId: ''`, `vault: ''`, `SETTLES = false`. `pokeperps.org/js/onchain-config.js` explicitly notes ~2.81 SOL mainnet deploy rent has not been paid. `trade.js` throws `NOT_LIVE` on `openPosition()`. |
| **Wallet Integration** | Solana wallet connect (Phantom / Solflare / etc.) | `wallet.js` implements standard Solana wallet provider discovery and connection; no drainer or covert signing logic observed at snapshot time. |

---

## 3. Anatomy of the Client-Side `ZARD-PERP` "God Candle"

On December 25, 2026, a viral post on X shared a screenshot of `ZARD-PERP` (`Charizard · Base Set · Holo · live index`) printing a single vertical candle from `~$800` to `$909.09`, attributing the move to traders front-running the post.

Tracing the frontend execution path shows the candle is a deterministic browser-side initialization artifact:

1. **Hardcoded seed (`js/config.js`):**
   `ZARD` (`base1-4`) is configured with `baseSpot: 800`, `iv: 0.55`.
2. **Synthetic history generation (`js/chart.js`, lines 33–52):**
   On initial load (before `/api/prices` resolves), `synthCandles(state.spot, state.iv, cfg.sec, cfg.n)` synthesizes 80 historical bars backward from `spot = 800` using a Gaussian random walk (`gaussC()`), attaching synthetic volume bars (`1e5 * (0.5 + Math.random()) * (spot / 100)` — producing `400K–1.2M` per candle for an `$800` card).
3. **Async API re-anchor (`js/feed.js`, lines 73–92):**
   `feed._poll()` fetches `/api/prices?ids=...`, receives `{"id":"base1-4","name":"Charizard","price":954.65}` (`+19.3%` above the `$800` seed), and sets `s.anchor = 954.65` without regenerating historical candles.
4. **Mean-reversion tick loop (`js/feed.js`, lines 56–69 & `js/chart.js`, lines 210–217):**
   Every `1500 ms`, `feed._walk()` applies a `2%` mean-reversion step toward `s.anchor`:
   ```js
   const revert = (s.anchor - s.price) / s.anchor * 0.02;
   s.price = Math.max(0.01, s.price * (1 + sigma * gauss() + revert));
   ```
   Each tick calls `chart.setLast(price)`, which mutates **only `bars[bars.length - 1]`** (`k.close = price; if (price > k.high) k.high = price;`).

**Result:** Every visitor who opens the page watches `ZARD-PERP` climb monotonically inside the final candle from `$800` → `$909` → `$954.65` over roughly 1–2 minutes. No order was placed and no liquidity moved.

---

## 4. All 24 Listed Markets: Seed vs. Live `/api/prices` Audit

Captured at **2026-12-26 01:19 UTC** via `GET /api/prices?ids=<all 24 card IDs>`.

- `www.pokemarkets.org`: returned **21 / 24** quotes (`Cache-Control: public, max-age=60, s-maxage=600, stale-while-revalidate=3600`). Missing: `GENG`, `ZVMX`, `BLAS`.
- `www.pokeperps.org`: returned **24 / 24** quotes (`Cache-Control: public, max-age=0, must-revalidate`).

| Symbol | Card ID | Name | Set Label | Hardcoded `baseSpot` | `pokemarkets.org` Live | `pokeperps.org` Live | Seed → Live Delta |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| `ZARD` | `base1-4` | Charizard | Base Set · Holo | `$800.00` | `$954.65` | `$954.65` | `+19.3%` |
| `MOON` | `swsh7-215` | Umbreon VMAX | Evolving Skies · Alt Art | `$2,242.00` | `$2,264.70` | `$2,264.70` | `+1.0%` |
| `LUGI` | `neo1-9` | Lugia | Neo Genesis · Holo | `$1,300.00` | `$1,300.00` | `$1,300.00` | `0.0%` |
| `RAYQ` | `swsh7-218` | Rayquaza VMAX | Evolving Skies · Alt Art | `$1,250.00` | `$1,278.52` | `$1,278.52` | `+2.3%` |
| `DRAV` | `swsh7-192` | Dragonite V | Evolving Skies · Alt Art | `$555.00` | `$505.93` | `$505.93` | `-8.8%` |
| `DRGN` | `base3-4` | Dragonite | Fossil · Holo | `$462.00` | `$514.87` | `$514.87` | `+11.4%` |
| `DKZ` | `base5-4` | Dark Charizard | Team Rocket · Holo | `$444.00` | `$62.35` | `$62.35` | **`-86.0%`** |
| `TYPH` | `neo1-18` | Typhlosion | Neo Genesis · Holo | `$435.00` | `$699.99` | `$699.99` | **`+60.9%`** |
| `LEAF` | `swsh7-205` | Leafeon VMAX | Evolving Skies · Alt Art | `$417.00` | `$381.74` | `$381.74` | `-8.5%` |
| `SYLV` | `swsh7-212` | Sylveon VMAX | Evolving Skies · Alt Art | `$407.00` | `$384.06` | `$384.06` | `-5.6%` |
| `CHAR` | `sv3pt5-199` | Charizard ex | 151 · Special Illust. | `$400.00` | `$323.37` | `$323.37` | `-19.2%` |
| `SNOR` | `base2-11` | Snorlax | Jungle · Holo | `$385.00` | `$369.25` | `$369.25` | `-4.1%` |
| `GLAC` | `swsh7-209` | Glaceon VMAX | Evolving Skies · Alt Art | `$304.00` | `$307.86` | `$307.86` | `+1.3%` |
| `GENG` | `base3-5` | Gengar | Fossil · Holo | `$315.00` | *MISSING* | `$725.00` | **`+130.2%`** |
| `ZARV` | `swsh35-79` | Charizard V | Champions Path · SR | `$261.00` | `$257.47` | `$257.47` | `-1.4%` |
| `ZVMX` | `swsh35-74` | Charizard VMAX | Champions Path · Alt | `$234.00` | *MISSING* | `$202.68` | `-13.4%` |
| `JOLT` | `base2-4` | Jolteon | Jungle · Holo | `$237.00` | `$272.28` | `$272.28` | `+14.9%` |
| `BLAS` | `base1-2` | Blastoise | Base Set · Holo | `$225.00` | *MISSING* | `$226.58` | `+0.7%` |
| `ARTI` | `base3-2` | Articuno | Fossil · Holo | `$202.00` | `$200.81` | `$200.81` | `-0.6%` |
| `VENU` | `base1-15` | Venusaur | Base Set · Holo | `$169.00` | `$168.18` | `$168.18` | `-0.5%` |
| `MOLT` | `base3-12` | Moltres | Fossil · Holo | `$185.00` | `$196.62` | `$196.62` | `+6.3%` |
| `MEW2` | `base1-10` | Mewtwo | Base Set · Holo | `$79.00` | `$86.16` | `$86.16` | `+9.1%` |
| `MEWX` | `sv3pt5-193` | Mew ex | 151 · Ultra Rare | `$39.00` | `$28.44` | `$28.44` | `-27.1%` |
| `PIKA` | `base1-58` | Pikachu | Base Set | `$8.00` | `$10.56` | `$10.56` | `+32.0%` |

### Critical Upstream Findings (`api.pokemontcg.io`)
Direct queries to `https://api.pokemontcg.io/v2/cards/<id>?select=id,name,tcgplayer` on December 26, 2026 UTC exposed three acute oracle hazards:

1. **72-Day Stale Upstream Timestamps:** Every card that responded (`base1-4` Charizard, `neo1-18` Typhlosion, `base5-4` Dark Charizard) reported `tcgplayer.updatedAt: "2026/10/15"` — **72 days stale** as of December 26, 2026 UTC.
2. **Edition-Bucket Ambiguity & Inverted Garbage Prints (4.34x–6.18x Spreads):**
   - **`neo1-18` (Typhlosion):** `pokemontcg.io` returns `1stEditionHolofoil.market = $699.99` (surfaced by `/api/prices`) alongside `unlimitedHolofoil.market = $161.15` (**4.34x spread**), while the UI labels the market simply `Typhlosion · Neo Genesis · Holo`.
   - **`base5-4` (Dark Charizard):** `pokemontcg.io` returns an **inverted 6.18x outlier** (`1stEditionHolofoil.market = $62.35` vs. `unlimitedHolofoil.market = $385.44`). Because `/api/prices` blindly selects the `1stEditionHolofoil` key without sanity bounds, `DKZ` is quoted at **`$62.35`** (**-86.0%** below its `$444` seed and 84% below the unlimited holo market price).
3. **Upstream 500/502 Errors & Timeouts:** Direct queries to `api.pokemontcg.io` repeatedly returned HTTP `500` (`swsh7-215`), HTTP `502` (`base3-5`, `sv3pt5-199`), and empty timeouts. Because `feed.js` sets `this.mode = 'live'` whenever `got >= 1`, missing cards silently remain stuck on their hardcoded `baseSpot` seeds while the UI reports a live feed.

---

## 5. On-Chain Settlement & Wallet Security Assessment

- **Settlement Status:** Both `pokemarkets.org/js/onchain-config.js` and `pokeperps.org/js/onchain-config.js` set `programId: ''` and `vault: ''`, causing `SETTLES` to evaluate to `false`. Every trade attempt executes `openPosition()`, which throws `NOT_LIVE`.
- **Wallet Safety (`js/wallet.js`):** Inspected in full on both domains (`9,130 B` on `pokemarkets.org`, `10,017 B` on `pokeperps.org`). The code implements standard Solana wallet adapter detection and connection (`connect`, `signAndSendTransaction` helper stubs unused while `SETTLES === false`). **No wallet-drainer behavior, obfuscated payload, or unauthorized transfer instruction was found** in the snapshot. However, because these are mutable static web apps hosted on Vercel, users should always verify code and on-chain program IDs before signing any future transaction if settlement is ever turned on.

---

## 6. Cryptographic Snapshot Hashes (SHA-256)

Captured December 25–26, 2026 UTC for audit reproducibility (full upstream files are not mirrored in this repository):

| Asset | Bytes | SHA-256 |
| --- | ---: | --- |
| `pokemarkets.org/` (`index.html`) | 42,208 | `89a42915f51f34de5d1a19ff3a1f6d019c7f19ef6c71c677b1a62faafc672518` |
| `pokemarkets.org/pool.html` | 15,518 | `099bb16592baa7311ba96b4d7d66dfe6ce5a20bb4f96cc94d192a2b8b147dd42` |
| `pokemarkets.org/js/app.js` | 19,479 | `3b97f45f8c3f7846960135ebc4b4e4019201176ad3d1c1d8f1e05febfa693b8c` |
| `pokemarkets.org/js/config.js` | 7,005 | `87e8f607748faf76d281d73a8490ba717c1b9bf02fef26534818f047d29ba9be` |
| `pokemarkets.org/js/feed.js` | 4,090 | `b67bf76f4b079d4b99f301ff06bdbf180d62d12a793fb534815de60ddb5985df` |
| `pokemarkets.org/js/chart.js` | 13,239 | `c6e382e4cffa363a600a57c7068a1889188d52491ee1ab57c41ac7c9d73c113d` |
| `pokemarkets.org/js/onchain-config.js` | 1,746 | `d7184e305135d78ccd290fea4bf477b6abda0d9141979f490242132fac26b785` |
| `pokemarkets.org/js/trade.js` | 2,821 | `f3855f90ec41ca87c561031eea8dc028a1cb5f94c0af5f2d81a39c530ca6506a` |
| `pokemarkets.org/js/wallet.js` | 9,130 | `19145074f9b535d789d8e0aac0ab0ce7a1babb0be555c2d82212e5b5e0a466b1` |
| `pokeperps.org/` (`index.html`) | 34,269 | `c88cf5c056a48103857addd5b0d525d52d7b6a42f5dfc9bc17c5d04ca1ccc666` |
| `pokeperps.org/js/app.js` | 19,566 | `9038b820963d1a47526ae9a8cb0ce2c42839bc017306a2c582612135dc05988b` |
| `pokeperps.org/js/config.js` | 7,203 | `ea554eecd54f0e44ed20a2c196a64a2bf34a285ec176f74fc178ed96be32944b` |
| `pokeperps.org/js/feed.js` | 4,090 | `b67bf76f4b079d4b99f301ff06bdbf180d62d12a793fb534815de60ddb5985df` |
| `pokeperps.org/js/chart.js` | 13,235 | `a2c3f0274af66eecbbd8426eab320ee897dee6e620a63d8f3a40cfd232af8830` |
| `pokeperps.org/js/onchain-config.js` | 2,674 | `30f25e4730c8cef7a68667b87d64f3e492e77afd61c7162ec75006eb1ad3e61f` |
| `pokeperps.org/js/trade.js` | 3,532 | `5a03260f86bffde943ece93ec885a2e90261bf8ee33153b8da1c83d31811eb55` |
| `pokeperps.org/js/wallet.js` | 10,017 | `26ea6061b12959a7d8437a69385648f996a642791622cace7e68c095b793e29b` |

---

## 7. Independent Verification

Anyone can re-run these checks live at any time using [`scripts/verify_live.py`](../scripts/verify_live.py):

```bash
python3 scripts/verify_live.py --check-upstream
```
