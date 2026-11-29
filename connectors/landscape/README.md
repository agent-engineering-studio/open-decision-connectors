# opendata-landscape

Regional landscape-constraint adapters (Puglia PPTR, Sardegna PPR).

Landscape plans (PPR/PPTR/PTPR) are regional and published on different geoportals. This library provides one adapter per region, all exposing `constraint_at(lat, lon)`; today Puglia (PPTR) and Sardegna (PPR) are implemented, other regions degrade to `None`.

## Install

```
pip install opendata-landscape
```

## Usage

```python
import asyncio
from opendata_landscape import PugliaPPTRClient

async def main():
    async with PugliaPPTRClient() as client:
        constraint = await client.constraint_at(40.79, 16.93)
        print(constraint)  # LandscapeConstraint or None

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
pypi.org for the project `opendata-landscape`: owner `agent-engineering-studio`, repository
`opendata-landscape`, workflow `release.yml`, environment `pypi`.

## Provenance

Extracted from opendata-ai's `opendata_core.landscape` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
