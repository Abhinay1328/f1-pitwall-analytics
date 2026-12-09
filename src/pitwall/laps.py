"""Lap-level telemetry: load FastF1 race laps, clean them, fit tyre degradation, measure pit loss.

All analysis functions take a DataFrame in FastF1's `Session.laps` shape, so they are unit-testable
offline with synthetic data (see tests/test_strategy.py). Only `load_race_laps` touches the network.
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
import pandas as pd

DRY = ("SOFT", "MEDIUM", "HARD")

def load_race_laps(year: int, gp: str, cache_dir: str = "data/fastf1_cache") -> pd.DataFrame:
    """Download (and locally cache) one race's lap table from FastF1. Needs network access."""
    import fastf1
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    fastf1.Cache.enable_cache(cache_dir)
    session = fastf1.get_session(year, gp, "R")
    session.load(laps=True, telemetry=False, weather=False, messages=False)
    return pd.DataFrame(session.laps)

def prepare(laps: pd.DataFrame) -> pd.DataFrame:
    """Add plain-float / boolean helper columns to a FastF1 lap table."""
    d = laps.copy()
    d["lap_s"] = d["LapTime"].dt.total_seconds()
    d["in_lap"] = d["PitInTime"].notna()
    d["out_lap"] = d["PitOutTime"].notna()
    d["green"] = d["TrackStatus"].astype(str).str.fullmatch(r"1+")     # no yellow / SC / VSC / red
    d["Compound"] = d["Compound"].astype(str).str.upper()
    return d

def clean_laps(laps: pd.DataFrame, fuel_s_per_lap: float = 0.05, outlier_ratio: float = 1.05) -> pd.DataFrame:
    """Representative racing laps, with fuel burn-off added back so tyre trends are not masked.

    Keeps: accurate, green-flag, non-deleted, dry-compound laps that are not in/out laps or lap 1.
    `lap_fc` = lap time + fuel_s_per_lap * lap_number (a car gets ~0.03s/kg lighter per kg burned; ~1.7 kg/lap
    is a common modern figure, hence the 0.05 s/lap default - an assumption, exposed as a parameter).
    Laps slower than `outlier_ratio` x their stint median (traffic, mistakes) are dropped.
    """
    d = prepare(laps)
    keep = (d["IsAccurate"].fillna(False).astype(bool) & d["green"] & ~d["in_lap"] & ~d["out_lap"]
            & ~d["Deleted"].fillna(False).astype(bool) & d["Compound"].isin(DRY)
            & d["lap_s"].notna() & (d["LapNumber"] > 1))
    d = d[keep].copy()
    d["lap_fc"] = d["lap_s"] + fuel_s_per_lap * d["LapNumber"]
    med = d.groupby(["Driver", "Stint"])["lap_fc"].transform("median")
    return d[d["lap_fc"] <= outlier_ratio * med].reset_index(drop=True)

