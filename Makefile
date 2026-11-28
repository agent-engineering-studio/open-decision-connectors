PROJECTS := $(wildcard packages/*) $(wildcard server) $(sort $(wildcard connectors/*))
# `make test-offline`: stessi test con le connessioni di rete bloccate (pytest-socket): un test che esce in rete fallisce.
# Restano ammessi i socket locali (UNIX e 127.0.0.1/::1) per il ciclo degli eventi e per i server di prova.
OFFLINE := --with pytest-socket==0.7.0
OFFLINE_OPTS := --disable-socket --allow-unix-socket --allow-hosts=127.0.0.1,::1
test:
	@fail=; for d in $(PROJECTS); do uv run $(UV_WITH) --directory $$d pytest -q $(PYTEST_OPTS) || fail="$$fail $$d"; done; \
	uv run $(UV_WITH) pytest -q $(PYTEST_OPTS) tools/tests || fail="$$fail tools"; \
	if [ -n "$$fail" ]; then echo "FALLITI:$$fail"; exit 1; fi
test-offline:
	@$(MAKE) --no-print-directory test UV_WITH="$(OFFLINE)" PYTEST_OPTS="$(OFFLINE_OPTS)"
lint:
	uv run ruff check .

.PHONY: test test-offline lint
