# TCG & Collectible Perpetual Futures: Oracle Risk Research

> **User & LP Risk Notice:** Oracle-priced liquidity-pool (LP) perpetuals on illiquid collectibles (such as Pokemon TCG cards) carry severe structural risks for both traders and liquidity providers. Before depositing USDC into any collectible perp protocol, verify **what price feed actually settles positions on-chain**, **how fresh it is**, **which card grade/edition it tracks**, and **whether on-chain settlement is live at all**.

This repository explains why perpetual futures on physical trading cards are hard to run on zero-impact, GLP / GMX v1-style LP vaults, models the economics of the resulting oracle attacks, and documents a case study of two live Solana-branded Pokemon card perp frontends (`pokemarkets.org` and `pokeperps.org`) inspected on **December 25–26, 2026 UTC**.

> **The attack economics here are hypothetical.** At snapshot time neither site could settle a trade (`SETTLES = false`), so there was no vault to attack. Their upstream feed was also frozen: `tcgplayer.updatedAt` read `2026/10/15` for all 24 listed cards. A frozen feed gives a latency arbitrageur no predictable next update to trade ahead of. The model describes what this design would face if it went live with a feed that does update.

---

## Key Findings (TL;DR)

### 1. Why Card Perp Oracles Fail on LP Vaults

In a zero-impact shared-vault design with no order book, LPs are passive counterparties at whatever price the oracle publishes. GMX v2 has since added price impact and two-step keeper execution to reduce this exposure. Trading cards strain the simpler design in five ways:

1. **Latency arbitrage:** Card indexes update daily, hourly, or intermittently. Someone who sees real sales before the oracle updates can trade against the vault at the old price. This is low-risk when update timing and direction are predictable. It is not risk-free: the timing and size of the update, OI caps, exit risk, and execution delay all remain uncertain.
2. **Thin-spot manipulation:** High-value cards often trade only a handful of copies per day. If open interest (OI) is large relative to spot depth, buying a few listings can move the index by more than the purchase costs.
3. **Grade and edition fragmentation:** Raw, PSA 9, and PSA 10 copies, and 1st Edition and Unlimited printings, are distinct assets. Illustratively, prices can differ by roughly 3x to 100x. Mixing them can cause sudden repricing.
4. **Upstream fragility and stale caching:** Free community APIs return errors or stop syncing. CDN caching can add more delay without any visible warning.
5. **Synthetic UI data:** Client-side random walks and generated volume and funding figures can make an inactive or stale market look active.

### 2. Live Case Study: `pokemarkets.org` & `pokeperps.org` (Dec 25–26, 2026)

Both domains serve nearly the same client-side codebase. Each advertises up to **10x leverage** on 24 Pokemon cards and describes a 4-source graded-card oracle published on-chain every block.

**Both sites partly disclose the real feed.** Their markets section says `index = live TCGplayer market price · via pokemontcg.io`, and the terminal says `● live TCGplayer feed · candles modeled from spot`. Those labels contradict the `#oracle` section of the same page. "Modeled from spot" also does not say that the volume, funding, and long/short figures are synthetic.

| Claimed on Landing Page | Found in Served Code & Live API |
| --- | --- |
| 4-source graded-card oracle published on-chain every block | One source: `/api/prices`, a proxy to `pokemontcg.io` returning **raw (ungraded)** TCGplayer prices |
| Source lags of 12s, 60s, hourly, and hourly | Upstream `tcgplayer.updatedAt` was **72 days old** (`2026/10/15`, as of Dec 26, 2026 UTC) for **24 of 24** cards. Both sites also serve CDN-cached responses |
| Index "built from real graded-card sales" | No grade or edition is specified. All **9 of 9** cards with both editions upstream are quoted at the `1stEditionHolofoil` price, while the UI says only "Holo" |
| Live terminal with volume, funding, and a long/short split | Historical candles (80 or 90 per timeframe), volume, funding, and the long/short bar are generated in the browser |
| Solana USDC vault settlement | **Not deployed:** `programId` and `vault` are empty, so `SETTLES = false`. Open interest and capacity read as 0 |

**The two sites explain this differently:**

- **`pokeperps.org` says it is not live.** Its trade button reads `Trading opens at launch`, and its pool deposit button is disabled and reads `Pool opens at launch`.
- **`pokemarkets.org` does not.** After a wallet connects it shows normal Long/Short buttons. Placing an order returns `The pool has no free liquidity for this size right now. Try again shortly.` Depositing returns `The vault is not accepting deposits right now. Try again shortly.` Both messages suggest a temporary condition, but there is no deployed vault.

