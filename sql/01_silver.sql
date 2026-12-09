-- Silver layer: typed, conformed dimensions and facts built from bronze text tables.

CREATE OR REPLACE MACRO to_sec(t) AS
  CASE WHEN t IS NULL THEN NULL
       WHEN t LIKE '%:%' THEN try_cast(split_part(t, ':', 1) AS DOUBLE) * 60
                              + try_cast(split_part(t, ':', 2) AS DOUBLE)
       ELSE try_cast(t AS DOUBLE) END;

CREATE OR REPLACE TABLE dim_driver AS
SELECT id AS driver_id, name AS driver_name, abbreviation,
       try_cast(dateOfBirth AS DATE) AS date_of_birth,
       nationalityCountryId AS nationality
FROM bronze_drivers;

CREATE OR REPLACE TABLE dim_constructor AS
SELECT id AS constructor_id, name AS constructor_name, countryId AS country
FROM bronze_constructors;

CREATE OR REPLACE TABLE dim_circuit AS
SELECT id AS circuit_id, name AS circuit_name, type AS circuit_type, placeName AS place,
       countryId AS country, try_cast(latitude AS DOUBLE) AS latitude,
       try_cast(longitude AS DOUBLE) AS longitude
FROM bronze_circuits;

CREATE OR REPLACE TABLE dim_race AS
SELECT race_id::INTEGER AS race_id, year::INTEGER AS year, "round"::INTEGER AS round,
       race_date::DATE AS race_date, grand_prix_id, circuit_id,
       try_cast(course_length_km AS DOUBLE) AS course_length_km,
       try_cast(laps_scheduled AS INTEGER) AS laps_scheduled
FROM bronze_races;

-- Retirement reasons are free text (177 distinct values). Classified with ordered regex rules:
--   Incident   = contact / off-track / damage      Mechanical = car or power-unit failure
--   Other      = withdrawals, injury, disqualification, handling, tyres, etc. (reported, not forced into a bucket)
CREATE OR REPLACE MACRO retirement_category(reason) AS
  CASE
    WHEN reason IS NULL THEN NULL
    WHEN regexp_matches(lower(reason), 'accident|collision|spun|spin|damage|puncture|wing|crash') THEN 'Incident'
    WHEN regexp_matches(lower(reason), 'engine|gearbox|suspension|electrical|transmission|brake|clutch|hydraulic|overheat|water|oil|fuel|power|wheel|turbo|ignition|throttle|halfshaft|driveshaft|differential|steering|radiator|exhaust|alternator|injection|magneto|battery|axle|chassis|distributor|vibration|undertray|compressor|spark|mechanical|fire|valve|pump|pressure|cooling|drivetrain|gear') THEN 'Mechanical'
    ELSE 'Other'
  END;

CREATE OR REPLACE TABLE fct_race_result AS
SELECT r.race_id::INTEGER AS race_id, r.driverId AS driver_id, r.constructorId AS constructor_id,
       try_cast(r.position AS INTEGER) AS finish_position,
       CASE WHEN try_cast(r.position AS INTEGER) IS NOT NULL THEN 'Classified' ELSE r.position END AS result_status,
       try_cast(NULLIF(r.gridPosition,'') AS INTEGER) AS grid_position,
       try_cast(r.laps AS INTEGER) AS laps_completed,
       coalesce(try_cast(r.points AS DOUBLE), 0) AS points,
       r.reasonRetired AS reason_retired,
       retirement_category(r.reasonRetired) AS retirement_category,
       (r.sharedCar IS NOT NULL AND lower(r.sharedCar) = 'true') AS shared_car
FROM bronze_race_results r;

CREATE OR REPLACE TABLE fct_qualifying AS
WITH raw AS (
  SELECT q.race_id::INTEGER AS race_id, q.driverId AS driver_id, q.constructorId AS constructor_id,
         try_cast(q.position AS INTEGER) AS quali_position,
         to_sec(q.q1) AS q1_sec, to_sec(q.q2) AS q2_sec, to_sec(q.q3) AS q3_sec,
         to_sec(q.time) AS single_session_sec,
         -- the fastest lap the driver set across the whole qualifying session
         least(to_sec(q.q1), to_sec(q.q2), to_sec(q.q3), to_sec(q.time)) AS raw_best_sec,
         r.year::INTEGER AS year
  FROM bronze_qualifying_results q JOIN bronze_races r USING (race_id)
)
SELECT race_id, driver_id, constructor_id, quali_position, q1_sec, q2_sec, q3_sec, single_session_sec,
       -- Quarantine: from 1990 on, a lap outside 20-300s is a source error (e.g. 1994 Imola "14:57"),
       -- not a real lap. Value is nulled and flagged instead of silently dropped.
       CASE WHEN year >= 1990 AND raw_best_sec NOT BETWEEN 20 AND 300 THEN NULL ELSE raw_best_sec END AS best_quali_sec,
       (year >= 1990 AND raw_best_sec NOT BETWEEN 20 AND 300) AS time_suspect
FROM raw;

CREATE OR REPLACE TABLE fct_pit_stop AS
SELECT race_id::INTEGER AS race_id, driverId AS driver_id, constructorId AS constructor_id,
       try_cast(stop AS INTEGER) AS stop_number, try_cast(lap AS INTEGER) AS lap,
       to_sec(time) AS pit_lane_sec
FROM bronze_pit_stops;
