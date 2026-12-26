#!/usr/bin/env python3
"""Quantitative oracle-risk simulation for LP-vault TCG perpetual futures.

Models three structural vulnerabilities of GMX/GLP-style shared USDC LP vaults
settling illiquid collectible cards against slow or ambiguous off-chain price feeds:
  1. Stale-oracle latency arbitrage (risk-free front-running of delayed updates)
  2. Thin-spot sweep / wash-trade manipulation ROI vs. perp open interest (OI)
  3. Edition / grade bucket mismatch liquidation shocks

Zero third-party dependencies (Python 3.9+ stdlib only).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass


@dataclass
class VaultParams:
    vault_tvl_usd: float = 100_000.0
    max_leverage: float = 10.0
    taker_fee_bps: float = 6.0          # 0.06% per side (open + close = 0.12%)
    maintenance_margin_bps: float = 800.0  # 8.0% MMR (matches case-study config)
    max_oi_share_of_tvl: float = 0.80   # max vault utilization cap


def simulate_latency_arb(params: VaultParams, collateral_usd: float, moves_pct: list[float]) -> list[dict]:
    """Simulate front-running a known off-chain spot move before the oracle ticks."""
    notional = min(collateral_usd * params.max_leverage, params.vault_tvl_usd * params.max_oi_share_of_tvl)
    eff_collateral = notional / params.max_leverage
    round_trip_fee = notional * (2.0 * params.taker_fee_bps / 10_000.0)

    rows = []
    for move_pct in moves_pct:
        gross_pnl = notional * (move_pct / 100.0)
        net_pnl = gross_pnl - round_trip_fee
        roi_on_collateral_pct = (net_pnl / eff_collateral) * 100.0
        vault_drain_pct = (net_pnl / params.vault_tvl_usd) * 100.0
        rows.append(
            {
                "spot_move_pct": move_pct,
                "collateral_usd": round(eff_collateral, 2),
                "notional_usd": round(notional, 2),
                "fees_usd": round(round_trip_fee, 2),
                "net_attacker_profit_usd": round(net_pnl, 2),
                "attacker_roi_pct": round(roi_on_collateral_pct, 1),
                "lp_vault_drain_pct": round(vault_drain_pct, 2),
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
    """Simulate sweeping physical/wash listings to pump a thin card index."""
    spot_capital_usd = card_price_usd * copies_swept
    manipulation_cost_usd = spot_capital_usd * (resale_haircut_pct / 100.0)
    fee_rate_rt = 2.0 * params.taker_fee_bps / 10_000.0
    net_edge_rate = (index_move_pct / 100.0) - fee_rate_rt
    breakeven_oi_usd = manipulation_cost_usd / net_edge_rate if net_edge_rate > 0 else float("inf")
    breakeven_collateral_usd = breakeven_oi_usd / params.max_leverage

    scenarios = []
    for oi in oi_levels_usd:
        perp_gross = oi * (index_move_pct / 100.0)
        perp_fees = oi * fee_rate_rt
        net_profit = perp_gross - perp_fees - manipulation_cost_usd
        roi_on_cost = (net_profit / manipulation_cost_usd) * 100.0 if manipulation_cost_usd else 0.0
        scenarios.append(
            {
                "perp_oi_usd": round(oi, 2),
                "required_perp_collateral_usd": round(oi / params.max_leverage, 2),
                "perp_net_before_spot_usd": round(perp_gross - perp_fees, 2),
                "spot_cost_usd": round(manipulation_cost_usd, 2),
                "total_net_profit_usd": round(net_profit, 2),
                "roi_on_manipulation_cost_pct": round(roi_on_cost, 1),
                "profitable": net_profit > 0,
            }
        )

    return {
        "card_price_usd": card_price_usd,
        "copies_swept": copies_swept,
        "spot_capital_usd": round(spot_capital_usd, 2),
        "resale_haircut_pct": resale_haircut_pct,
        "manipulation_cost_usd": round(manipulation_cost_usd, 2),
        "index_move_pct": index_move_pct,
        "breakeven_oi_usd": round(breakeven_oi_usd, 2),
        "breakeven_collateral_usd": round(breakeven_collateral_usd, 2),
        "scenarios": scenarios,
    }


def simulate_bucket_mismatch(params: VaultParams) -> list[dict]:
    """Compute liquidation buffer and bad debt under observed edition/variant price jumps."""
    mmr = params.maintenance_margin_bps / 10_000.0
    liq_move_pct = (1.0 / params.max_leverage) * (1.0 - mmr) * 100.0
    cases = [
        {
            "label": "neo1-18 Typhlosion (Unlimited -> 1st Ed Holo)",
            "entry_price": 161.15,
            "shock_price": 699.99,
            "side": "SHORT",
        },
        {
            "label": "neo1-18 Typhlosion (1st Ed -> Unlimited Holo)",
            "entry_price": 699.99,
            "shock_price": 161.15,
            "side": "LONG",
        },
        {
            "label": "base5-4 Dark Charizard (Seed $444 -> Live $62.35)",
            "entry_price": 444.00,
            "shock_price": 62.35,
            "side": "LONG",
        },
        {
            "label": "base3-5 Gengar (Seed $315 -> Live $725.00)",
            "entry_price": 315.00,
            "shock_price": 725.00,
            "side": "SHORT",
        },
    ]

    results = []
    for c in cases:
        adverse_move_pct = abs(c["shock_price"] - c["entry_price"]) / c["entry_price"] * 100.0
        # Loss as % of initial collateral on a position at max_leverage
        loss_pct_of_collateral = adverse_move_pct * params.max_leverage
        bad_debt_pct_of_collateral = max(0.0, loss_pct_of_collateral - 100.0)
        results.append(
            {
                "case": c["label"],
                "side": c["side"],
                "entry_price": c["entry_price"],
                "shock_price": c["shock_price"],
                "adverse_move_pct": round(adverse_move_pct, 1),
                "liq_threshold_pct": round(liq_move_pct, 2),
                "instant_liquidation": adverse_move_pct >= liq_move_pct,
                "loss_pct_of_collateral": round(loss_pct_of_collateral, 1),
                "vault_bad_debt_pct_of_collateral": round(bad_debt_pct_of_collateral, 1),
            }
        )
    return results


def print_human(params: VaultParams, lat: list[dict], manip: dict, mismatch: list[dict]) -> None:
    print("=" * 82)
    print("TCG / COLLECTIBLE PERP ORACLE ATTACK ECONOMIC MODEL")
    print("=" * 82)
    print(
        f"Vault TVL: ${params.vault_tvl_usd:,.0f} | Max Leverage: {params.max_leverage:g}x | "
        f"Taker Fee: {params.taker_fee_bps:g} bps/side | MMR: {params.maintenance_margin_bps/100:g}%"
    )
    print()

    print("1) STALE-ORACLE LATENCY ARBITRAGE (front-running delayed oracle tick)")
    print("-" * 82)
    print(f"{'Spot Move':>10} {'Collateral':>12} {'Notional':>12} {'Fees':>9} {'Net Profit':>12} {'ROI':>9} {'LP Drain':>10}")
    for r in lat:
        print(
            f"{r['spot_move_pct']:>9.1f}% ${r['collateral_usd']:>11,.2f} ${r['notional_usd']:>11,.2f} "
            f"${r['fees_usd']:>8,.2f} ${r['net_attacker_profit_usd']:>11,.2f} "
            f"{r['attacker_roi_pct']:>8.1f}% {r['lp_vault_drain_pct']:>9.2f}%"
        )
    print()

    print("2) THIN-SPOT SWEEP / WASH-TRADE MANIPULATION BREAK-EVEN")
    print("-" * 82)
    print(
        f"Assumptions: card=${manip['card_price_usd']:,.2f}, sweep={manip['copies_swept']} copies "
        f"(${manip['spot_capital_usd']:,.2f} capital), resale/fee haircut={manip['resale_haircut_pct']:g}%, "
        f"cost=${manip['manipulation_cost_usd']:,.2f}, index impact=+{manip['index_move_pct']:g}%"
    )
    print(
        f"Break-even perp OI: ${manip['breakeven_oi_usd']:,.2f} "
        f"(only ${manip['breakeven_collateral_usd']:,.2f} collateral at {params.max_leverage:g}x)"
    )
    print()
    print(f"{'Perp OI':>12} {'Collateral':>12} {'Perp Net':>12} {'Spot Cost':>11} {'Total Net':>12} {'ROI/Cost':>10} {'Profitable':>11}")
    for s in manip["scenarios"]:
        print(
            f"${s['perp_oi_usd']:>11,.0f} ${s['required_perp_collateral_usd']:>11,.0f} "
            f"${s['perp_net_before_spot_usd']:>11,.2f} ${s['spot_cost_usd']:>10,.2f} "
            f"${s['total_net_profit_usd']:>11,.2f} {s['roi_on_manipulation_cost_pct']:>9.1f}% "
            f"{str(s['profitable']):>11}"
        )
    print()

    print("3) EDITION / VARIANT BUCKET MISMATCH LIQUIDATION & BAD DEBT")
    print("-" * 82)
    print(f"Liquidation threshold at {params.max_leverage:g}x / {params.maintenance_margin_bps/100:g}% MMR: {mismatch[0]['liq_threshold_pct']:.2f}% adverse move")
    print()
    for m in mismatch:
        print(f"  * {m['case']} [{m['side']}]")
        print(
            f"    ${m['entry_price']:,.2f} -> ${m['shock_price']:,.2f} "
            f"(adverse move {m['adverse_move_pct']:.1f}%) | "
            f"Loss: {m['loss_pct_of_collateral']:.0f}% of collateral | "
            f"Vault bad debt: {m['vault_bad_debt_pct_of_collateral']:.0f}% of collateral"
        )
    print()


def main() -> int:
    parser = argparse.ArgumentParser(description="Model oracle attack economics on LP-vault TCG perps.")
    parser.add_argument("--vault-tvl", type=float, default=100_000.0, help="LP vault TVL in USD (default: 100000).")
    parser.add_argument("--leverage", type=float, default=10.0, help="Max perp leverage (default: 10).")
    parser.add_argument("--taker-fee-bps", type=float, default=6.0, help="One-way taker fee in bps (default: 6).")
    parser.add_argument("--mmr-bps", type=float, default=800.0, help="Maintenance margin in bps (default: 800).")
    parser.add_argument("--card-price", type=float, default=954.65, help="Card spot price for sweep model (default: 954.65).")
    parser.add_argument("--copies", type=int, default=5, help="Copies swept to move spot index (default: 5).")
    parser.add_argument("--haircut-pct", type=float, default=25.0, help="Resale/fee haircut %% on swept cards (default: 25).")
    parser.add_argument("--impact-pct", type=float, default=15.0, help="Index move %% caused by sweep (default: 15).")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Output JSON instead of formatted tables.")
    args = parser.parse_args()

    params = VaultParams(
        vault_tvl_usd=args.vault_tvl,
        max_leverage=args.leverage,
        taker_fee_bps=args.taker_fee_bps,
        maintenance_margin_bps=args.mmr_bps,
    )
    lat = simulate_latency_arb(params, collateral_usd=params.vault_tvl_usd * 0.08, moves_pct=[3.0, 5.0, 10.0, 15.0, 20.0])
    manip = simulate_spot_manipulation(
        params,
        card_price_usd=args.card_price,
        copies_swept=args.copies,
        resale_haircut_pct=args.haircut_pct,
        index_move_pct=args.impact_pct,
        oi_levels_usd=[5_000, 10_000, 25_000, 50_000, 100_000, 250_000],
    )
    mismatch = simulate_bucket_mismatch(params)

    if args.as_json:
        print(json.dumps({"params": asdict(params), "latency_arb": lat, "spot_manipulation": manip, "bucket_mismatch": mismatch}, indent=2))
    else:
        print_human(params, lat, manip, mismatch)
    return 0


if __name__ == "__main__":
    sys.exit(main())