def fit_degradation(clean: pd.DataFrame, min_obs: int = 30) -> dict:
    """Pooled regression: lap_fc = driver_effect + compound_offset + compound_slope * tyre_age.

    Driver fixed effects remove car/driver pace so compounds are compared like-for-like.
    Returns {"base_s", "ref_compound", "params": DataFrame[compound, offset_s, deg_s_per_lap, deg_se, n_laps]}.
    `deg_s_per_lap` is the time lost per extra lap of tyre age (s/lap).
    """
    d = clean.dropna(subset=["lap_fc", "TyreLife", "Compound", "Driver"])
    counts = d["Compound"].value_counts()
    comps = [c for c in DRY if counts.get(c, 0) >= min_obs]
    if len(comps) < 2:
        raise ValueError(f"need >=2 compounds with >= {min_obs} clean laps, got {dict(counts)}")
    d = d[d["Compound"].isin(comps)]
    ref = "MEDIUM" if "MEDIUM" in comps else comps[0]
    drivers = sorted(d["Driver"].unique())
    cols = [(d["Driver"] == drv).to_numpy(float) for drv in drivers]
    cols += [(d["Compound"] == c).to_numpy(float) for c in comps if c != ref]
    cols += [((d["Compound"] == c) * d["TyreLife"]).to_numpy(float) for c in comps]
    X, y = np.column_stack(cols), d["lap_fc"].to_numpy(float)
    beta = np.linalg.lstsq(X, y, rcond=None)[0]
    dof = max(len(y) - np.linalg.matrix_rank(X), 1)
    sigma2 = float(((y - X @ beta) ** 2).sum() / dof)
    se = np.sqrt(np.clip(np.diag(np.linalg.pinv(X.T @ X)) * sigma2, 0, None))
    nd, others = len(drivers), [c for c in comps if c != ref]
    offsets = {ref: 0.0, **{c: beta[nd + i] for i, c in enumerate(others)}}
    s0 = nd + len(others)
    rows = [{"compound": c, "offset_s": round(float(offsets[c]), 3),
             "deg_s_per_lap": round(float(beta[s0 + i]), 4), "deg_se": round(float(se[s0 + i]), 4),
             "n_laps": int(counts[c])} for i, c in enumerate(comps)]
    return {"base_s": float(np.mean(beta[:nd])), "ref_compound": ref, "params": pd.DataFrame(rows)}

def estimate_pit_loss(laps: pd.DataFrame, window: int = 5) -> dict:
    """Pit loss = (in-lap + out-lap) - 2 x the driver's normal green-flag lap, measured from the data.

    Only stops where both laps were green-flag are used; the reference is the median of up to `window`
    clean laps either side. Includes cold-tyre out-lap cost, which is part of the real price of a stop.
    """
    d = prepare(laps).sort_values(["Driver", "LapNumber"])
    losses = []
    for _, g in d.groupby("Driver"):
        g = g.reset_index(drop=True)
        for i in g.index[g["in_lap"]]:
            if i + 1 >= len(g) or not g.at[i + 1, "out_lap"]:
                continue
            pair = g.loc[[i, i + 1]]
            if not pair["green"].all() or pair["lap_s"].isna().any():
                continue
            ref = pd.concat([g.loc[max(0, i - window):i - 1], g.loc[i + 2:i + 1 + window]])
            ref = ref[ref["green"] & ~ref["in_lap"] & ~ref["out_lap"] & ref["lap_s"].notna()]
            if len(ref) < 4:
                continue
            loss = pair["lap_s"].sum() - 2 * ref["lap_s"].median()
            if 8 < loss < 45:                      # drop drive-throughs, repairs, stack-ups
                losses.append(loss)
    if not losses:
        raise ValueError("no clean green-flag pit stops found")
    s = pd.Series(losses)
    return {"median_s": round(float(s.median()), 2), "p25_s": round(float(s.quantile(.25)), 2),
            "p75_s": round(float(s.quantile(.75)), 2), "n_stops": int(len(s))}

def observed_stint_limits(laps: pd.DataFrame) -> dict:
    """Longest observed stint per dry compound in this race (caps what the simulator may propose)."""
    d = prepare(laps)
    d = d[d["Compound"].isin(DRY)]
    return d.groupby(["Driver", "Stint", "Compound"]).size().groupby("Compound").max().astype(int).to_dict()

def actual_strategy(laps: pd.DataFrame, driver: str) -> list[tuple[str, int]]:
    """A driver's real strategy as [(compound, stint_length_laps), ...]."""
    d = prepare(laps)
    d = d[d["Driver"] == driver].sort_values("LapNumber")
    return [(str(g["Compound"].iloc[0]), int(len(g))) for _, g in d.groupby("Stint", sort=True)]

def winner(laps: pd.DataFrame) -> str | None:
    last = laps[laps["LapNumber"] == laps["LapNumber"].max()]
    w = last[last["Position"] == 1]["Driver"]
    return str(w.iloc[0]) if len(w) else None
