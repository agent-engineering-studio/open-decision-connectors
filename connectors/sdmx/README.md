# opendata-sdmx

Async SDMX 2.1 REST client (ISTAT, Eurostat, OECD).

[SDMX](https://sdmx.org/) 2.1 REST is the statistical exchange standard used by ISTAT, Eurostat and OECD. This library provides an async client with caching and a circuit breaker, plus municipal connectors (welfare, businesses, tourism accommodation).

## Install

```
pip install opendata-sdmx
```

## Usage

```python
import asyncio
from opendata_sdmx import SdmxClient, data_path, df_ref

async def main():
    async with SdmxClient() as client:
        path = data_path(df_ref("IT1", "22_289"))
        data = await client.get_json(path, params={"lastNObservations": 1})
        print(list(data))

asyncio.run(main())
```

## Development

```
uv sync
uv run ruff check
uv run pytest
```

## Provenance

Extracted from opendata-ai's `opendata_core.sdmx` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
