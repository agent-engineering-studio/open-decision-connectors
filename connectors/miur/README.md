# opendata-miur

Connector for MIUR open data: school registry by municipality.

The Italian Ministry of Education (MIUR) publishes the school registry as open data. This library fetches the school endowment of a municipality by ISTAT code. A bundled table maps ISTAT codes to cadastral codes.

## Install

```
pip install opendata-miur
```

## Usage

```python
import asyncio
from opendata_miur import fetch_scuole_comune

async def main():
    scuole = await fetch_scuole_comune("072021")
    print(scuole)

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
pypi.org for the project `opendata-miur`: owner `agent-engineering-studio`, repository
`opendata-miur`, workflow `release.yml`, environment `pypi`.

## Provenance

Extracted from opendata-ai's `opendata_core.miur` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
