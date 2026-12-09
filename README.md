# Pitwall Analytics - an F1 data engineering + analytics project

End-to-end pipeline over **every Formula 1 race since 1950** (1,172 rounds, ~28k race results, ~27k qualifying
rows, ~23k pit stops): raw files -> typed warehouse -> analytical marts -> tested -> interactive dashboard.

![dashboard](reports/figures/dashboard_preview.png)

Open `reports/dashboard.html` for the interactive version (hover for values).

## Architecture

```
F1DB (YAML, 16k files) --ingest.py--> bronze_* (raw text, DuckDB)
                                  --sql/01_silver.sql--> dim_* / fct_*  (typed, conformed, quarantined)
                                  --sql/02_gold.sql----> mart_*         (analysis-ready)
                                  --tests/--> 25 automated tests   --analysis.py--> dashboard + findings.json
```

| Layer | What happens |
|---|---|
| Bronze | Parses 16k YAML files; stores everything as raw text so ingest never fails on dirty values |
| Silver | Types, lap-time parsing (`1:31.234` -> seconds), star schema (4 dims, 3 facts), bad-row quarantine, free-text retirement classification |
| Gold | 5 marts: pit performance, race conversion, reliability, teammate qualifying gap, constructor season |
| Tests | Keys, referential integrity, business rules (one winner per race, points bounds), plausibility, classifier coverage |

## Part 2 - lap-by-lap tyre degradation and strategy simulator (FastF1)

`pitwall/laps.py` and `pitwall/strategy.py` take one race's lap table from [FastF1](https://docs.fastf1.dev) and answer
*"what should the pit wall have done?"*

1. **Clean** to representative laps (green flag, accurate, no in/out laps, traffic outliers removed) and add back fuel burn-off.
2. **Fit degradation** with a pooled regression: `lap time = driver effect + compound offset + compound slope x tyre age`.
   Driver fixed effects remove car/driver pace so compounds compare like-for-like; standard errors are reported.
3. **Measure pit loss from the race itself** (in-lap + out-lap minus two normal laps), rather than assuming a number.
4. **Rank every legal 1-/2-/3-stop plan** in closed form (>=2 compounds, stint caps from what was actually run) and show how
   the optimal plan shifts as the cost of a stop changes (e.g. under a Safety Car).

```bash
pip install fastf1
PYTHONPATH=src python3 -m pitwall.stratcli --year 2025 --gp Monza --db data/pitwall.duckdb
```

**Validation:** the module is tested on synthetic races with known tyre behaviour; the fit recovers the planted
degradation rates (e.g. 0.0998 vs 0.10 s/lap) and pit loss (19.9 vs 20 s). **Limits (stated on purpose):** linear degradation,
new tyres at every stop, no traffic / safety cars / track evolution; the fuel effect (0.05 s/lap) is an assumption you can
change with `--fuel`. It ranks plans in clean air; it does not predict races.

## Questions it answers (and what the data says)

- **Is the pit wall getting faster?** Field-median pit-lane time has barely moved since 2016 (~23.1-24.2s); in 2025 the
  fastest team (Kick Sauber, 23.09s) and slowest (Williams, 23.83s) were under 0.75s apart.
- **How good is a driver, separate from the car?** Median qualifying gap to teammate (same car, so car-neutral).
  Verstappen out-qualified his 2024 teammate in 96% of sessions.
- **When do reliability problems appear?** Mechanical retirements hit 13.6% of starts in 2014 (hybrid era), fell to a low of
  2.9% in 2025, then jumped to 11.6% in 2026 under the new regulations - concentrated in the newest and struggling teams
  (Cadillac 28%, Aston Martin 20% of starts).
- **Who gains places on Sunday?** Average grid-to-finish delta by team (teams with <20 classified finishes are excluded).
- **How dominant was the best team?** Top constructor's share of all points: peaked at 50% in 2002.

## Run it

```bash
pip install -r requirements.txt
make clone          # F1DB source data
make all            # ingest -> transform -> test -> dashboard
```

## Design decisions worth discussing in an interview

- **Bronze as text, typing in silver:** ingest can't be broken by a bad value; bad values are *quarantined and flagged*, never silently dropped.
- **Tests found real problems** (see `docs/data_quality.md`): shared drives, double-points 2014, red-flag pit "times", impossible 1994 lap times, and a classifier that silently understated historical mechanical failures.
- **Teammate gap as a car-neutral metric**, with minimum-sample thresholds (>=10 paired sessions) and only two-driver team weekends.
- **Honest metrics:** pit-lane time is entry-to-exit, not stationary time; the 2026 season is partial (22 of 23 rounds in the source).

## Data

[F1DB](https://github.com/f1db/f1db), CC BY 4.0. Not affiliated with Formula 1 or the FIA.

## Natural extensions

Run the strategy model across a whole season and compare the model's optimum with what teams actually did, add a
safety-car probability model, orchestrate with Airflow/dbt, or load into Postgres/Snowflake.
