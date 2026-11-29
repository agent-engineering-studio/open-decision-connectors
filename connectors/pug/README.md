# opendata-pug

Municipal zoning (PUG/PRG) read live from regional CKAN portals.

Municipal zoning plans (PUG/PRG) are published, when at all, as datasets on regional CKAN portals. This library looks the dataset up live through `opendata-ckan`, reads the zone polygons and answers point-in-zone queries. Nothing is stored: official source or "not published".

## Install

```
pip install opendata-pug
```

This package depends on `opendata-ckan` and `opendata-osm`.

## Usage

```python
import asyncio
from opendata_pug import fetch_zoning, zone_at

async def main():
    zoning = await fetch_zoning(comune_nome="Gioia del Colle", base_url="https://dati.puglia.it")
    if zoning is None:
        print("zoning not published")
    else:
        print(zone_at(zoning, 40.79, 16.93))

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
pypi.org for the project `opendata-pug`: owner `agent-engineering-studio`, repository
`opendata-pug`, workflow `release.yml`, environment `pypi`.

## Provenance

Extracted from opendata-ai's `opendata_core.pug` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
