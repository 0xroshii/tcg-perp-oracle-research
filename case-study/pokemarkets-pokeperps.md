# Case Study: Oracle & Frontend Review of `pokemarkets.org` and `pokeperps.org`

- **Inspection window:** December 25–26, 2026 UTC
- **Sites:** `https://www.pokemarkets.org` (`@pokemarketsfun_`) and `https://www.pokeperps.org` (`@TryPokePerps`)
- **Method:** Read-only HTTP inspection of served HTML and JavaScript, `/api/prices` responses, cache headers, and `api.pokemontcg.io` responses. No wallet was connected, no private infrastructure was accessed, and no exploits were attempted. UI behavior is described from the served code.

Line numbers refer to the files hashed in [section 7](#7-snapshot-hashes-sha-256).

---

## 1. Summary

The two sites deploy nearly the same static frontend on Vercel, including a byte-for-byte identical `js/feed.js`. Each presents a Solana USDC perpetuals exchange for 24 Pokemon cards with up to 10x leverage.

1. **The landing page contradicts itself about the oracle.** The `#oracle` section describes four weighted graded-card sources published on-chain every block. The markets section of the same page says prices come from TCGplayer via `pokemontcg.io`. The code matches the second description.
2. **The upstream data was frozen.** For all 24 of 24 cards, `tcgplayer.updatedAt` was 72 days old (`2026/10/15`, as of December 26, 2026 UTC).
3. **Edition is mislabeled for nine markets.** Every card with both editions upstream is quoted at the 1st Edition price, while the UI says only "Holo".
4. **Chart history, volume, funding, and long/short figures are generated in the browser.** The sites disclose this for candles only.
5. **Nothing settles on-chain.** `pokeperps.org` says so clearly. `pokemarkets.org` instead shows messages that suggest a temporary liquidity shortage.
6. **The sites contain two conflicting liquidation formulas.** At 10x they give 9.2% and 2.0%.

---

## 2. Claims vs. Implementation

### What the sites already disclose

Both sites carry two labels that describe the feed more accurately than their `#oracle` section does:

| Text | Location |
| --- | --- |
| `index = live TCGplayer market price · via pokemontcg.io` | `pokemarkets.org` `index.html:598`; `pokeperps.org` `index.html:437` |
| `● live TCGplayer feed · candles modeled from spot` | `pokemarkets.org` `js/app.js:368`; `pokeperps.org` `js/app.js:369` |

So the single-source feed and the modeled candles are not hidden. Two problems remain:

- **The same page makes incompatible claims.** The `#oracle` section (`pokemarkets.org` `index.html:715–720`; `pokeperps.org` `index.html:554–559`) says the index "aggregates completed graded-card sales across major marketplaces and auction houses, volume-weights them, strips outliers, and publishes a fresh mark on-chain every block." A single ungraded TCGplayer price is none of those things.
- **The candle label is incomplete.** "Candles modeled from spot" does not mention that volume bars, funding rates, and the long/short split are synthetic too.

### Comparison

| Component | Claimed | Found |
| --- | --- | --- |
| **Oracle sources** | Marketplace sales (45%, 12s lag), auction settlements (30%, 60s lag), grading pop-report deltas (15%, hourly), dealer bid/ask survey (10%, hourly) | `/api/prices` reports one source, `"source":"pokemontcg"`. None of the four claimed feeds appears in the client code or API response |
| **Grade** | "Every market tracks a live index built from real graded-card sales" | Raw (ungraded) TCGplayer prices. A comment in `config.js` says "prices are raw TCG market, so never a fabricated PSA grade" |
| **Freshness** | "publishes a fresh mark on-chain every block" | `tcgplayer.updatedAt` was 72 days old. `feed.js` polls `/api/prices` every 60 seconds, and its comments say prices update "~daily" |
| **Candles** | "candles modeled from spot" | `synthCandles()` (`chart.js:33–52`) generates a random walk back from the current price: 80 candles on 5m and 15m, 90 on 1H, 4H, and 1D |
| **Volume** | Shown as chart bars, with no synthetic label | `Math.round(1e5 * (0.5 + Math.random()) * (spot / 100))` (`chart.js:48`). This gives 400K–1.2M per candle at ZARD's $800 seed. That range is a chart artifact, not a claim on the landing page |
| **Funding and long/short** | "When longs crowd a card, they pay shorts" | Both are derived from the simulated price change, not from positions. See below |
| **Settlement** | USDC margin, with a pool that is "the counterparty to every card perp". `pokemarkets.org` also says "settles on Solana" (`index.html:582`) | `programId` and `vault` are empty strings, so `SETTLES` is `false` |

**Long/short split:** The `LONG 58%` / `SHORT 42%` text is static placeholder HTML that `app.js` replaces on load. The live value is `50 + s.funding * 4000` (`pokemarkets.org` `app.js:342`). `feed.js:66` clamps funding to ±0.0006, so the live display can only range from about 47.6% to 52.4%, despite the wider 28–72 limits in the code.

### Conflicting liquidation formulas

Both sites configure an 8% maintenance margin but calculate liquidation in two ways:

| Location | Formula | Adverse move at 10x | Collateral lost by then |
| --- | --- | ---: | ---: |
| Order panel, shown before a trade (`app.js:224`, both sites) | `(1 / lev) * (1 - BRAND.mmr)` | **9.2%** | 92% |
| `liqPriceOf()`, for an open position (`trade.js:69–74` on `pokemarkets.org`, `83–88` on `pokeperps.org`) | `(pos.collateral - pos.sizeUsd * mm) / pos.sizeUsd` | **2.0%** | 20% |

The second is the standard convention, with maintenance margin charged on notional. It is dormant because no position can exist while `SETTLES` is `false`. If settlement launched with this code unchanged, a trader could see a liquidation price 9.2% away before opening and 2.0% away afterward. Which formula an eventual on-chain program would use is unknown.

---

## 3. Settlement: Two Sites, Two Messages

Both sites have an empty `programId` and `vault` for the active network (`mainnet`). `openPosition()` always throws, and `poolStats()` and `capacity()` return zeros, so both show $0 open interest and $0 maximum size. The user-facing explanation differs:

| Action | `pokeperps.org` | `pokemarkets.org` |
| --- | --- | --- |
| **Trade button** | `Trading opens at launch` (`app.js:251`) | `Connect wallet to trade`, then a normal Long/Short button once connected (`app.js:250–254`) |
| **Placing an order with a wallet connected** | `Trading goes live when the PokePerps program is deployed to Solana. The engine is built and tested; the deploy is the only step left.` (`trade.js:17–19`) | `The pool has no free liquidity for this size right now. Try again shortly.` (`trade.js:5`) |
| **Pool deposit button** | Disabled: `Pool opens at launch` (`pool.js:64–68`) | Enabled once connected: `Deposit USDC` (`pool.js:55–56`) |
| **Attempting a deposit** | Not possible (button disabled) | `The vault is not accepting deposits right now. Try again shortly.` (`pool.js:62`) |
| **Pool status** | `Solana · vault not deployed yet` (`pool.js:86`) | `Solana · USDC vault` (`pool.js:70`) |

`pokeperps.org` also explains in its config comments that deployment needs about 2.81 SOL of rent "and that has not been paid yet" (`onchain-config.js:8–12`).

On `pokemarkets.org`, "right now" and "try again shortly" suggest a passing shortage. In the served code, no order size and no amount of waiting would succeed, because there is no program to call. We make no claim about why the wording was chosen.

---

## 4. The `ZARD-PERP` Vertical Candle

A [December 25, 2026 post on X](https://x.com/Tortugo/status/2136547438353920425) shared a screenshot of `ZARD-PERP` with one vertical candle from about `$800` to `$909.09`, and joked that others were watching the poster's moves. The link resolved when checked on December 26, 2026 UTC, but social posts can be deleted or go unindexed.

The screenshot is **consistent with** the page's own startup behavior:

1. **Seed:** `config.js` sets ZARD to `baseSpot: 800`.
2. **History:** On load, `synthCandles()` builds candles that end at $800. The default 15m view has 80.
3. **API quote:** If `/api/prices` responds successfully, `feed._poll()` sets the target price (`s.anchor`) to $954.65. It does not rebuild the history.
4. **Drift:** Every 1.5 seconds, `feed._walk()` adds random noise plus a 2% pull toward the target (`feed.js:59–61`):
   ```js
   const sigma = m.iv * 0.0016;
   const revert = (s.anchor - s.price) / s.anchor * 0.02;
   s.price = Math.max(0.01, s.price * (1 + sigma * gauss() + revert));
   ```
   `chart.setLast()` applies each new price to the last candle only (`chart.js:210–217`).

We simulated this walk 20,000 times. The price reached $909.09 after a median of about **100 seconds**, and came within 1% of $954.65 after a median of about **3.5 minutes**. The path is random and not strictly upward: about 17% of ticks were down over the full climb.

**Conditions:** `/api/prices` must respond successfully with a ZARD quote, and ZARD must stay selected from page load. ZARD is the default market. Selecting it again later, or changing timeframe, rebuilds the history around the current price. A different timing or a new candle interval would also change the picture.

No order is needed to produce this candle, and none could have been filled. We cannot prove how that particular screenshot was made.

---

## 5. All 24 Markets: Seed vs. Live Quote

Captured **2026-12-26 01:19 UTC** from `GET /api/prices?ids=<all 24 card IDs>`. The delta compares each site's hardcoded seed with its live quote. It does not measure a price move over time.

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

### Missing quotes and caching

- **`pokemarkets.org` returned a varying number of quotes.** It returned 21 of 24 in the table above. At 01:53 UTC it returned 18, then 21 a few seconds later with a different set missing (`DKZ`, `SYLV`, `SNOR`). `pokeperps.org` returned 24 of 24 each time.
- **Upstream errors are a plausible cause, not a proven one.** Direct requests to `api.pokemontcg.io` intermittently failed, including HTTP 500 for `swsh7-215` and 502 for `base3-5` and `sv3pt5-199`. We did not match individual errors to individual missing quotes.
- **A missing card is not flagged.** `feed.js` switches to `live` mode when at least one quote arrives. A card with no quote keeps random-walking around its `baseSpot` seed while the page reports a live feed.
- **Both sites are cached by Vercel's CDN.** `pokemarkets.org` sends `s-maxage=600, stale-while-revalidate=3600`, which allows responses up to **70 minutes** old. `pokeperps.org` sends `max-age=0, must-revalidate`, but we still observed `X-Vercel-Cache: HIT` and one `STALE` response with `Age: 2022` (about 34 minutes).

### Upstream staleness

With retries, all **24 of 24** cards returned `tcgplayer.updatedAt: "2026/10/15"` from `api.pokemontcg.io` on December 26, 2026 UTC. The field was 72 days old. Some cards needed several attempts, so a run without retries will show fewer.

<a id="edition-buckets"></a>
### Edition buckets

Nine of the 24 cards have separate 1st Edition and Unlimited prices upstream. In **all nine**, `/api/prices` served the `1stEditionHolofoil` price. The UI label never mentions edition.

| Symbol | Card | UI set label | `1stEditionHolofoil` (served) | `unlimitedHolofoil` | Ratio |
| --- | --- | --- | ---: | ---: | ---: |
| `LUGI` | Lugia (`neo1-9`) | Neo Genesis · Holo | $1,300.00 | $534.65 | 2.43x |
| `GENG` | Gengar (`base3-5`) | Fossil · Holo | $725.00 | $223.38 | 3.25x |
| `TYPH` | Typhlosion (`neo1-18`) | Neo Genesis · Holo | $699.99 | $161.15 | 4.34x |
| `DRGN` | Dragonite (`base3-4`) | Fossil · Holo | $514.87 | $191.21 | 2.69x |
| `SNOR` | Snorlax (`base2-11`) | Jungle · Holo | $369.25 | $156.56 | 2.36x |
| `JOLT` | Jolteon (`base2-4`) | Jungle · Holo | $272.28 | $107.42 | 2.53x |
| `ARTI` | Articuno (`base3-2`) | Fossil · Holo | $200.81 | $72.64 | 2.76x |
| `MOLT` | Moltres (`base3-12`) | Fossil · Holo | $196.62 | $70.46 | 2.79x |
| `DKZ` | Dark Charizard (`base5-4`) | Team Rocket · Holo | $62.35 | $385.44 | **6.18x (inverted)** |

Dark Charizard is the outlier: its 1st Edition price is 83.8% *below* Unlimited. That suggests a bad or outdated data point, and `/api/prices` served it without any visible sanity check. The other 15 cards have a single price bucket.

These are gaps between prices available at the same moment. We did not observe a market switch from one bucket to the other during a session.

---

## 6. Wallet Code

**No drainer behavior observed in static assets served at snapshot time.**

- `js/wallet.js` finds an installed Solana wallet and connects to it. It defines one signing helper, `signAndSend()`, and **nothing in the served code calls it**.
- We found no obfuscated first-party code and no transaction-building code. The only first-party network requests are to `/api/prices` and `/api/rpc`, plus audio files on `pokeperps.org/promo.html`.
- The chart library identifies itself as TradingView Lightweight Charts v5.2.0 and is the same file on both sites. We hashed it but did not audit its minified contents or compare it with the official release.

This covers only the files listed below. It says nothing about server-side code, the sites' operators, or future versions. Both sites can change at any time, so check any transaction before signing it.

---

## 7. Snapshot Hashes (SHA-256)

Captured December 25–26, 2026 UTC, following redirects (`/pool.html` redirects to `/pool`). Full files are not mirrored here.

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
| `pokemarkets.org/js/pool.js` | 3,114 | `5e7f88b419d24e7f165e9ff7a37db724f8a4ec07c54d8429515e61dbdea0bedf` |
| `pokemarkets.org/js/indicators.js` | 4,367 | `52d59cafdad2acc08a8eb0f42555fc8473a7d5446d4c300282a85b31ddbc17e0` |
| `pokemarkets.org/js/vendor/lightweight-charts.js` | 196,203 | `c0992580867c4912cc9385b3c2728315bcc1a76c7f1087dca908430fccdf31d7` |
| `pokeperps.org/` (`index.html`) | 34,269 | `c88cf5c056a48103857addd5b0d525d52d7b6a42f5dfc9bc17c5d04ca1ccc666` |
| `pokeperps.org/pool.html` | 9,384 | `1d578d8f9bf40a80564ca4fb425e59222876f83746d9bd19a1232f531f3503d8` |
| `pokeperps.org/promo.html` | 47,231 | `a6db9202ebda8ee5c7daf2a1e7719047af822055a275fe861fe19cd6c89b650e` |
| `pokeperps.org/js/app.js` | 19,566 | `9038b820963d1a47526ae9a8cb0ce2c42839bc017306a2c582612135dc05988b` |
| `pokeperps.org/js/config.js` | 7,203 | `ea554eecd54f0e44ed20a2c196a64a2bf34a285ec176f74fc178ed96be32944b` |
| `pokeperps.org/js/feed.js` | 4,090 | `b67bf76f4b079d4b99f301ff06bdbf180d62d12a793fb534815de60ddb5985df` |
| `pokeperps.org/js/chart.js` | 13,235 | `a2c3f0274af66eecbbd8426eab320ee897dee6e620a63d8f3a40cfd232af8830` |
| `pokeperps.org/js/onchain-config.js` | 2,674 | `30f25e4730c8cef7a68667b87d64f3e492e77afd61c7162ec75006eb1ad3e61f` |
| `pokeperps.org/js/trade.js` | 3,532 | `5a03260f86bffde943ece93ec885a2e90261bf8ee33153b8da1c83d31811eb55` |
| `pokeperps.org/js/wallet.js` | 10,017 | `26ea6061b12959a7d8437a69385648f996a642791622cace7e68c095b793e29b` |
| `pokeperps.org/js/pool.js` | 4,053 | `ee3c1f95a6e101287a5ae9b3fd2ec3ac4e7d5b2a0f6701171a32e065c23de105` |
| `pokeperps.org/js/indicators.js` | 4,367 | `52d59cafdad2acc08a8eb0f42555fc8473a7d5446d4c300282a85b31ddbc17e0` |
| `pokeperps.org/js/vendor/lightweight-charts.js` | 196,203 | `c0992580867c4912cc9385b3c2728315bcc1a76c7f1087dca908430fccdf31d7` |

---

## 8. Re-running the Checks

```bash
python3 scripts/verify_live.py --check-upstream
```

[`scripts/verify_live.py`](../scripts/verify_live.py) compares live files with the hashes above and re-checks settlement flags, signing-helper callers, quotes, cache headers, upstream dates, and edition buckets. If a hash has drifted, the quotes and line numbers in this document may no longer match the live site.
