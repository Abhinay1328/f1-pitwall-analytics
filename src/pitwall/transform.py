"""Run the silver + gold SQL layers against the DuckDB warehouse."""
import argparse
from pathlib import Path
import duckdb

SQL_DIR = Path(__file__).resolve().parents[2] / "sql"

def run(db: str):
    con = duckdb.connect(db)
    for f in sorted(SQL_DIR.glob("*.sql")):
        con.execute(f.read_text())
        print(f"ran {f.name}")
    for (t,) in con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_name LIKE 'dim_%' OR table_name LIKE 'fct_%' OR table_name LIKE 'mart_%' ORDER BY 1"
    ).fetchall():
        n = con.execute(f"SELECT count(*) FROM {t}").fetchall()[0][0]
        print(f"  {t:<26}{n:>8,}")
    con.close()

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--db", default="data/pitwall.duckdb")
    run(ap.parse_args().db)
