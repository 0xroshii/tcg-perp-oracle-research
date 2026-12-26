# TCG & Collectible Perpetual Futures: Oracle Risk Research

> **User & LP Risk Notice:** Oracle-priced liquidity-pool (LP) perpetuals on illiquid collectibles (such as Pokemon TCG cards) carry severe structural risks for both traders and liquidity providers. Before depositing USDC into any collectible perp protocol, verify **what price feed actually settles positions on-chain**, **how fresh it is**, **which card grade/edition it tracks**, and **whether on-chain settlement is live at all**.

This repository documents why perpetual futures on physical trading cards break under GMX-style oracle-priced LP vaults, models the economics of the resulting oracle attacks, and provides a reproducible forensic case study of two live Solana-branded Pokemon card perp frontends (`pokemarkets.org` and `pokeperps.org`) inspected on **December 25–26, 2026 UTC**.

---

## Key Findings (TL;DR)

### 1. Why Card Perp Oracles Fail on LP Vaults
In a shared-vault perp design (no order book), LPs act as passive counterparties at whatever mark price the oracle publishes. That design breaks down on trading cards for five compounding reasons:

1. **Latency Arbitrage (Risk-Free Front-Running):** Card market indexes update daily, hourly, or intermittently. Anyone observing live TCGplayer/eBay buyouts or auction prints before the oracle updates can open leveraged positions against the LP vault and harvest risk-free profit on the next tick.
2. **Thin-Spot Manipulation:** High-value cards often trade only a handful of copies per day. Whenever perp open interest (OI) exceeds spot market depth, sweeping a few physical listings or wash-trading a venue can move the index enough to drain the perp vault at a profit.
3. **Grade & Edition Fragmentation:** Raw (ungraded) vs. PSA 9 vs. PSA 10 — and 1st Edition vs. Unlimited — are distinct assets with 3x to 100x price spreads. Mixing buckets or failing to lock a single verifiable grade creates arbitrary repricing shocks and instant liquidations.
4. **Upstream Fragility & Stale Caching:** Free community APIs rate-limit, throw HTTP `502` errors, or stop syncing altogether. Combining an unreliable upstream with CDN caching (`stale-while-revalidate`) produces silent stale-mark regimes.
5. **Synthetic UI Masking:** Frontends that run client-side random walks and fabricated volume/funding indicators make an inactive or stale oracle appear liquid and actively traded.

### 2. Live Case Study: `pokemarkets.org` & `pokeperps.org` (Dec 25–26, 2026)
Both domains serve the same client-side codebase advertising up to **10x leverage** on 24 Pokemon cards backed by a 4-source graded-card oracle (45% marketplace sales, 30% auction settlements, 15% grading pop-report deltas, 10% dealer bid/ask surveys) published on-chain every block.

Direct inspection of their served JavaScript and live `/api/prices` endpoints found:

| Claimed on Landing Page | Verified in Served Code & Live API |
| --- | --- |
| 4-source graded-card oracle published every block | Single-source Vercel proxy to `pokemontcg.io` returning **raw (ungraded)** TCGplayer prices |
| 12s–60s live sales latency | Upstream `pokemontcg.io` `tcgplayer.updatedAt` observed at **`2026/10/15`** (**72 days stale** as of Dec 26, 2026 UTC); `pokemarkets.org` also caches responses (`s-maxage=600, stale-while-revalidate=3600`) |
| 24 graded-card markets | No grade specified; `base5-4` (Dark Charizard) returns an inverted `1stEditionHolofoil` bucket (`$62.35`) vs. `unlimitedHolofoil` (`$385.44`, a **6.18x** spread), and `neo1-18` (Typhlosion) has a **4.34x** spread (`$699.99` vs. `$161.15`); `pokemarkets.org` dropped 3 of 24 quotes during testing |
| Live charts, volume (`400K–1.2M`), funding, and `LONG/SHORT` split | All 80 historical candles and volume bars are synthesized locally via `Math.random()` (`synthCandles`); funding and L/S bars are computed from the synthetic move (`50 + s.funding * 4000`) |
| Solana USDC vault settlement | **Not deployed on-chain:** `onchain-config.js` has empty `programId` and `vault` (`SETTLES = false`), `poolStats()` returns `{ tvl: 0, oi: 0 }`, and `openPosition()` throws `NOT_LIVE` |
| Wallet safety | **`wallet.js` inspected cleanly:** standard Solana wallet-connect boilerplate; no drainer or unauthorized transaction signing observed at snapshot time |

It also explains a viral Dec 25, 2026 screenshot of `ZARD-PERP` printing a vertical candle from `~$800` to `$909.09`: `config.js` seeds `ZARD` at `baseSpot: 800`, `chart.js` generates 80 random-walk candles around `$800`, and `feed.js` then pulls `$954.65` from `/api/prices` and walks only the rightmost candle vertically toward `$954.65` in every visitor's browser with zero trades executed.

---

## Repository Contents

- [`RESEARCH.md`](RESEARCH.md) — Full technical breakdown of TCG/RWA perp oracle failure modes, LP-vault vs. orderbook risk dynamics, architecture requirements, and a user due-diligence checklist.
- [`case-study/pokemarkets-pokeperps.md`](case-study/pokemarkets-pokeperps.md) — Evidence-backed forensic teardown of `pokemarkets.org` and `pokeperps.org` with the full 24-market seed-vs-live table, exact mechanism trace, and SHA-256 snapshot hashes.
- [`scripts/verify_live.py`](scripts/verify_live.py) — Zero-dependency Python 3 script to independently reproduce the live API, header, config, and upstream staleness checks.
- [`model/oracle_attack_sim.py`](model/oracle_attack_sim.py) — Zero-dependency Python 3 simulation quantifying latency-arb payouts, thin-spot manipulation break-even OI, and edition-mismatch liquidation shocks against a 10x LP vault.

---

## Quickstart

Requires Python 3.9+ (standard library only, no third-party packages).

### Run the live verification script
```bash
python3 scripts/verify_live.py
# Include upstream pokemontcg.io updatedAt & edition-bucket checks:
python3 scripts/verify_live.py --check-upstream
# Machine-readable JSON output:
python3 scripts/verify_live.py --check-upstream --json
```

### Run the oracle attack economic model
```bash
python3 model/oracle_attack_sim.py
# Custom LP vault TVL ($250k) and max leverage (10x):
python3 model/oracle_attack_sim.py --vault-tvl 250000 --leverage 10
```

---

## Scope & Responsible Research Note

All findings in this repository were obtained exclusively via read-only inspection of publicly served web assets and public HTTP endpoints. No private infrastructure was accessed, no exploits were executed, and no full proprietary source files are mirrored here. All factual claims are timestamped to the inspection window (`2026-12-25` to `2026-12-26 UTC`) and can be independently re-verified with `scripts/verify_live.py`.

## License

MIT — see [`LICENSE`](LICENSE).
