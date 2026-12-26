# Oracle Risk & Market Structure Research: Perpetual Futures on Trading Cards

> Modeled numbers come from [`model/oracle_attack_sim.py`](model/oracle_attack_sim.py) at its defaults: a hypothetical $100,000 vault, an assumed OI cap of 80% of TVL ($80,000), 10x leverage, 6 bps taker fee per side, and 8% maintenance margin. Neither case-study site settled trades at snapshot time.

## 1. Why Collectible Perpetuals Are an Oracle-First Problem

Perpetual futures on major crypto assets (`BTC`, `ETH`, `SOL`) rely on deep, continuous spot and futures venues. Even with liquid crypto assets, derivatives venues have lost money when someone could move, or trade around, a reference price:

| Incident | What happened | Relevance to card perps |
| --- | --- | --- |
| **Mango Markets** (Oct 2022, over $110M) | The CFTC alleged that a trader used two accounts to build large, offsetting `MNGO-PERP` positions, then bought MNGO on the three exchanges feeding the oracle and withdrew assets against the inflated position value. Mango was a cross-margin lending and trading venue, **not** a passive LP vault. ([CFTC 8647-23](https://www.cftc.gov/PressRoom/PressReleases/8647-23)) | Pumping a thin spot market can inflate leveraged perp gains |
| **GMX v1 / AVAX** (Sep 2022, about $565K) | A trader used zero-price-impact execution on GMX while moving AVAX on reference exchanges. AVAX was a comparatively **liquid** asset. ([Cointelegraph](https://cointelegraph.com/news/decentralized-exchange-gmx-suffers-565k-price-manipulation-exploit)) | The closest precedent for a zero-impact LP vault. Cards are far less liquid than AVAX |
| **Hyperliquid / JELLY** (Mar 2025, about $12M–$13.5M peak unrealized loss) | A trader's large short in a thinly traded token passed to the HLP vault through liquidation while the token's spot price was pushed up. Validators delisted the market and settled it at a chosen price. ([Halborn](https://www.halborn.com/blog/post/explained-the-hyperliquid-hack-march-2025), [CoinDesk](https://www.coindesk.com/markets/2025/03/26/hyperliquid-delists-jellyjelly-after-vault-squeezed-in-usd13m-tussle)) | Hyperliquid is an **order-book** venue. Order books reduce thin-spot manipulation risk but do not remove it |

GMX v2 responded to this class of risk with price impact and two-step execution: a user submits a request, and a keeper later executes it with signed prices ([gmx-synthetics](https://github.com/gmx-io/gmx-synthetics)).

Physical trading cards are at the illiquid extreme:

- **No continuous order book:** Cards sell in discrete transactions across TCGplayer, eBay, auction houses, local shops, and private deals.
- **Few sales:** As an illustrative range, an expensive card in one specific grade may record 0 to 10 verified sales per day.
- **Not fungible:** Copies of the same card ID differ by condition, grading company, grade, and printing. As an illustrative range, prices can differ by roughly 3x to 100x.
- **Physical friction:** Shipping, authentication, grading delays, and marketplace fees slow the arbitrage that would normally keep a perp near spot.

When a protocol puts 10x leverage and a passive USDC vault on top of an off-chain card feed, weaknesses in that feed become direct risks to liquidity providers.

---

## 2. Structural Weakness of LP-Vault Perps on Illiquid Assets

On a **central limit order book (CLOB)**:
- Market makers set their own quotes. They can widen spreads or withdraw when a spot venue spikes or an API fails.
- The oracle mainly anchors funding, margin, and liquidation rather than guaranteeing execution at its price.
- Backstop vaults and liquidation engines can still inherit bad positions, as JELLY showed.

In a **zero-impact, GLP / GMX v1-style shared vault**:
- LPs deposit USDC into a pool that takes the other side of every trade **at the oracle price**, for a small flat fee such as `6 bps`.
- The pool cannot widen its spread, check live listings, or decline a trade when its oracle lags.

Not every LP vault works this way. Price impact, dynamic spreads, delayed execution, and OI caps all reduce the exposure. Both case-study sites also advertise a "utilisation borrow fee" for LPs, which this simplified model omits. Borrow fees raise the cost of holding a position, but matter less for a trade held only until the next oracle update.

---

## 3. Five Oracle Attack & Failure Classes

### Attack Class 1: Stale-Oracle Latency Arbitrage

**Mechanism:** Suppose a vault opens and closes positions at an oracle price that updates daily or hourly, or that passes through a CDN cache.

1. A trader watches live listings, completed sales, or auction results directly.
2. Real clearing prices move by 10% to 25% before the oracle updates.
3. The trader opens a 10x position at the old price, paying a 0.12% round-trip fee.
4. If the oracle then publishes the full move, the trader closes for **+98.8%** (10% move) to **+248.8%** (25% move) on collateral, paid by LPs. At the $80,000 OI cap, that costs the vault **7.9%** to **19.9%** of TVL.

**This is low-risk when update timing and direction are predictable, not risk-free.** The update may come late, be smaller than expected, or not arrive. OI caps limit size, the exit may be blocked or delayed, and two-step execution can remove the advantage. A fully frozen feed, like the one in the case study, offers no predictable catch-up.

**The smoothing trade-off:** TWAP/EMA smoothing and per-update step clamps make manipulation harder, but they also make the published price lag further and more predictably. If a vault uses the smoothed price for **execution**, smoothing makes this attack **worse**. Use the smoothed index for mark, liquidation, and funding. Execute against an order book, or against a dynamic spread with price impact.

---

### Attack Class 2: Thin-Spot Manipulation

**Mechanism:** An attacker opens a long, buys enough spot copies to raise the index, then closes the long at the higher price. With starting price `P`, `k` copies bought, index move `delta`, resale haircut `h`, and one-way fee `f`:

```text
Perp profit after fees = OI * (delta - 2f)
Sweep premium          = k * P * delta / 2      (asks climb linearly from P to P * (1 + delta))
Resale loss            = k * P * h              (cards resold at the original price, less the haircut)
Net manipulation cost  = sweep premium + resale loss

Profitable when:  OI * (delta - 2f)  >  k * P * (delta / 2 + h)
Subject to:       OI <= vault TVL * max OI %
```

**Worked example.** The key input is an **illustrative assumption, not a measurement: 5 copies move the index 15%.** We have no data on how many sales it takes to move this card's TCGplayer market price.

- 5 copies at `P = $954.65` have a base value of $4,773.25. Buying into the rising price adds a $357.99 premium, for a spot outlay of **$5,131.24**.
- With a 25% resale haircut ($1,193.31), the net manipulation cost is **$1,551.31**.
- Break-even OI is **$10,425.45**, or $1,042.54 of margin at 10x.

| Perp OI | Net profit | Capital deployed (spot + margin) | ROI on manipulation cost | ROI on total capital |
| ---: | ---: | ---: | ---: | ---: |
| $5,000 | -$807.31 | $5,631.24 | -52.0% | -14.3% |
| $10,000 | -$63.31 | $6,131.24 | -4.1% | -1.0% |
| $25,000 | $2,168.69 | $7,631.24 | 139.8% | 28.4% |
| $50,000 | $5,888.69 | $10,131.24 | 379.6% | 58.1% |
| **$80,000 (vault OI cap)** | **$10,352.69** | **$13,131.24** | **667.4%** | **78.8%** |

ROI on manipulation cost looks dramatic because the attacker expects to recover most of the spot outlay. ROI on total capital is the better measure of what the attack requires. The OI cap bounds the profit, and a tighter per-card cap would bound it further.

TCGplayer describes its Market Price as based on [recent completed sales on its platform](https://help.tcgplayer.com/hc/en-us/articles/213588017). When a card has few recent sales, each one could carry significant weight, but the exact calculation is not public.

---

### Attack Class 3: Grade, Condition & Edition Fragmentation

**Mechanism:** A card ID such as `neo1-18` does not identify one fungible asset. On December 26, 2026 UTC, `api.pokemontcg.io` returned two edition prices for 9 of the 24 cards listed by the case-study sites:

- **Typhlosion (`neo1-18`):** 1st Edition $699.99, Unlimited $161.15 (**4.34x**).
- **Dark Charizard (`base5-4`):** 1st Edition $62.35, Unlimited $385.44 (**6.18x**, inverted). The 1st Edition figure is 83.8% below Unlimited, which suggests a bad or outdated data point. `/api/prices` still served it.

`/api/prices` served the `1stEditionHolofoil` price for all nine. The [case study](case-study/pokemarkets-pokeperps.md#edition-buckets) has the full table. The feed also gives one market price per printing with no condition field, so a consumer cannot tell which condition a price represents.

**Liquidation at 10x with 8% maintenance margin:**

| Convention | Formula | Adverse move to liquidation | Collateral lost by then |
| --- | --- | ---: | ---: |
| **Standard: margin on notional** | `1/lev - mmr` | **2.0%** before fees (1.88% after round-trip fees) | 20% |
| Alternative: case-study order panel | `(1/lev) * (1 - mmr)` | 9.2% | 92% |

Under either convention, every bucket gap above would liquidate the losing side at once.

**What happens to the vault.** There are two separate effects:

- **The losing side** can lose at most its collateral. Any loss beyond that is profit the pool cannot collect. When the pool is the counterparty, that shortfall is not cash it pays out.
- **The winning side** is owed the full move. This is the solvency risk.

| Hypothetical jump | Winning side | Owed, as % of notional | One-sided OI that exhausts a $100,000 vault |
| --- | --- | ---: | ---: |
| Typhlosion, Unlimited to 1st Edition | Longs | **334.4%** | $29,907 |
| Typhlosion, 1st Edition to Unlimited | Shorts | 77.0% | $129,907 (above the $80,000 cap) |
| Dark Charizard, Unlimited to 1st Edition | Shorts | 83.8% | $119,298 (above the $80,000 cap) |
| Dark Charizard, 1st Edition to Unlimited | Longs | **518.2%** | $19,298 |

An 80% OI cap does not protect the vault from upward jumps this large. Payout caps or auto-deleveraging could, but they would leave winning traders partly unpaid.

**What was and was not observed:** The price gaps between buckets are real upstream data. We did **not** observe the feed switch buckets during a session. Differences between the sites' hardcoded seeds and live quotes, such as Dark Charizard's $444 seed against $62.35 live (-86.0%), are frontend artifacts and not evidence of a jump.

---

### Attack Class 4: Upstream Failures, Freezing & Caching

Production oracles usually enforce freshness limits, combine several publishers, and pause trading when data stops. A single free web API provides none of that by default. We observed three problems:

1. **Silent freeze:** With retries, all 24 of 24 cards returned HTTP 200 with `tcgplayer.updatedAt: "2026/10/15"`. That date was 72 days old on December 26, 2026 UTC, and nothing in the response flagged it.
2. **Intermittent errors and missing quotes:** Direct upstream requests sometimes returned HTTP 500 or 502 and then succeeded on retry. Separately, `pokemarkets.org/api/prices` returned between 18 and 21 of 24 quotes, with a changing set of missing cards. Upstream errors are a plausible cause, but we did not prove a one-to-one link.
3. **CDN caching on both sites:** `pokemarkets.org` sends `s-maxage=600, stale-while-revalidate=3600`, which allows a cached response up to **70 minutes** old (600s + 3,600s) on top of upstream staleness. `pokeperps.org` sends `max-age=0, must-revalidate`, yet its responses were also served from Vercel's cache.

A keeper that forwarded these prices without checking timestamps could let positions trade or be liquidated against old data.

---

### Attack Class 5: Synthetic UI Data

Client-side simulation can make a market look active before it exists. The case-study sites generate these in the browser:

- Historical candles and volume bars, using `Math.random()`.
- Price ticks, using a random walk that drifts toward the last API quote.
- Funding rates and long/short percentages, calculated from the simulated price change rather than from positions.
- A startup jump, when a hardcoded seed price drifts toward a different API price inside the newest candle.

A label such as "candles modeled from spot" helps, but it does not tell users that volume, funding, and positioning are also simulated.

---

## 4. What a More Survivable Collectible Perp Would Need

| Dimension | Vulnerable design | More robust design |
| --- | --- | --- |
| **Execution** | Passive vault filling at the oracle price with zero impact | An **order book** or RFQ with active market makers, or a vault with price impact, dynamic spreads, and delayed execution. None of these fully removes thin-spot risk |
| **Asset specification** | Card ID only (`base1-4`) | One exact asset, such as `PSA 10 Base Set Unlimited Charizard #4`, or a basket of liquid cards |
| **Index construction** | One ungraded API | **Architectural target:** signed sales data from several venues, weighted by volume, with wash-trade and outlier filtering |
| **Smoothing** | Smoothed or lagging index used as the execution price | Smoothed index used for mark, liquidation, and funding only. Execution priced separately (see Attack Class 1) |
| **Freshness** | HTTP 200 accepted as valid | On-chain maximum age, a deviation limit, a minimum number of sales, and automatic reduce-only mode |
| **Leverage and OI** | 10x with a vault-wide cap only | Low leverage (1x–3x) and per-card OI caps tied to verified spot volume |
| **Transparency** | Empty `programId`, unexplained backend | Deployed and verified program, known oracle publishers, and public price history |

**Data access is a real obstacle.** eBay's Finding API, including `findCompletedItems`, was [scheduled for decommissioning in February 2025](https://community.ebay.com/t5/Traditional-APIs-Search/Alert-Finding-API-and-Shopping-API-to-be-decommissioned-in-2025/m-p/34517184), and its replacement for sold-item data, Marketplace Insights, is restricted to approved partners. Signed multi-venue sales data is therefore a design goal, not something a team can plug in today.

**Baskets vs. single cards:** An index of many liquid cards has more sales behind it and should cost more to manipulate than a single card. How much more depends on its construction.

---

## 5. User & LP Due-Diligence Checklist

Before connecting a wallet or depositing USDC into a collectible perp platform:

1. **Is the program deployed and verified?** Find the program ID on a block explorer. Check TVL and open positions on-chain rather than in the UI.
2. **Where does the on-chain price come from?** Look for an oracle account with visible timestamps and publishers. If there isn't one, assume the price is centrally controlled or stale.
3. **Which exact asset is it?** Check grade, condition, and edition. If they are not specified, you do not know what you are trading.
4. **How is liquidation calculated?** Compare the order form with the contract. At 10x, the two formulas in Attack Class 3 differ by more than four times.
5. **Is the chart real?** Use the browser's Network tab to see whether candles, volume, and funding come from a server or are generated on the page.
6. **How does OI compare with real sales?** If OI is large relative to daily spot sales, manipulation may be profitable.
7. **What are LPs being paid for?** In a vault with a lagging oracle, LP yield is partly compensation for losing to better-informed traders.
