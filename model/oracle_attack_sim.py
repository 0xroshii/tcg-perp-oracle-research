#!/usr/bin/env python3
"""Illustrative oracle-risk model for LP-vault TCG perpetual futures.

Models a zero-impact, GLP / GMX v1-style shared USDC vault that settles
illiquid collectibles against a slow or ambiguous off-chain price feed:
  1. Stale-oracle latency arbitrage (low-risk when update timing and direction
     are predictable; not risk-free)
  2. Thin-spot sweep economics vs. open interest (OI), bounded by the vault OI cap
  3. Edition-bucket jumps: trader liquidation AND what the vault owes the winners

Every output is hypothetical. Inputs such as "5 copies move the index 15%" are
assumptions, not measurements, and neither case-study site settles trades.

Not modeled: utilization borrow fee, funding, price impact, keeper delay, slippage
on exit, payout caps / auto-deleveraging, and failure of the oracle to update.

Zero third-party dependencies (Python 3.9+ stdlib only).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict, dataclass

WIDTH = 100

# (symbol, card id, 1stEditionHolofoil.market, unlimitedHolofoil.market)
# api.pokemontcg.io, retrieved 2026-12-26 01:52-01:53 UTC (upstream updatedAt 2026/10/15).
DUAL_BUCKETS = [
    ("LUGI", "neo1-9", 1300.00, 534.65),
    ("GENG", "base3-5", 725.00, 223.38),
    ("TYPH", "neo1-18", 699.99, 161.15),
    ("DRGN", "base3-4", 514.87, 191.21),
    ("SNOR", "base2-11", 369.25, 156.56),
    ("JOLT", "base2-4", 272.28, 107.42),
    ("ARTI", "base3-2", 200.81, 72.64),
    ("MOLT", "base3-12", 196.62, 70.46),
    ("DKZ", "base5-4", 62.35, 385.44),
]

# (symbol, card id, hardcoded UI seed, live /api/prices quote)
SEED_VS_LIVE = [
    ("DKZ", "base5-4", 444.00, 62.35),
    ("GENG", "base3-5", 315.00, 725.00),
]


@dataclass
class VaultParams:
    vault_tvl_usd: float = 100_000.0
    max_leverage: float = 10.0
    taker_fee_bps: float = 6.0             # 0.06% per side (matches case-study config)
    maintenance_margin_bps: float = 800.0  # 8.0% (matches case-study config)
    max_oi_share_of_tvl: float = 0.80      # assumption; neither site publishes a cap

    @property
    def max_oi_usd(self) -> float:
        return self.vault_tvl_usd * self.max_oi_share_of_tvl

    @property
    def round_trip_fee_rate(self) -> float:
        return 2.0 * self.taker_fee_bps / 10_000.0


def liquidation_thresholds(params: VaultParams) -> dict:
    """Adverse index move (%) that triggers liquidation at max leverage."""
    init = 1.0 / params.max_leverage
    mmr = params.maintenance_margin_bps / 10_000.0
    notional = init - mmr
    site_panel = init * (1.0 - mmr)
    return {
        # Margin requirement on position notional: the usual perp convention, and
        # what the sites' unused trade.js liqPriceOf() computes.
        "notional_mmr_pct": round(notional * 100.0, 2),
        "notional_mmr_after_round_trip_fees_pct": round((notional - params.round_trip_fee_rate) * 100.0, 2),
        # What the sites' order panel displays (app.js:224).
        "site_order_panel_pct": round(site_panel * 100.0, 2),
        "collateral_lost_at_notional_threshold_pct": round(notional * params.max_leverage * 100.0, 1),
        "collateral_lost_at_site_panel_threshold_pct": round(site_panel * params.max_leverage * 100.0, 1),
    }


def simulate_latency_arb(params: VaultParams, collateral_usd: float, moves_pct: list[float]) -> list[dict]:
    """Trade ahead of a known off-chain move, assuming the oracle does catch up."""
    notional = min(collateral_usd * params.max_leverage, params.max_oi_usd)
    eff_collateral = notional / params.max_leverage
    fees = notional * params.round_trip_fee_rate
    rows = []
    for move_pct in moves_pct:
        net_pnl = notional * move_pct / 100.0 - fees
        rows.append(
            {
                "spot_move_pct": move_pct,
                "collateral_usd": round(eff_collateral, 2),
                "notional_usd": round(notional, 2),
                "fees_usd": round(fees, 2),
                "net_attacker_profit_usd": round(net_pnl, 2),
                "attacker_roi_pct": round(net_pnl / eff_collateral * 100.0, 1),
                "lp_vault_drain_pct": round(net_pnl / params.vault_tvl_usd * 100.0, 2),
            }
        )
    return rows


def simulate_spot_manipulation(
    params: VaultParams,
    card_price_usd: float,
    copies_swept: int,
    resale_haircut_pct: float,
    index_move_pct: float,
    oi_levels_usd: list[float],
) -> dict:
    """Buy listings into a rising ask, then close a pre-opened long at the pumped index.

    Asks are assumed to climb linearly from P to P*(1+delta), so the average fill is
    P*(1+delta/2). Cards are resold at the ORIGINAL price P less the haircut.
    """
    delta = index_move_pct / 100.0
    base_value = card_price_usd * copies_swept
    premium = base_value * delta / 2.0
    spot_outlay = base_value + premium
    resale_loss = base_value * resale_haircut_pct / 100.0
    cost = premium + resale_loss
    edge = delta - params.round_trip_fee_rate
    breakeven = cost / edge if edge > 0 else None
    max_oi = params.max_oi_usd

    # Positions above the cap cannot be opened, so evaluate the cap itself instead.
    levels = sorted({float(oi) for oi in oi_levels_usd if oi < max_oi} | {max_oi})
    scenarios = []
    for oi in levels:
        margin = oi / params.max_leverage
        perp_net = oi * edge
        net_profit = perp_net - cost
        capital = spot_outlay + margin
        scenarios.append(
            {
                "perp_oi_usd": round(oi, 2),
                "is_vault_oi_cap": oi == max_oi,
                "perp_margin_usd": round(margin, 2),
                "perp_net_before_spot_usd": round(perp_net, 2),
                "net_manipulation_cost_usd": round(cost, 2),
                "total_net_profit_usd": round(net_profit, 2),
                "total_capital_deployed_usd": round(capital, 2),
                "roi_on_manipulation_cost_pct": round(net_profit / cost * 100.0, 1) if cost else None,
                "roi_on_total_capital_pct": round(net_profit / capital * 100.0, 1),
                "profitable": net_profit > 0,
            }
        )

    return {
        "index_move_is_illustrative_assumption": True,
        "card_price_usd": card_price_usd,
        "copies_swept": copies_swept,
        "index_move_pct": index_move_pct,
        "resale_haircut_pct": resale_haircut_pct,
        "base_card_value_usd": round(base_value, 2),
        "sweep_acquisition_premium_usd": round(premium, 2),
        "spot_purchase_outlay_usd": round(spot_outlay, 2),
        "resale_loss_usd": round(resale_loss, 2),
        "net_manipulation_cost_usd": round(cost, 2),
        "vault_max_oi_usd": round(max_oi, 2),
        "breakeven_oi_usd": round(breakeven, 2) if breakeven is not None else None,
        "breakeven_margin_usd": round(breakeven / params.max_leverage, 2) if breakeven is not None else None,
        "breakeven_fits_under_oi_cap": breakeven is not None and breakeven <= max_oi,
        "scenarios": scenarios,
    }


def _jump(params: VaultParams, sym: str, card: str, start: float, end: float, label: str) -> dict:
    move = (end - start) / start
    size = abs(move)
    liq = liquidation_thresholds(params)["notional_mmr_pct"]
    uncapped = size * params.max_oi_usd
    return {
        "sym": sym,
        "card": card,
        "label": label,
        "from_price": start,
        "to_price": end,
        "index_move_pct": round(move * 100.0, 1),
        "winning_side": "LONG" if move > 0 else "SHORT",
        "losing_side_liquidated": size * 100.0 >= liq,
        # The loser forfeits at most 100% of collateral; anything beyond that is
        # profit the pool never collects, not cash the pool pays out.
        "loser_loss_pct_of_collateral_uncapped": round(size * params.max_leverage * 100.0, 1),
        # The solvency hazard: what the pool owes the other side.
        "vault_owes_winner_pct_of_notional": round(size * 100.0, 1),
        "winner_notional_that_exhausts_tvl_usd": round(params.vault_tvl_usd / size, 2) if size else None,
        "payout_at_oi_cap_one_sided_usd": round(uncapped, 2),
        "payout_at_oi_cap_pct_of_tvl": round(uncapped / params.vault_tvl_usd * 100.0, 1),
    }


def simulate_bucket_jumps(params: VaultParams) -> dict:
    table = [
        {
            "sym": s,
            "card": c,
            "first_edition_usd": first,
            "unlimited_usd": unl,
            "max_to_min_ratio": round(max(first, unl) / min(first, unl), 2),
            "unlimited_to_first_pct": round((first / unl - 1.0) * 100.0, 1),
            "first_to_unlimited_pct": round((unl / first - 1.0) * 100.0, 1),
        }
        for s, c, first, unl in DUAL_BUCKETS
    ]
    by_sym = {row[0]: row for row in DUAL_BUCKETS}
    jumps = []
    for sym in ("TYPH", "DKZ"):
        _, card, first, unl = by_sym[sym]
        jumps.append(_jump(params, sym, card, unl, first, "Unlimited -> 1st Edition"))
        jumps.append(_jump(params, sym, card, first, unl, "1st Edition -> Unlimited"))
    return {
        "note": "Hypothetical jumps between observed buckets; no live mid-session flip was observed.",
        "dual_bucket_table": table,
        "bucket_jumps": jumps,
        "seed_vs_live_deltas": [
            {
                "sym": s,
                "card": c,
                "ui_seed_usd": seed,
                "live_quote_usd": live,
                "delta_pct": round((live / seed - 1.0) * 100.0, 1),
            }
            for s, c, seed, live in SEED_VS_LIVE
        ],
    }


def print_human(params: VaultParams, liq: dict, lat: list[dict], manip: dict, buckets: dict) -> None:
    lev = f"{params.max_leverage:g}x"
    print("=" * WIDTH)
    print("TCG / COLLECTIBLE PERP ORACLE RISK MODEL (hypothetical zero-impact LP vault)")
    print("=" * WIDTH)
    print(
        f"Vault TVL: ${params.vault_tvl_usd:,.0f} | OI cap: ${params.max_oi_usd:,.0f} "
        f"({params.max_oi_share_of_tvl * 100:g}% of TVL, assumed) | Max leverage: {lev} | "
        f"Taker fee: {params.taker_fee_bps:g} bps/side | MMR: {params.maintenance_margin_bps / 100:g}%"
    )
    print()

    print(f"0) LIQUIDATION THRESHOLD AT {lev}")
    print("-" * WIDTH)
    print(
        f"Notional MMR  (1/lev - mmr):     {liq['notional_mmr_pct']:.2f}% adverse move before fees "
        f"({liq['notional_mmr_after_round_trip_fees_pct']:.2f}% after round-trip fees); "
        f"{liq['collateral_lost_at_notional_threshold_pct']:g}% of collateral lost"
    )
    print(
        f"Site panel    (1/lev)*(1 - mmr): {liq['site_order_panel_pct']:.2f}% adverse move (alternative, app.js:224); "
        f"{liq['collateral_lost_at_site_panel_threshold_pct']:g}% of collateral lost"
    )
    print()

    print("1) STALE-ORACLE LATENCY ARBITRAGE (assumes the oracle later prints the full move)")
    print("-" * WIDTH)
    print(f"{'Spot Move':>10} {'Collateral':>12} {'Notional':>12} {'Fees':>9} {'Net Profit':>12} {'ROI':>9} {'LP Drain':>10}")
    for r in lat:
        print(
            f"{r['spot_move_pct']:>9.1f}% ${r['collateral_usd']:>11,.2f} ${r['notional_usd']:>11,.2f} "
            f"${r['fees_usd']:>8,.2f} ${r['net_attacker_profit_usd']:>11,.2f} "
            f"{r['attacker_roi_pct']:>8.1f}% {r['lp_vault_drain_pct']:>9.2f}%"
        )
    print()

    print("2) THIN-SPOT SWEEP ECONOMICS")
    print("-" * WIDTH)
    print(
        f"ILLUSTRATIVE ASSUMPTION (not measured): {manip['copies_swept']} copies at "
        f"${manip['card_price_usd']:,.2f} move the index +{manip['index_move_pct']:g}%"
    )
    print(
        f"Spot outlay: ${manip['spot_purchase_outlay_usd']:,.2f} = ${manip['base_card_value_usd']:,.2f} base + "
        f"${manip['sweep_acquisition_premium_usd']:,.2f} sweep premium"
    )
    print(
        f"Net manipulation cost: ${manip['net_manipulation_cost_usd']:,.2f} = premium + "
        f"${manip['resale_loss_usd']:,.2f} resale loss ({manip['resale_haircut_pct']:g}%)"
    )
    if manip["breakeven_oi_usd"] is None:
        print("Break-even OI: none (fees exceed the index move)")
    else:
        fits = "under" if manip["breakeven_fits_under_oi_cap"] else "ABOVE, so not executable at,"
        print(
            f"Break-even OI: ${manip['breakeven_oi_usd']:,.2f} (${manip['breakeven_margin_usd']:,.2f} margin at {lev}); "
            f"{fits} the ${manip['vault_max_oi_usd']:,.0f} OI cap"
        )
    print()
    print(f"{'Perp OI':>12} {'Margin':>10} {'Perp Net':>12} {'Manip Cost':>11} {'Net Profit':>12} {'Capital':>12} {'ROI/Cost':>10} {'ROI/Capital':>12}")
    for s in manip["scenarios"]:
        roi_cost = "n/a" if s["roi_on_manipulation_cost_pct"] is None else f"{s['roi_on_manipulation_cost_pct']:.1f}%"
        print(
            f"${s['perp_oi_usd']:>11,.0f} ${s['perp_margin_usd']:>9,.0f} ${s['perp_net_before_spot_usd']:>11,.2f} "
            f"${s['net_manipulation_cost_usd']:>10,.2f} ${s['total_net_profit_usd']:>11,.2f} "
            f"${s['total_capital_deployed_usd']:>11,.2f} {roi_cost:>10} {s['roi_on_total_capital_pct']:>11.1f}%"
            + ("  <- OI cap" if s["is_vault_oi_cap"] else "")
        )
    print()

    print("3) EDITION-BUCKET JUMPS")
    print("-" * WIDTH)
    print("Observed buckets under one card ID (hypothetical jumps; no live mid-session flip was observed):")
    print(f"{'SYM':<6} {'CARD':<10} {'1st Ed':>11} {'Unlimited':>11} {'Ratio':>7} {'Unl->1st':>10} {'1st->Unl':>10}")
    for t in buckets["dual_bucket_table"]:
        print(
            f"{t['sym']:<6} {t['card']:<10} ${t['first_edition_usd']:>10,.2f} ${t['unlimited_usd']:>10,.2f} "
            f"{t['max_to_min_ratio']:>6.2f}x {t['unlimited_to_first_pct']:>+9.1f}% {t['first_to_unlimited_pct']:>+9.1f}%"
        )
    print()
    print("Vault exposure: the losing side forfeits at most its collateral; the WINNING side is owed the full move.")
    for j in buckets["bucket_jumps"]:
        print(f"  * {j['sym']} {j['label']}: ${j['from_price']:,.2f} -> ${j['to_price']:,.2f} ({j['index_move_pct']:+.1f}%)")
        print(
            f"    Vault owes {j['winning_side']}s {j['vault_owes_winner_pct_of_notional']:.1f}% of notional | "
            f"${j['winner_notional_that_exhausts_tvl_usd']:,.0f} one-sided OI exhausts TVL | "
            f"at OI cap: ${j['payout_at_oi_cap_one_sided_usd']:,.0f} ({j['payout_at_oi_cap_pct_of_tvl']:.0f}% of TVL)"
        )
    print()
    print("UI seed vs. live quote (a frontend artifact, NOT an oracle bucket jump):")
    for d in buckets["seed_vs_live_deltas"]:
        print(f"  * {d['sym']}: ${d['ui_seed_usd']:,.2f} seed -> ${d['live_quote_usd']:,.2f} live ({d['delta_pct']:+.1f}%)")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(description="Illustrative oracle-risk economics for LP-vault TCG perps.")
    parser.add_argument("--vault-tvl", type=float, default=100_000.0, help="LP vault TVL in USD (default: 100000).")
    parser.add_argument("--max-oi-pct", type=float, default=80.0, help="Vault OI cap as %% of TVL; assumed (default: 80).")
    parser.add_argument("--leverage", type=float, default=10.0, help="Max perp leverage (default: 10).")
    parser.add_argument("--taker-fee-bps", type=float, default=6.0, help="One-way taker fee in bps (default: 6).")
    parser.add_argument("--mmr-bps", type=float, default=800.0, help="Maintenance margin in bps of notional (default: 800).")
    parser.add_argument("--card-price", type=float, default=954.65, help="Card price for the sweep model (default: 954.65).")
    parser.add_argument("--copies", type=int, default=5, help="Copies swept (default: 5).")
    parser.add_argument("--haircut-pct", type=float, default=25.0, help="Resale/fee haircut %% on swept cards (default: 25).")
    parser.add_argument("--impact-pct", type=float, default=15.0, help="ASSUMED index move %% caused by the sweep (default: 15).")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Output JSON instead of formatted tables.")
    args = parser.parse_args()

    for flag, value in vars(args).items():
        if isinstance(value, float) and not math.isfinite(value):
            parser.error(f"--{flag.replace('_', '-')} must be a finite number")
    for flag in ("vault_tvl", "max_oi_pct", "leverage", "card_price", "copies", "impact_pct"):
        if getattr(args, flag) <= 0:
            parser.error(f"--{flag.replace('_', '-')} must be greater than 0")
    for flag in ("taker_fee_bps", "mmr_bps", "haircut_pct"):
        if getattr(args, flag) < 0:
            parser.error(f"--{flag.replace('_', '-')} must not be negative")
    if 1.0 / args.leverage <= args.mmr_bps / 10_000.0:
        parser.error("initial margin (1/leverage) must exceed maintenance margin, or positions are liquidatable at open")

    params = VaultParams(
        vault_tvl_usd=args.vault_tvl,
        max_leverage=args.leverage,
        taker_fee_bps=args.taker_fee_bps,
        maintenance_margin_bps=args.mmr_bps,
        max_oi_share_of_tvl=args.max_oi_pct / 100.0,
    )
    liq = liquidation_thresholds(params)
    lat = simulate_latency_arb(
        params, collateral_usd=params.max_oi_usd / params.max_leverage, moves_pct=[3.0, 5.0, 10.0, 15.0, 20.0, 25.0]
    )
    manip = simulate_spot_manipulation(
        params,
        card_price_usd=args.card_price,
        copies_swept=args.copies,
        resale_haircut_pct=args.haircut_pct,
        index_move_pct=args.impact_pct,
        oi_levels_usd=[5_000, 10_000, 25_000, 50_000, 100_000, 250_000],
    )
    buckets = simulate_bucket_jumps(params)

    if args.as_json:
        payload = {
            "params": {**asdict(params), "max_oi_usd": params.max_oi_usd},
            "liquidation_thresholds": liq,
            "latency_arb": lat,
            "spot_manipulation": manip,
            "bucket_jumps": buckets,
        }
        print(json.dumps(payload, indent=2, allow_nan=False))
    else:
        print_human(params, liq, lat, manip, buckets)
    return 0


if __name__ == "__main__":
    sys.exit(main())
