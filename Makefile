.PHONY: setup models sim backend dash pair test bench deck verify

PYTHON ?= python3
VENV ?= edge/.venv
VENV_PY ?= $(VENV)/bin/python
SCENARIO ?=
CLIP ?=
DB ?= edge/data/vault.db

setup:
	$(PYTHON) -m venv $(VENV)
	$(VENV_PY) -m pip install --upgrade pip
	$(VENV_PY) -m pip install -r edge/requirements.txt
	cd backend && npm ci
	cd dashboard && npm ci

models:
	$(VENV_PY) edge/models/get_models.py

sim:
	cd edge && ../$(VENV_PY) -m sentra.main --simulate --camera sim $(if $(SCENARIO),--scenario $(SCENARIO) --demo-person --once,) $(if $(CLIP),--camera file --video $(CLIP),)

backend:
	cd backend && npm start

dash:
	cd dashboard && npm run dev

pair:
	$(VENV_PY) edge/tools/pair_qr.py

test:
	$(VENV_PY) -m pytest edge/tests -v
	cd backend && npm test
	cd dashboard && npm test

bench:
	$(VENV_PY) bench/run_kpis.py && $(VENV_PY) bench/plots.py

deck:
	$(VENV_PY) deck/build_deck.py

verify:
	$(VENV_PY) edge/tools/verify_chain.py $(DB)
