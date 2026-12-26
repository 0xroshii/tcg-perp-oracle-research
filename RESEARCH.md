# Oracle Risk & Market Structure Research: Perpetual Futures on Trading Cards

## 1. Why Collectible Perpetuals Are an Oracle-First Problem

Perpetual futures on major crypto assets (`BTC`, `ETH`, `SOL`) rely on deep, continuous, 24/7 spot and futures venues with sub-second price discovery. Even with billions of dollars in spot liquidity, oracle-priced DeFi protocols have historically suffered tens of millions in losses when low-liquidity or thinly traded tokens were listed on oracle-dependent vaults (e.g., Mango Markets / MNGO, GMX / AVAX zero-price-impact exploits, and various long-tail perp markets).

Physical trading cards (such as Pokemon TCG chase cards) sit at the extreme far end of the illiquidity spectrum:

- **No continuous order book:** Physical cards sell in discrete transactions across fragmented venues (TCGplayer, eBay, PWCC/Fanatics Collect, Goldin, Heritage, Alt, local card shops, private Discord deals).
- **Low print frequency:** A `$500–$2,500` chase card in a specific grade may record only **0 to 10 verified sales per day** — sometimes fewer than 5 per week.
- **Non-fungible condition & grade:** Two copies of the same card ID can differ in value by 5x–100x depending on condition (Damaged / HP / MP / LP / NM), grading company (PSA / BGS / CGC), grade (7 / 8 / 9 / 10 / Black Label), and print variant (1st Edition / Shadowless / Unlimited / Holo / Non-Holo).
- **High physical friction:** Shipping, authentication, grading turnaround (weeks to months), and 10%–15% marketplace fees prevent fast spot-vs-perp arbitrage from keeping prices aligned.

When a protocol tries to bolt a **10x leveraged, GMX-style shared USDC LP vault** onto an off-chain card price feed, the oracle stops being a passive reference price and becomes a **direct ATM against liquidity providers**.

---

## 2. Structural Failure of LP-Vault Perps on Illiquid RWAs

In a **Central Limit Order Book (CLOB)** perpetual exchange:
- Market makers quote bids and asks based on real-time risk, widen spreads during uncertainty, and pull quotes if an external spot venue spikes or an API goes dark.
- The oracle primarily anchors funding rates and liquidation bands, not instant zero-slippage execution.

In a **shared LP-vault (GMX/GLP-style)** perpetual exchange:
- Liquidity providers deposit USDC into a passive pool that takes the opposite side of every trade **at the oracle price** (often with zero or near-zero price impact and a small flat fee such as `6 bps`).
- The LP pool **cannot widen spreads, cannot inspect live eBay/TCGplayer listings, and cannot step out of the way** when its oracle lags reality.

Every weakness in the oracle therefore translates **1-for-1 into direct adverse selection against LPs** (or unfair liquidations against traders).

---

## 3. Five Oracle Attack & Failure Classes

### Attack Class 1: Stale-Oracle Latency Arbitrage (Free Front-Running)
**Mechanism:**
Suppose the perp vault executes opens/closes at an oracle price derived from daily TCGplayer summaries, hourly auction scrapes, or CDN-cached API responses (`s-maxage=600`, `stale-while-revalidate=3600`).

1. An attacker monitors live TCGplayer listings, eBay sold comps, or auction hammer prices directly.
2. A major buyout, influencer pump, or reprint announcement moves real clearing prices by `+10%` to `+25%` **before** the oracle updates.
3. The attacker opens a `10x` long against the LP vault at the stale oracle price, paying only `0.06%` (`6 bps`) open + `0.06%` close = `0.12%` round-trip fees.
4. When the delayed oracle publishes the new price, the attacker closes for a nearly deterministic `+98.8%` to `+248.8%` return on collateral — paid directly out of LP USDC.

**Key property:** The attacker takes almost zero directional risk because the future oracle print is already publicly observable on spot venues before the keeper pushes it on-chain.

---

### Attack Class 2: Thin-Spot Manipulation & Wash-Trading
**Mechanism:**
For an oracle-priced perp with open interest cap `OI`, the attacker's gross profit from moving the index by a fraction `delta` is approximately:

