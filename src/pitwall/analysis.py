"""Gold marts -> findings.json + a self-contained interactive dashboard (reports/dashboard.html)."""
import argparse, json
from pathlib import Path
import duckdb, plotly.graph_objects as go
from plotly.subplots import make_subplots

BLUE, ORANGE, GREY, INK, MUTED, GRID = "#257de0", "#f47230", "#9c9c9c", "#191919", "#666666", "#ebebeb"

def style(fig, title, sub, height=420):
    fig.update_layout(
        title=dict(text=f"<b>{title}</b><br><span style='font-size:13px;color:{MUTED}'>{sub}</span>", x=0, xanchor="left"),
        height=height, margin=dict(l=60, r=30, t=90, b=50), plot_bgcolor="white", paper_bgcolor="white",
        font=dict(family="Inter, system-ui, sans-serif", color=INK, size=13), hovermode="x unified",
        legend=dict(orientation="h", y=-0.15), bargap=0.35)
    fig.update_xaxes(showgrid=False, linecolor=GRID, ticks="outside", tickcolor=GRID)
    fig.update_yaxes(gridcolor=GRID, zeroline=False)
    return fig

def run(db: str, out: Path):
    con = duckdb.connect(db, read_only=True)
    df = lambda s: con.execute(s).df()
    out.mkdir(parents=True, exist_ok=True)
    last = df("SELECT max(year) y FROM fct_race_result r JOIN dim_race USING (race_id) WHERE finish_position IS NOT NULL").y[0]
    last = int(last)
    races_done = int(df(f"SELECT count(DISTINCT race_id) n FROM fct_race_result JOIN dim_race USING(race_id) WHERE year={last}").n[0])
    findings, figs = {"latest_season": last, "latest_season_races": races_done}, []

    # 1) Pit-lane time trend (field median) + latest-season team ranking
    trend = df("""SELECT year, round(median(median_pit_lane_sec),2) AS field_median FROM mart_pit_performance GROUP BY 1 ORDER BY 1""")
    f = go.Figure(go.Scatter(x=trend.year, y=trend.field_median, mode="lines+markers", line=dict(color=BLUE, width=2),
                             marker=dict(size=8, line=dict(color="white", width=2)), name="Median pit-lane time",
                             hovertemplate="%{x}: %{y:.2f}s<extra></extra>"))
    figs.append(style(f, "Pit-lane time, field median by season", "Median across team medians; clean stops only (12-45s). Pit-lane time = entry to exit, not stationary time.", 380))
    f.update_yaxes(title="seconds")
    findings["pit_trend"] = trend.to_dict("records")

    teams = df(f"SELECT constructor_name, median_pit_lane_sec, stops FROM mart_pit_performance WHERE year={last-1} ORDER BY 2")
    f = go.Figure(go.Bar(x=teams.median_pit_lane_sec, y=teams.constructor_name, orientation="h", marker_color=BLUE,
                         customdata=teams.stops, hovertemplate="%{y}: %{x:.3f}s (%{customdata} stops)<extra></extra>"))
    f.update_yaxes(autorange="reversed", showgrid=False); f.update_xaxes(range=[teams.median_pit_lane_sec.min()-0.5, teams.median_pit_lane_sec.max()+0.2], title="median pit-lane time (s)")
    f.update_layout(hovermode="closest")
    figs.append(style(f, f"Team pit-lane time, {last-1}", "Axis starts at the fastest team minus 0.5s so differences are visible; the whole field spans well under 1s.", 400))
    findings["pit_best_team_prev_season"] = teams.iloc[0].to_dict(); findings["pit_spread_s"] = round(float(teams.median_pit_lane_sec.max()-teams.median_pit_lane_sec.min()), 3)

    # 2) Teammate qualifying gap - latest season
    tm = df(f"SELECT driver_name, median_gap_to_teammate_pct g, paired_races n, pct_races_ahead a FROM mart_teammate_gap WHERE year={last} ORDER BY g")
    colors = [BLUE if g < 0 else ORANGE for g in tm.g]
    f = go.Figure(go.Bar(x=tm.g, y=tm.driver_name, orientation="h", marker_color=colors, customdata=list(zip(tm.n, tm.a)),
                         hovertemplate="%{y}: %{x:+.2f}% (ahead in %{customdata[1]}% of %{customdata[0]} sessions)<extra></extra>"))
    f.update_yaxes(autorange="reversed", showgrid=False); f.update_xaxes(title="median qualifying gap to teammate (%) - negative = faster than teammate")
    f.update_layout(hovermode="closest")
    figs.append(style(f, f"Driver pace vs teammate in qualifying, {last}", "Same car, so the gap isolates the driver. Blue = faster than teammate, orange = slower.", 120 + 24*len(tm)))
    findings["teammate_best"] = tm.iloc[0].to_dict(); findings["teammate_worst"] = tm.iloc[-1].to_dict()

    # 3) Reliability trend
    rel = df("SELECT year, round(100.0*sum(mechanical_dnfs)/sum(starts),2) mech, round(100.0*sum(incident_dnfs)/sum(starts),2) inc FROM mart_reliability GROUP BY 1 ORDER BY 1")
    f = go.Figure()
    f.add_trace(go.Scatter(x=rel.year, y=rel.mech, name="Mechanical DNF %", mode="lines+markers", line=dict(color=BLUE, width=2), marker=dict(size=8, line=dict(color="white", width=2))))
    f.add_trace(go.Scatter(x=rel.year, y=rel.inc, name="Incident DNF %", mode="lines+markers", line=dict(color=ORANGE, width=2), marker=dict(size=8, line=dict(color="white", width=2))))
    f.update_yaxes(title="% of starts")
    figs.append(style(f, "Why cars stop: mechanical vs incident retirements", "Share of car starts ending in each retirement category, all teams.", 400))
    findings["reliability"] = rel.to_dict("records")

    # 4) Race conversion
    conv = df(f"SELECT constructor_name, avg_positions_gained g, races FROM mart_race_conversion WHERE year={last} ORDER BY g DESC")
    f = go.Figure(go.Bar(x=conv.g, y=conv.constructor_name, orientation="h", marker_color=[BLUE if g >= 0 else ORANGE for g in conv.g],
                         hovertemplate="%{y}: %{x:+.2f} places<extra></extra>"))
    f.update_yaxes(autorange="reversed", showgrid=False); f.update_xaxes(title="avg positions gained, grid to finish (classified finishers)")
    f.update_layout(hovermode="closest")
    figs.append(style(f, f"Who gains places on Sunday, {last}", "Front-runners can only lose places by starting at the front, so read alongside average grid slot.", 120 + 30*len(conv)))
    findings["conversion_best"] = conv.iloc[0].to_dict()

    # 5) Dominance
    dom = df("SELECT year, max(pct_of_season_points) share FROM mart_constructor_season WHERE year >= 2000 AND year <= " + str(last-1) + " GROUP BY 1 ORDER BY 1")
    leaders = df("SELECT year, constructor_name FROM mart_constructor_season WHERE points_rank=1 AND year >= 2000")
    lm = dict(zip(leaders.year, leaders.constructor_name))
    f = go.Figure(go.Bar(x=dom.year, y=dom.share, marker_color=BLUE, customdata=[lm.get(y) for y in dom.year],
                         hovertemplate="%{x} %{customdata}: %{y:.1f}% of all points<extra></extra>"))
    f.update_yaxes(title="% of all constructor points"); f.update_layout(hovermode="closest")
    figs.append(style(f, "How dominant was the best team? (full seasons)", "Top constructor's share of all points scored that season.", 380))
    findings["dominance_peak"] = dom.loc[dom.share.idxmax()].to_dict()
    findings["dominance_latest"] = dom.iloc[-1].to_dict()

    (out / "findings.json").write_text(json.dumps(findings, indent=2, default=str))
    html = ["<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>",
            "<title>Pitwall Analytics - Formula 1</title><style>body{font-family:Inter,system-ui,sans-serif;color:#191919;max-width:980px;margin:0 auto;padding:24px 20px 60px}",
            "h1{margin:0 0 4px}p.sub{color:#666;margin:0 0 28px}section{border-top:1px solid #ebebeb;padding-top:8px;margin-top:8px}footer{color:#666;font-size:13px;margin-top:40px}</style>",
            f"<h1>Pitwall Analytics</h1><p class=sub>Formula 1 results 1950-{last} ({races_done} rounds of {last} loaded) - DuckDB warehouse, SQL marts, 25 tests.</p>"]
    for i, fig in enumerate(figs):
        html.append("<section>" + fig.to_html(full_html=False, include_plotlyjs=True if i == 0 else False, config={"displayModeBar": False}) + "</section>")
    html.append("<footer>Data: F1DB (CC BY 4.0). Pit-lane time is entry-to-exit, not stationary time.</footer></html>")
    (out / "dashboard.html").write_text("".join(html))
    print(json.dumps(findings, indent=1, default=str)[:3500])

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--db", default="data/pitwall.duckdb"); ap.add_argument("--out", default="reports", type=Path)
    a = ap.parse_args(); run(a.db, a.out)
