"""Bronze layer: parse the F1DB YAML source files into flat raw tables in DuckDB.

Usage: python -m pitwall.ingest --src <path to f1db/src/data> --db data/pitwall.duckdb
"""
from __future__ import annotations
import argparse, re
from pathlib import Path
import duckdb, pandas as pd, yaml

try:
    Loader = yaml.CSafeLoader
except AttributeError:  # pragma: no cover
    Loader = yaml.SafeLoader

def load(path: Path):
    with open(path, encoding="utf-8") as f:
        return yaml.load(f, Loader=Loader)

def to_seconds(v) -> float | None:
    """'1:31.234' -> 91.234 ; '36.604' -> 36.604 ; None/garbage -> None."""
    if v is None:
        return None
    s = str(v).strip()
    m = re.fullmatch(r"(?:(\d+):)?(?:(\d+):)?(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    a, b, c = m.groups()
    parts = [float(x) for x in (a, b, c) if x is not None]
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return secs

SESSION_FILES = {
    "race_results": "race-results.yml",
    "qualifying_results": "qualifying-results.yml",
    "starting_grid": "starting-grid-positions.yml",
    "pit_stops": "pit-stops.yml",
    "fastest_laps": "fastest-laps.yml",
}

def collect(src: Path) -> dict[str, pd.DataFrame]:
    out: dict[str, list[dict]] = {k: [] for k in SESSION_FILES}
    races: list[dict] = []
    for season_dir in sorted((src / "seasons").iterdir()):
        year = int(season_dir.name)
        for race_dir in sorted((season_dir / "races").glob("*")):
            meta = load(race_dir / "race.yml")
            races.append({
                "race_id": meta["id"], "year": year, "round": meta["round"],
                "race_date": meta["date"], "grand_prix_id": meta["grandPrixId"],
                "official_name": meta.get("officialName"),
                "circuit_id": meta["circuitId"],
                "course_length_km": meta.get("courseLength"),
                "laps_scheduled": meta.get("laps"),
                "qualifying_format": meta.get("qualifyingFormat"),
            })
            for table, fname in SESSION_FILES.items():
                p = race_dir / fname
                if not p.exists():
                    continue
                for row in load(p) or []:
                    row = dict(row)
                    row["race_id"] = meta["id"]
                    out[table].append(row)
    frames = {"races": pd.DataFrame(races)}
    for k, rows in out.items():
        frames[k] = pd.DataFrame(rows)
    return frames

def collect_dims(src: Path) -> dict[str, pd.DataFrame]:
    def rows(folder, cols):
        recs = []
        for p in sorted((src / folder).glob("*.yml")):
            d = load(p)
            recs.append({c: d.get(c) for c in cols})
        return pd.DataFrame(recs)
    return {
        "drivers": rows("drivers", ["id", "name", "abbreviation", "dateOfBirth", "nationalityCountryId"]),
        "constructors": rows("constructors", ["id", "name", "fullName", "countryId"]),
        "circuits": rows("circuits", ["id", "name", "fullName", "type", "placeName", "countryId", "latitude", "longitude"]),
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, type=Path)
    ap.add_argument("--db", default="data/pitwall.duckdb", type=Path)
    a = ap.parse_args()
    a.db.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(a.db))
    tables = {**collect(a.src), **collect_dims(a.src)}
    for name, df in tables.items():
        # Bronze keeps everything as raw text; typing happens in the silver layer.
        df = df.astype("string")
        con.register("_df", df)
        con.execute(f"CREATE OR REPLACE TABLE bronze_{name} AS SELECT * FROM _df")
        con.unregister("_df")
        n = con.execute(f"SELECT count(*) FROM bronze_{name}").fetchall()[0][0]
        print(f"bronze_{name:<20} {n:>8,} rows")
    con.close()

if __name__ == "__main__":
    main()