```text
Gross Perp Profit = OI * delta
```

Meanwhile, the cost to move a thin card index on TCGplayer or eBay is bounded by the cost of buying (or wash-trading) `k` listings at price `P`, multiplied by the attacker's net resale loss / marketplace fee haircut `h` (typically `13%–30%` on physical resale, or `~13%` platform fees on wash trades):

```text
Spot Manipulation Cost = k * P * h
```

The attack is strictly profitable whenever:

```text
OI * delta - 2 * f * OI  >  k * P * h
```

Where `f` is the one-way perp taker fee (e.g., `0.0006`).

**Concrete example (modeled in `model/oracle_attack_sim.py`):**
- Card price `P = $954.65` (Base Set Charizard raw).
- Sweeping `k = 5` copies (`$4,773.25` capital) with a `25%` resale/fee haircut costs only **`$1,193.31`** net.
- If that sweep moves the daily/thin market index by `+15%`, an attacker only needs **`$8,019.57` in perp notional (`$801.96` collateral at `10x` leverage)** to break even.
- At **`$100,000` perp OI**, the attacker nets **`$13,686.69`** in pure profit from a `$1,193.31` spot outlay — **1,146.9% ROI on manipulation cost** — drained straight from LPs.

Because TCGplayer market prices rely on recent completed sales without deep orderbook volume, even a small number of coordinated transactions can dominate the daily calculation.

---

### Attack Class 3: Grade, Condition & Edition Fragmentation
**Mechanism:**
A card identifier like `base1-4` or `neo1-18` does **not** uniquely identify a fungible price.

Live inspection of `api.pokemontcg.io` on December 26, 2026 UTC surfaced two stark examples under single card IDs:
- `neo1-18` (Neo Genesis Typhlosion): `1stEditionHolofoil.market = $699.99` vs. `unlimitedHolofoil.market = $161.15` (**4.34x spread**).
- `base5-4` (Team Rocket Dark Charizard): `1stEditionHolofoil.market = $62.35` vs. `unlimitedHolofoil.market = $385.44` (**6.18x inverted spread**, where a stale/bad 1st Edition outlier is priced 84% *below* unlimited — and `/api/prices` blindly surfaces `$62.35`).

Similarly, raw TCGplayer market prices mix ungraded conditions (Near Mint, Lightly Played, Moderately Played, Heavily Played, Damaged) rather than tracking a specific graded slab (`PSA 10`, `PSA 9`). At `10x` leverage with `8%` maintenance margin, an adverse move of just **`9.2%`** wipes out a trader's collateral. An edition-bucket flip or condition-mix jump of `30%–86%` causes **instant, unhedgeable liquidations** and bad debt for the vault.

---

### Attack Class 4: Upstream Reliability, Freezing & Silent Degradation
**Mechanism:**
Production DeFi oracles enforce strict freshness bounds (`max_staleness_seconds`), multi-publisher medianization, and circuit breakers that pause trading when feeds drop.

Relying on a free third-party web API (such as `pokemontcg.io`) introduces three catastrophic failure modes:
1. **Silent freeze:** During our December 25–26, 2026 UTC audit, `api.pokemontcg.io` returned `tcgplayer.updatedAt: "2026/10/15"` (**72 days stale** as of Dec 26 UTC) across `base1-4`, `neo1-18`, and `base5-4` with HTTP `200 OK` and no error flag.
2. **Intermittent 500/502s & dropped symbols:** Direct queries to `api.pokemontcg.io` repeatedly returned HTTP `500`/`502` errors and empty timeouts (e.g., `swsh7-215` HTTP `500`, `base3-5` & `sv3pt5-199` HTTP `502`), causing `pokemarkets.org/api/prices` to silently omit 3 of 24 listed markets.
3. **CDN stale caching:** Serving oracle data behind `Cache-Control: public, s-maxage=600, stale-while-revalidate=3600` can serve responses up to **60 minutes old** on top of upstream staleness.

If a smart contract keeper naively forwards whatever `/api/prices` returns without strict timestamp checks, quorum rules, and staleness circuit breakers, traders can trade against frozen prices indefinitely or get liquidated on single-source garbage ticks.

---

