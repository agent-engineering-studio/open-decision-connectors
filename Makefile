PROJECTS := $(wildcard packages/*) $(wildcard server) $(sort $(wildcard connectors/*))
test:
	@fail=; for d in $(PROJECTS); do uv run --directory $$d pytest -q || fail="$$fail $$d"; done; \
	uv run pytest -q tools/tests || fail="$$fail tools"; \
	if [ -n "$$fail" ]; then echo "FALLITI:$$fail"; exit 1; fi
lint:
	uv run ruff check .