**Wallet code:** No drainer behavior observed in static assets served at snapshot time. This is not a safety guarantee. Either site can change its code at any time.

**Edition mismatch, selected examples** (all nine are in the [case study](case-study/pokemarkets-pokeperps.md#edition-buckets)):

| Card | UI label | `1stEditionHolofoil` (served) | `unlimitedHolofoil` | Ratio |
| --- | --- | ---: | ---: | ---: |
| Lugia (`neo1-9`) | Neo Genesis · Holo | $1,300.00 | $534.65 | 2.43x |
| Gengar (`base3-5`) | Fossil · Holo | $725.00 | $223.38 | 3.25x |
| Typhlosion (`neo1-18`) | Neo Genesis · Holo | $699.99 | $161.15 | 4.34x |
| Dark Charizard (`base5-4`) | Team Rocket · Holo | $62.35 | $385.44 | 6.18x (inverted) |

The case study also shows how a Dec 25, 2026 `ZARD-PERP` screenshot, with a vertical candle from about `$800` to `$909.09`, is consistent with the page starting at a hardcoded `$800` seed and drifting toward the `$954.65` API quote. No trades are needed to produce it.

### 3. What the Model Shows

These are defaults for a hypothetical $100,000 vault with an assumed 80% OI cap ($80,000), 10x leverage, and 6 bps fees per side:

- **Liquidation:** With an 8% maintenance margin on notional, a 10x position is liquidated after a **2.0%** adverse move before fees. The sites' order panel uses a different formula that shows **9.2%**, by which point 92% of collateral is gone.
- **Thin-spot sweep:** *If* buying 5 copies moved the index 15% (an illustrative assumption, not a measurement), the net manipulation cost would be $1,551.31 and break-even OI $10,425.45. At the $80,000 cap, net profit would be $10,352.69. That is **667.4%** on manipulation cost, but **78.8%** on the $13,131.24 of capital deployed.
- **Edition-bucket jump:** The main solvency risk is what the vault owes the winning side. A jump between observed buckets would owe longs **334.4%** of notional on Typhlosion or **518.2%** on Dark Charizard. We did not observe a live mid-session jump.

---

## Repository Contents

- [`RESEARCH.md`](RESEARCH.md): oracle failure modes, historical precedents, LP-vault vs. order-book trade-offs, architecture requirements, and a due-diligence checklist.
- [`case-study/pokemarkets-pokeperps.md`](case-study/pokemarkets-pokeperps.md): evidence from both sites, including exact quotes, the 24-market table, the candle trace, and SHA-256 snapshot hashes.
- [`scripts/verify_live.py`](scripts/verify_live.py): read-only live checks.
- [`model/oracle_attack_sim.py`](model/oracle_attack_sim.py): the economic model behind every modeled number in these documents.

---

## Quickstart

Requires Python 3.9+ (standard library only).

### Run the live checks
```bash
python3 scripts/verify_live.py
# Also query pokemontcg.io for all 24 cards (retries; may take a few minutes):
python3 scripts/verify_live.py --check-upstream
# Machine-readable output:
python3 scripts/verify_live.py --check-upstream --json
```

The script exits `0` when every check completes and `1` if a request fails or a response cannot be parsed. Hash drift and missing quotes are reported but are not failures. Add `--strict-hashes` to exit `3` on drift.

### Run the economic model
```bash
python3 model/oracle_attack_sim.py
# Custom vault size and OI cap:
python3 model/oracle_attack_sim.py --vault-tvl 250000 --max-oi-pct 50
```

---

## Scope & Responsible Research Note

All site findings come from read-only inspection of publicly served web assets and public HTTP endpoints. No private infrastructure was accessed, no wallet was connected, no exploits were executed, and no full proprietary source files are mirrored here.

`verify_live.py` checks these things: static asset hashes against the snapshot, settlement flags for the active network, callers of the wallet signing helper, `/api/prices` quotes and cache headers, and (with `--check-upstream`) upstream dates and edition buckets. It does not check the quoted UI text directly, the candle analysis, the historical precedents, or the model's assumptions. Live sites can change after the snapshot, so a later run may not match what is described here.

## License

MIT — see [`LICENSE`](LICENSE).
