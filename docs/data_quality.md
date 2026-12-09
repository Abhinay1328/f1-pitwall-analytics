# Data quality log

Every rule below is enforced in `tests/test_quality.py` or in the silver SQL. Each one was found by running
the tests against the real data, not assumed up front.

| Finding | Where | Handling |
|---|---|---|
| Shared drives (1950-57) give two drivers P1 / the same driver twice in one race | `fct_race_result` | Flagged `shared_car`; excluded from winner-count test |
| A driver listed twice in a race after a car switch (1952, 1976, 1978) | source | Uniqueness test enforced for 1980+; exceptions documented |
| 2014 Abu Dhabi double-points finale (winner scored 50) | `points` | Points bound is 26, or 50 for 2014 |
| Pit "times" over 600s (500 rows) are red-flag stops - the clock keeps running while the field waits in the pit lane | `fct_pit_stop` | Kept raw; gold marts use clean stops only (12-45s); test caps their share at 3% |
| Three impossible qualifying laps from 1994-95 (e.g. Imola 1994 "14:57") | `fct_qualifying` | Quarantined: value nulled, `time_suspect = true`, not silently dropped |
| 1950s Nordschleife laps legitimately exceed 5 minutes | `fct_qualifying` | Plausibility bounds only apply from 1990 |
| 177 distinct free-text retirement reasons | `retirement_category()` | Ordered regex rules -> Mechanical / Incident / Other. Initial exact-match version left ~2,000 mechanical failures (Ignition, Halfshaft, Oil pressure...) in "Other" and understated older seasons; rules now explain 94% and a test guards drift |
| 284 classified finishers with no grid position | `fct_race_result` | Excluded from positions-gained metric (`grid_position > 0`) |
