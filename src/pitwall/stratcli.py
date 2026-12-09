"""python -m pitwall.stratcli --year 2025 --gp Monza [--db data/pitwall.duckdb]

Needs network access to FastF1's data servers (run it on your own machine)."""
import argparse, json
from pathlib import Path
import pandas as pd
import plotly.graph_objects as go
from . import laps as L
from .strategy import rank_strategies, pit_loss_sensitivity

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True); ap.add_argument("--gp", required=True)
    ap.add_argument("--fuel", type=float, default=0.05, help="fuel effect, s per lap (assumption)")
    ap.add_argument("--max-stops", type=int, default=2); ap.add_argument("--out", default="reports/strategy")
    ap.add_argument("--db", default=None, help="optional DuckDB file to store the degradation mart")
    a = ap.parse_args()

    raw = L.load_race_laps(a.year, a.gp)
    n_laps = int(raw["LapNumber"].max())
    clean = L.clean_laps(raw, fuel_s_per_lap=a.fuel)
    fit = L.fit_degradation(clean)
    pit = L.estimate_pit_loss(raw)
    limits = L.observed_stint_limits(raw)
    ranked = rank_strategies(fit["params"], fit["base_s"], n_laps, pit["median_s"], max_stops=a.max_stops, stint_limits=limits)
    sens = pit_loss_sensitivity(fit["params"], fit["base_s"], n_laps, pit["median_s"], max_stops=a.max_stops, stint_limits=limits)
    win = L.winner(raw)
    actual = L.actual_strategy(raw, win) if win else None

    print(f"{a.year} {a.gp}: {n_laps} laps, {len(clean)} clean laps, pit loss {pit['median_s']}s (n={pit['n_stops']})")
    print(fit["params"].to_string(index=False)); print(ranked.head(8).to_string(index=False)); print(sens.to_string(index=False))
    print("winner's actual plan:", win, actual)

    out = Path(a.out); out.mkdir(parents=True, exist_ok=True); tag = f"{a.gp.lower().replace(' ', '_')}_{a.year}"
    (out / f"{tag}.json").write_text(json.dumps({"laps": n_laps, "pit_loss": pit, "degradation": fit["params"].to_dict("records"),
        "top_strategies": ranked.head(10).astype({"stints": str}).to_dict("records"), "pit_loss_sensitivity": sens.to_dict("records"),
        "winner": win, "winner_actual": actual, "fuel_s_per_lap_assumed": a.fuel}, indent=2, default=str))
    top = ranked.head(10)
    fig = go.Figure(go.Bar(x=top["delta_to_best_s"], y=top["compounds"] + " @ " + top["pit_laps"], orientation="h", marker_color="#257de0"))
    fig.update_yaxes(autorange="reversed"); fig.update_layout(title=f"{a.gp} {a.year}: modelled time lost vs optimal plan (s)",
        plot_bgcolor="white", height=420, margin=dict(l=160))
    fig.write_html(out / f"{tag}.html", include_plotlyjs="cdn")

    if a.db:
        import duckdb
        con = duckdb.connect(a.db)
        df = fit["params"].assign(year=a.year, grand_prix=a.gp, fuel_s_per_lap=a.fuel, pit_loss_s=pit["median_s"])
        con.execute("CREATE TABLE IF NOT EXISTS mart_tyre_degradation AS SELECT * FROM df WHERE false")
        con.execute("DELETE FROM mart_tyre_degradation WHERE year = ? AND grand_prix = ?", [a.year, a.gp])
        con.execute("INSERT INTO mart_tyre_degradation SELECT * FROM df"); con.close()

if __name__ == "__main__":
    main()
