-- Gold layer: analysis-ready marts used by the dashboard and the written findings.

-- 1) Pit-stop performance per team-season (clean stops only: 12s-45s pit-lane time
--    excludes drive-through penalties, repairs and red-flag stops).
CREATE OR REPLACE TABLE mart_pit_performance AS
SELECT d.year, p.constructor_id, c.constructor_name,
       count(*)                                         AS stops,
       round(median(p.pit_lane_sec), 3)                 AS median_pit_lane_sec,
       round(quantile_cont(p.pit_lane_sec, 0.9), 3)     AS p90_pit_lane_sec,
       round(stddev_samp(p.pit_lane_sec), 3)            AS stddev_pit_lane_sec
FROM fct_pit_stop p
JOIN dim_race d USING (race_id)
JOIN dim_constructor c USING (constructor_id)
WHERE p.pit_lane_sec BETWEEN 12 AND 45 AND d.year >= 2011
GROUP BY ALL
HAVING count(*) >= 20;

-- 2) Qualifying -> race conversion: positions gained/lost vs starting grid (classified finishers).
CREATE OR REPLACE TABLE mart_race_conversion AS
SELECT d.year, r.constructor_id, c.constructor_name,
       count(*)                                              AS races,
       round(avg(r.grid_position - r.finish_position), 2)    AS avg_positions_gained,
       round(avg(r.grid_position), 2)                        AS avg_grid,
       round(avg(r.finish_position), 2)                      AS avg_finish
FROM fct_race_result r
JOIN dim_race d USING (race_id)
JOIN dim_constructor c USING (constructor_id)
WHERE r.finish_position IS NOT NULL AND r.grid_position > 0 AND d.year >= 2010
GROUP BY ALL
HAVING count(*) >= 20;

-- 3) Reliability: share of starts ending in a mechanical retirement, per team-season.
CREATE OR REPLACE TABLE mart_reliability AS
SELECT d.year, r.constructor_id, c.constructor_name,
       count(*)                                                                AS starts,
       count(*) FILTER (WHERE r.retirement_category = 'Mechanical')            AS mechanical_dnfs,
       count(*) FILTER (WHERE r.retirement_category = 'Incident')              AS incident_dnfs,
       round(100.0 * count(*) FILTER (WHERE r.retirement_category = 'Mechanical') / count(*), 2) AS mechanical_dnf_pct,
       round(100.0 * count(*) FILTER (WHERE r.retirement_category = 'Incident') / count(*), 2)   AS incident_dnf_pct
FROM fct_race_result r
JOIN dim_race d USING (race_id)
JOIN dim_constructor c USING (constructor_id)
WHERE d.year >= 2010 AND r.result_status <> 'DNS'
GROUP BY ALL
HAVING count(*) >= 20;

-- 4) Teammate qualifying gap: removes the car from the equation to isolate driver pace.
--    Only races where a constructor ran exactly two drivers that set a qualifying time.
CREATE OR REPLACE TABLE mart_teammate_gap AS
WITH q AS (
  SELECT f.race_id, f.constructor_id, f.driver_id, f.best_quali_sec, d.year
  FROM fct_qualifying f JOIN dim_race d USING (race_id)
  WHERE f.best_quali_sec IS NOT NULL AND d.year >= 2010
),
pairs AS (
  SELECT a.year, a.race_id, a.driver_id,
         100.0 * (a.best_quali_sec - b.best_quali_sec) / b.best_quali_sec AS gap_pct
  FROM q a JOIN q b
    ON a.race_id = b.race_id AND a.constructor_id = b.constructor_id AND a.driver_id <> b.driver_id
  QUALIFY count(*) OVER (PARTITION BY a.race_id, a.constructor_id) = 2
)
SELECT p.year, p.driver_id, dr.driver_name,
       count(*)                          AS paired_races,
       round(median(p.gap_pct), 3)       AS median_gap_to_teammate_pct,
       round(100.0 * avg((p.gap_pct < 0)::INT), 1) AS pct_races_ahead
FROM pairs p JOIN dim_driver dr USING (driver_id)
GROUP BY ALL
HAVING count(*) >= 10;

-- 5) Points efficiency: constructor points per race and share of season points.
CREATE OR REPLACE TABLE mart_constructor_season AS
WITH s AS (
  SELECT d.year, r.constructor_id, sum(r.points) AS points, count(DISTINCT r.race_id) AS races,
         count(*) FILTER (WHERE r.finish_position = 1) AS wins,
         count(*) FILTER (WHERE r.finish_position <= 3) AS podiums
  FROM fct_race_result r JOIN dim_race d USING (race_id)
  GROUP BY ALL
)
SELECT s.*, c.constructor_name,
       round(100.0 * points / sum(points) OVER (PARTITION BY year), 2) AS pct_of_season_points,
       rank() OVER (PARTITION BY year ORDER BY points DESC) AS points_rank
FROM s JOIN dim_constructor c USING (constructor_id);
