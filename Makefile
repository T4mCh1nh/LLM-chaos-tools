# Run from WSL2 / Linux. On plain Windows, run the commands after each target by hand.
COMPOSE := docker compose -f deploy/compose/docker-compose.yml --env-file .env

.PHONY: help setup lint fmt test test-slow coverage test-gpu test-k8s docs docs-check stack-up stack-down stack-logs stack-check clean

help:  ## List targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

setup:  ## Install the dev environment (control plane, no GPU deps)
	uv sync

lint:  ## Ruff lint + format check + mypy + import layering (docs/03 "Layering rules")
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run mypy scripts/check_layers.py scripts/check_citations.py
	uv run mypy --strict benchmarks/analysis/
	uv run python scripts/check_layers.py

fmt:  ## Auto-format and auto-fix
	uv run ruff format .
	uv run ruff check --fix .

test:  ## CPU tests (unit + integration), without the slow timing tests
	uv run pytest -m "not gpu and not k8s and not slow"

test-slow:  ## Timing tests (proxy overhead, NFR-03): run on the Linux lab box, not in CI
	uv run pytest -m slow

coverage:  ## Coverage gates (ADR-0007): 100 % branch coverage of the lab guard
	uv run pytest tests/unit/safety --cov --cov-report=
	uv run coverage report --include="*/llm_chaos/safety/guard.py" --fail-under=100

test-gpu:  ## GPU tests: needs a GPU, vLLM and LLMCHAOS_LAB_MODE=1
	uv run pytest -m gpu

test-k8s:  ## k8s tests: needs a lab cluster
	uv run pytest -m k8s

docs:  ## Build the HTML docs into docs/site/
	uv run scripts/build_docs.py

docs-check:  ## Fail if docs/site/ is out of date or citations disagree with docs/references.bib
	uv run scripts/build_docs.py --check
	uv run python scripts/check_citations.py

stack-up:  ## Start the local lab stack (vLLM + Prometheus + Grafana + DCGM exporter)
	$(COMPOSE) up -d

stack-down:  ## Stop the local lab stack
	$(COMPOSE) down

stack-logs:  ## Follow the stack logs
	$(COMPOSE) logs -f --tail=100

stack-check:  ## Check that every Prometheus target is UP and Grafana has its datasource (LC-004)
	scripts/stack_check.sh

clean:  ## Remove caches (keeps runs/)
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov dist build
