UV ?= $(HOME)/.local/bin/uv
PY := .venv/bin/python
PORT ?= 8000

.PHONY: setup test demo run chat clean

setup: .venv/.installed

.venv/.installed: pyproject.toml
	test -x $(PY) || $(UV) venv --python 3.11 .venv
	$(UV) pip install --python $(PY) -e ".[dev]"
	@touch $@

test: setup
	$(PY) -m pytest

demo: setup
	TRANSFER_PAL_MODE=mock $(PY) -m transfer_pal.demo

run: setup
	PORT=$(PORT) $(PY) -m uvicorn transfer_pal.app:app --reload --port $(PORT)

chat: setup
	$(PY) -m transfer_pal.cli

clean:
	rm -rf .venv .pytest_cache build dist src/*.egg-info
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
