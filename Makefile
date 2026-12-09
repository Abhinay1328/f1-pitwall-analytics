F1DB_DIR ?= ../f1db/f1db/src/data
PY = PYTHONPATH=src python3

.PHONY: all clone ingest transform test dashboard strategy clean
all: ingest transform test dashboard

clone:  ## fetch the source data (F1DB, CC BY 4.0)
	git clone --depth 1 https://github.com/f1db/f1db ../f1db

ingest:  ## bronze: YAML -> raw DuckDB tables
	$(PY) -m pitwall.ingest --src $(F1DB_DIR) --db data/pitwall.duckdb

transform:  ## silver + gold SQL layers
	$(PY) -m pitwall.transform --db data/pitwall.duckdb

test:  ## data-quality contract
	python3 -m pytest -q tests

dashboard:  ## interactive dashboard + findings.json
	$(PY) -m pitwall.analysis

strategy:  ## needs network: make strategy YEAR=2025 GP=Monza
	$(PY) -m pitwall.stratcli --year $(YEAR) --gp "$(GP)" --db data/pitwall.duckdb

clean:
	rm -f data/pitwall.duckdb reports/dashboard.html reports/findings.json