### Attack Class 5: Synthetic UI Telemetry Masking Dead or Stale Oracles
**Mechanism:**
Even before an on-chain vault exists, client-side simulation code can create a dangerous illusion of real market activity:
- Historical candles and `400K–1.2M` volume bars synthesized via `Math.random()`.
- Intraday price ticks generated via a local Box-Muller Gaussian walk around a static daily (or 71-day-old) anchor.
- Funding rates and `LONG % / SHORT %` open-interest bars computed algebraically from the fake random-walk price change rather than real positions.
- A misleading startup jump ("god candle") when a stale hardcoded seed price (`baseSpot`) mean-reverts to a higher cached API price on the rightmost candle.

This misleads users into believing a market has organic order flow, real liquidity, and active price discovery when actual volume and open interest are zero.

---

## 4. What a Survivable Collectible Perp Architecture Requires

Building a real, non-exploitable perpetual market for trading cards is difficult, not impossible — but it requires abandoning the 10x GMX-clone model:

| Dimension | Vulnerable LP-Vault Clone | Survivable Architecture |
| --- | --- | --- |
| **Execution venue** | Passive LP vault executing at oracle price | **Central Limit Order Book (CLOB)** or RFQ where active market makers price real-time risk and widen spreads on news |
| **Asset specification** | Ambiguous raw card ID (`base1-4`) | **Strict fungible spec** (e.g., `PSA 10 Base Set Unlimited Charizard #4` or a multi-card liquid index basket like `WOTC-HOLOS-PSA10`) |
| **Index construction** | Single ungraded API (`pokemontcg.io`) | **Multi-venue signed comps** (eBay completed API, PWCC/Fanatics, Goldin, Alt, CardLadder) with volume weighting, wash-trade filtering, IQR/MAD outlier rejection, and **multi-day TWAP / EMA smoothing** |
| **Freshness & circuit breakers** | HTTP 200 accepted blindly; no staleness check | Strict on-chain `max_staleness`, per-tick max-deviation clamp (`max_step_bps`), minimum comp count per window, and automatic reduce-only mode on feed failure |
| **Leverage & OI caps** | `10x` leverage, uncapped or vault-bounded OI | **Low leverage (`1x–3x`)**, strict per-card OI caps dynamically tied to trailing 30-day verified spot sales volume (`OI_max <= c * SpotVol_30d`) |
| **Funding & settlement** | Instant mark-to-oracle closes | Mark price anchored by orderbook midpoint clamped to index band; funding transfers risk between longs and shorts without draining a passive house pool |
| **Transparency** | Opaque backend proxy, empty `programId` | Verified open-source on-chain program, auditable oracle publisher keys (Pyth/Switchboard/custom attested feeds), verifiable historical comp logs |

> **Index baskets vs. single cards:** A basket index (e.g., top 20 liquid PSA 10 grails or sealed booster box index) dramatically increases daily verified print count and raises manipulation cost by an order of magnitude compared to single-card perps.

---

## 5. User & LP Due-Diligence Checklist

Before connecting a wallet or depositing USDC into any collectible/RWA perp platform, check these six items:

1. **Is the contract deployed and verified?** Inspect the actual program ID / contract address on a block explorer (Solscan, Solana Explorer, Etherscan). Verify non-zero TVL and real open positions on-chain — never trust UI numbers alone.
2. **Where does the on-chain oracle get its price?** Check the on-chain oracle account/publisher. If a protocol cannot point to an on-chain feed with verifiable timestamps and multi-source methodology, assume the price is centrally controlled or stale.
3. **Check the exact grade & edition spec.** Does the contract settle to raw ungraded cards, PSA 9, PSA 10, 1st Edition, or Unlimited? If it is unspecified, you do not know what asset you are trading.
4. **Open browser DevTools (`Network` tab).** Check whether chart candles, volume, and funding come from an actual WebSocket/indexer or are generated client-side in JS.
5. **Compare perp OI against real-world spot depth.** If a single card has `$500k` in perp OI on an LP vault but only `$10k/day` in real spot sales, LPs are sitting ducks for a spot-sweep exploit.
6. **Never treat LP APY as free yield.** On an oracle-lagging LP vault, LPs are short an underpriced option to every arbitrageur with a scraper.
