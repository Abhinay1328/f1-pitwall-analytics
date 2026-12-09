"""Offline tests: synthetic races with KNOWN tyre behaviour, in FastF1's lap-table shape.
If the maths is right, the fit must recover the planted parameters."""
import numpy as np, pandas as pd, pytest
from pitwall import laps as L
from pitwall.strategy import rank_strategies, pit_loss_sensitivity

TRUE = {"SOFT": (-0.6, 0.10), "MEDIUM": (0.0, 0.06), "HARD": (0.5, 0.03)}   # (offset s, deg s/lap)
PLANS = {"AAA": [("SOFT", 14), ("HARD", 36)], "BBB": [("MEDIUM", 20), ("HARD", 30)],
         "CCC": [("SOFT", 12), ("MEDIUM", 18), ("HARD", 20)], "DDD": [("MEDIUM", 25), ("SOFT", 25)],
         "EEE": [("HARD", 28), ("MEDIUM", 22)], "FFF": [("MEDIUM", 18), ("SOFT", 14), ("MEDIUM", 18)]}
FUEL, PIT_IN, PIT_OUT = 0.05, 9.0, 11.0

def make_laps(seed=0):
    rng, rows = np.random.default_rng(seed), []
    for k, (drv, plan) in enumerate(PLANS.items()):
        lap, base = 0, 90.0 + 0.3 * k
        for si, (comp, n) in enumerate(plan, 1):
            for age in range(1, n + 1):
                lap += 1
                off, deg = TRUE[comp]
                t = base + off + deg * age - FUEL * lap + rng.normal(0, 0.08)
                in_lap, out_lap = age == n and si < len(plan), age == 1 and si > 1
                t += PIT_IN * in_lap + PIT_OUT * out_lap
                rows.append(dict(Driver=drv, Team=drv, LapNumber=float(lap), Stint=float(si), Compound=comp,
                    TyreLife=float(age), LapTime=pd.to_timedelta(t, unit="s"),
                    PitInTime=pd.Timedelta(seconds=lap * 90) if in_lap else pd.NaT,
                    PitOutTime=pd.Timedelta(seconds=lap * 90) if out_lap else pd.NaT,
                    TrackStatus="1", IsAccurate=not (in_lap or out_lap), Deleted=False,
                    Position=1.0 if (drv == "AAA" and lap == 50) else np.nan))
    return pd.DataFrame(rows)

@pytest.fixture(scope="module")
def laps():
    return make_laps()

def test_cleaning_drops_pit_and_flagged_laps(laps):
    dirty = laps.copy()
    dirty.loc[10:14, "TrackStatus"] = "14"          # safety car / yellow
    dirty.loc[20, "Deleted"] = True
    c = L.clean_laps(dirty)
    assert not c["in_lap"].any() and not c["out_lap"].any() and c["green"].all()
    assert len(c) < len(L.clean_laps(laps))
    assert (c["LapNumber"] > 1).all()

def test_degradation_recovers_planted_parameters(laps):
    fit = L.fit_degradation(L.clean_laps(laps, fuel_s_per_lap=FUEL))
    p = fit["params"].set_index("compound")
    for comp, (off, deg) in TRUE.items():
        assert p.at[comp, "deg_s_per_lap"] == pytest.approx(deg, abs=0.015), comp
        assert p.at[comp, "offset_s"] == pytest.approx(off, abs=0.25), comp
    assert fit["ref_compound"] == "MEDIUM"

def test_wrong_fuel_assumption_biases_slope(laps):
    # Sanity check that the fuel correction matters: ignoring fuel makes every tyre look less degraded.
    good = L.fit_degradation(L.clean_laps(laps, fuel_s_per_lap=FUEL))["params"].set_index("compound")
    bad = L.fit_degradation(L.clean_laps(laps, fuel_s_per_lap=0.0))["params"].set_index("compound")
    assert (bad["deg_s_per_lap"] < good["deg_s_per_lap"]).all()

def test_pit_loss_measured_from_laps(laps):
    pit = L.estimate_pit_loss(laps)
    assert pit["median_s"] == pytest.approx(PIT_IN + PIT_OUT, abs=2.0)
    assert pit["n_stops"] >= 8

def test_stint_limits_and_actual_strategy(laps):
    assert L.observed_stint_limits(laps) == {"SOFT": 25, "MEDIUM": 25, "HARD": 36}
    assert L.winner(laps) == "AAA"
    assert L.actual_strategy(laps, "CCC") == [("SOFT", 12), ("MEDIUM", 18), ("HARD", 20)]

@pytest.fixture(scope="module")
def fit(laps):
    return L.fit_degradation(L.clean_laps(laps, fuel_s_per_lap=FUEL))

def test_strategies_are_legal(fit):
    r = rank_strategies(fit["params"], fit["base_s"], 50, 20.0, stint_limits={"SOFT": 20, "MEDIUM": 30, "HARD": 40})
    assert (r["stints"].apply(sum) == 50).all()
    assert r["compounds"].apply(lambda s: len(set(s.split("-"))) >= 2).all()
    assert r["total_s"].is_monotonic_increasing and r.at[0, "delta_to_best_s"] == 0
    for _, row in r.head(200).iterrows():                    # stint caps respected
        for c, n in zip(row["compounds"].split("-"), row["stints"]):
            assert n <= {"S": 20, "M": 30, "H": 40}[c]

def test_closed_form_matches_lap_by_lap(fit):
    params = fit["params"].set_index("compound")
    r = rank_strategies(fit["params"], fit["base_s"], 50, 20.0, top=1).iloc[0]
    manual = 20.0 * r["stops"]
    for c, n in zip(r["compounds"].split("-"), r["stints"]):
        full = {"S": "SOFT", "M": "MEDIUM", "H": "HARD"}[c]
        manual += sum(fit["base_s"] + params.at[full, "offset_s"] + params.at[full, "deg_s_per_lap"] * a for a in range(1, n + 1))
    assert r["total_s"] == pytest.approx(manual, abs=0.01)

def test_pit_loss_changes_optimal_stop_count(fit):
    cheap = rank_strategies(fit["params"], fit["base_s"], 50, 0.0, top=1).iloc[0]
    costly = rank_strategies(fit["params"], fit["base_s"], 50, 200.0, top=1).iloc[0]
    assert cheap["stops"] == 2 and costly["stops"] == 1
    s = pit_loss_sensitivity(fit["params"], fit["base_s"], 50, 20.0)
    assert s["best_stops"].is_monotonic_decreasing          # pricier stops never increase the stop count
