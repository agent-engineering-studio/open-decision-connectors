# opendata-sin-sir

Client for ISPRA MOSAICO contaminated sites (SIN-SIR).

[ISPRA MOSAICO](https://mosaico.isprambiente.it/) publishes contaminated sites: national interest sites (SIN) and regional remediation procedures (SIR). This library answers whether a point or municipality is affected.

## Install

```
pip install opendata-sin-sir
```

## Usage

```python
import asyncio
from opendata_sin_sir import SinSirClient

async def main():
    async with SinSirClient() as client:
        info = await client.contamination_at(40.79, 16.93, cod_comune="072021")
        print(info)  # ContaminationInfo or None

asyncio.run(main())
```

## Development

```
uv sync
uv run ruff check
uv run pytest
```

## Provenance

Extracted from opendata-ai's `opendata_core.sin_sir` at commit 71c8346.

## License

MIT. See [LICENSE](LICENSE).
