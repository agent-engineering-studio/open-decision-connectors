# opendata-bdap

Client for BDAP (Banca Dati delle Amministrazioni Pubbliche): municipal budget data.

[BDAP](https://bdap-opendata.rgs.mef.gov.it/) (Banca Dati delle Amministrazioni Pubbliche) publishes the budgets of Italian public bodies. This library fetches municipal budget data for a municipality by ISTAT code.

## Install

```
pip install opendata-bdap
```

## Usage

```python
import asyncio
from opendata_bdap import fetch_bilancio_comune

async def main():
    bilancio = await fetch_bilancio_comune("072021", anno=2023)  # Gioia del Colle
    print(bilancio)

asyncio.run(main())
```

## Development

```
uv sync
uv run ruff check
uv run pytest
```

## Releasing

Pushing a tag `vX.Y.Z` that matches the version in `pyproject.toml` runs
`.github/workflows/release.yml`: tests, build, publication to PyPI through trusted publishing
(no token in the repository) and a GitHub release. It needs, once, a pending publisher on
pypi.org for the project `opendata-bdap`: owner `agent-engineering-studio`, repository
`opendata-bdap`, workflow `release.yml`, environment `pypi`.

## Provenance

Extracted from opendata-ai's `opendata_core.bdap` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
