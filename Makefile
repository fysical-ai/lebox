install:
	pip install -e ".[dev]"

install-lerobot:
	pip install -e ".[dev]" -e "./lerobot_strategy_lebox[dev]"

lint:
	ruff check .
	ruff format --check .

fmt:
	ruff check --fix .
	ruff format .

test:
	pytest --cov --cov-report=term

test-lerobot:
	cd lerobot_strategy_lebox && pytest

build:
	rm -rf dist
	python -m build --outdir dist .
	python -m build --outdir dist lerobot_strategy_lebox
	twine check dist/*

check: lint test

.PHONY: install install-lerobot lint fmt test test-lerobot build check
