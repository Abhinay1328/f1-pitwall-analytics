"""Closed-form race-strategy model: which tyre/pit plan minimises total race time?

Lap time on compound c at tyre age a:  base + offset_c + deg_c * a   (fit by laps.fit_degradation)
A stint of L laps costs  L*(base+offset_c) + deg_c * L(L+1)/2  - no per-lap loop, so thousands of plans are cheap.
Every plan pays `pit_loss_s` per stop (measured from the race, see laps.estimate_pit_loss).

Deliberate simplifications (stated so nobody over-reads the output): linear degradation, new tyres at every stop,
no traffic / safety cars / track evolution / fuel-load differences between plans (fuel is common to all plans).
This ranks plans in a clean-air world; it is an insight tool, not a race predictor.
"""
from __future__ import annotations
from itertools import combinations, product
import pandas as pd

def _stint_time(L: int, base: float, offset: float, deg: float) -> float:
    return L * (base + offset) + deg * L * (L + 1) / 2

def rank_strategies(params: pd.DataFrame, base_s: float, n_laps: int, pit_loss_s: float,
                    max_stops: int = 2, min_stint: int = 8, step: int = 1,
                    stint_limits: dict | None = None, top: int | None = None) -> pd.DataFrame:
    """Enumerate legal dry plans (>=2 distinct compounds, stints within limits) and rank by total time."""
    p = params.set_index("compound")
    comps = list(p.index)
    limits = stint_limits or {}
    rows = []
    for stops in range(1, max_stops + 1):
        for cuts in combinations(range(min_stint, n_laps - min_stint + 1, step), stops):
            bounds = (0, *cuts, n_laps)
            lens = tuple(b - a for a, b in zip(bounds, bounds[1:]))
            if min(lens) < min_stint:
                continue
            for seq in product(comps, repeat=stops + 1):
                if len(set(seq)) < 2:
                    continue
                if any(L > limits.get(c, 10**9) for c, L in zip(seq, lens)):
                    continue
                t = sum(_stint_time(L, base_s, p.at[c, "offset_s"], p.at[c, "deg_s_per_lap"])
                        for c, L in zip(seq, lens)) + stops * pit_loss_s
                rows.append({"stops": stops, "compounds": "-".join(c[0] for c in seq),
                             "pit_laps": ",".join(str(c) for c in cuts), "stints": lens, "total_s": t})
    if not rows:
        raise ValueError("no legal strategy found - relax min_stint / stint_limits")
    out = pd.DataFrame(rows).sort_values("total_s").reset_index(drop=True)
    out["delta_to_best_s"] = (out["total_s"] - out.at[0, "total_s"]).round(2)
    out["total_s"] = out["total_s"].round(2)
    return out.head(top) if top else out

def pit_loss_sensitivity(params, base_s, n_laps, base_pit_loss, deltas=(-8, -4, 0, 4, 8), **kw) -> pd.DataFrame:
    """How the optimal plan shifts as the cost of a stop changes (e.g. a cheap stop under a Safety Car)."""
    rows = []
    for dlt in deltas:
        best = rank_strategies(params, base_s, n_laps, max(base_pit_loss + dlt, 0), top=1, **kw).iloc[0]
        rows.append({"pit_loss_s": round(base_pit_loss + dlt, 1), "best_stops": int(best["stops"]),
                     "best_plan": f"{best['compounds']} @ {best['pit_laps']}"})
    return pd.DataFrame(rows)
