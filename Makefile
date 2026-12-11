PY ?= python3
VENV := .venv
BIN := $(VENV)/bin
HOST ?= 127.0.0.1
PORT ?= 8000

.PHONY: setup run snapshot refresh test clean

$(BIN)/uvicorn: requirements.txt
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -r requirements.txt
	@touch $@

setup: $(BIN)/uvicorn  ## create .venv and install the API dependencies

run: setup  ## start the API + map page at http://127.0.0.1:8000
	$(BIN)/uvicorn aquasense.api.app:app --reload --host $(HOST) --port $(PORT)

snapshot:  ## terminal snapshot of one site (SITE=USGS-04193500 to change it)
	$(PY) scripts/snapshot.py $(SITE)

refresh: setup  ## one scheduler pass over watched sites
	$(BIN)/python -m aquasense.scheduler --once

test:  ## offline unit tests (no network)
	$(PY) -m unittest discover -s tests -v

clean:  ## delete the HTTP cache and the local database
	rm -rf data/cache data/*.sqlite*
