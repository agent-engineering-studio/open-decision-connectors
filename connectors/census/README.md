# opendata-census

Connectors for municipal census data from 8milaCensus (housing, education, labour, welfare).

[8milaCensus](https://8milacensus.it/) exposes census indicators for every Italian municipality. This library fetches the housing, education, labour and welfare indicators of a municipality by ISTAT code.

## Install

```
pip install opendata-census
```

## Usage

```python
import asyncio
from opendata_census import fetch_casa_comune, fetch_lavoro_comune

async def main():
    casa = await fetch_casa_comune("072021")
    lavoro = await fetch_lavoro_comune("072021")
    print(casa, lavoro)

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
pypi.org for the project `opendata-census`: owner `agent-engineering-studio`, repository
`opendata-census`, workflow `release.yml`, environment `pypi`.

## Provenance

Extracted from opendata-ai's `opendata_core.census` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
