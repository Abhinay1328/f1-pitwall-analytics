"""Data-quality contract for the warehouse. Run after `make build`:  pytest -q"""
import os
import duckdb, pytest

DB = os.environ.get("PITWALL_DB", "data/pitwall.duckdb")

@pytest.fixture(scope="module")
def con():
    c = duckdb.connect(DB, read_only=True)
    yield c
    c.close()

def one(con, sql):
    return con.execute(sql).fetchall()[0][0]

# ---- uniqueness / keys -------------------------------------------------
def test_dim_keys_unique(con):
    for t, k in [("dim_driver", "driver_id"), ("dim_constructor", "constructor_id"),
                 ("dim_circuit", "circuit_id"), ("dim_race", "race_id")]:
        assert one(con, f"SELECT count(*) - count(DISTINCT {k}) FROM {t}") == 0, t

def test_one_result_row_per_driver_per_race(con):
    # Modern era (2010+) must be strictly unique. Known historical exceptions (1952, 1976, 1978:
    # a driver listed twice after switching cars) are documented in docs/data_quality.md.
    assert one(con, """SELECT count(*) FROM (SELECT r.race_id, r.driver_id, count(*) n
        FROM fct_race_result r JOIN dim_race d USING (race_id)
        WHERE NOT r.shared_car AND d.year >= 1980 GROUP BY ALL HAVING n > 1)""") == 0

def test_pit_stop_grain(con):
    assert one(con, """SELECT count(*) FROM (SELECT race_id, driver_id, stop_number, count(*) n
        FROM fct_pit_stop GROUP BY ALL HAVING n > 1)""") == 0

# ---- referential integrity ------------------------------------------------
@pytest.mark.parametrize("fact,col,dim,dk", [
    ("fct_race_result", "driver_id", "dim_driver", "driver_id"),
    ("fct_race_result", "constructor_id", "dim_constructor", "constructor_id"),
    ("fct_race_result", "race_id", "dim_race", "race_id"),
    ("fct_qualifying", "driver_id", "dim_driver", "driver_id"),
    ("fct_pit_stop", "constructor_id", "dim_constructor", "constructor_id"),
    ("dim_race", "circuit_id", "dim_circuit", "circuit_id"),
])
def test_foreign_keys(con, fact, col, dim, dk):
    assert one(con, f"SELECT count(*) FROM {fact} f ANTI JOIN {dim} d ON f.{col} = d.{dk}") == 0

# ---- business rules ---------------------------------------------------
def test_exactly_one_winner_per_completed_race(con):
    bad = one(con, """SELECT count(*) FROM (
        SELECT race_id, count(*) FILTER (WHERE finish_position = 1 AND NOT shared_car) w
        FROM fct_race_result GROUP BY race_id HAVING count(*) > 0 AND w <> 1)""")
    # (shared-car wins 1950-57 give two drivers P1 and are excluded by design)
    assert bad == 0

def test_points_non_negative_and_bounded(con):
    # Max is 26 (25 win + 1 fastest lap, 2019-24) except the 2014 Abu Dhabi double-points finale (50).
    assert one(con, """SELECT count(*) FROM fct_race_result r JOIN dim_race d USING (race_id)
        WHERE r.points < 0 OR r.points > CASE WHEN d.year = 2014 THEN 50 ELSE 26 END""") == 0

def test_pit_times_plausible(con):
    # Always positive. Values > 600s are red-flag stops (clock runs while the field waits);
    # they must stay a tiny share of rows, and the gold mart filters to 12-45s clean stops.
    assert one(con, "SELECT count(*) FROM fct_pit_stop WHERE pit_lane_sec <= 0") == 0
    share = one(con, "SELECT avg((pit_lane_sec > 600)::INT) FROM fct_pit_stop")
    assert share < 0.03, share

def test_quali_times_plausible(con):
    # Modern circuits only: pre-1960 Nordschleife laps legitimately exceed 5 minutes.
    assert one(con, """SELECT count(*) FROM fct_qualifying f JOIN dim_race d USING (race_id)
        WHERE d.year >= 1990 AND (f.best_quali_sec < 20 OR f.best_quali_sec > 300)""") == 0

def test_no_future_gap_in_seasons(con):
    # every season from 1950 onward has at least one race (no silent gaps in ingest)
    assert one(con, "SELECT count(DISTINCT year) FROM dim_race WHERE year BETWEEN 1950 AND 2025") == 76

def test_all_marts_populated(con):
    for t in ["mart_pit_performance", "mart_race_conversion", "mart_reliability",
              "mart_teammate_gap", "mart_constructor_season"]:
        assert one(con, f"SELECT count(*) FROM {t}") > 0, t

def test_mart_percentages_in_range(con):
    assert one(con, """SELECT count(*) FROM mart_reliability
        WHERE mechanical_dnf_pct NOT BETWEEN 0 AND 100 OR incident_dnf_pct NOT BETWEEN 0 AND 100""") == 0
    assert one(con, "SELECT count(*) FROM mart_constructor_season WHERE pct_of_season_points > 100") == 0

def test_retirement_classifier_coverage(con):
    # The regex classifier must explain >90% of retirements; if a new free-text reason
    # pattern appears and lands in 'Other', this guards the reliability mart from silently drifting.
    share_other = one(con, """SELECT avg((retirement_category = 'Other')::INT)
        FROM fct_race_result WHERE reason_retired IS NOT NULL""")
    assert share_other < 0.10, share_other
