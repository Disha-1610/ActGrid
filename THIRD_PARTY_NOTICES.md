# Third-Party Notices

ActGrid's own source code is released under the MIT Licence (`LICENSE`). The published website also redistributes the third-party components below.

## nsDeploy browser runtime (modified)

| Item | Value |
|---|---|
| Component | nsDeploy browser runtime, served at `/agents/runtime/` |
| Source | `https://github.com/cognizant-ai-lab/nsdeploy` |
| Version | Commit `1a3d3ba8241b01c308ca519c2594db7c04d9a6db` |
| Licence | Apache License, Version 2.0. A copy is shipped as `/agents/runtime/LICENSE.txt`. |
| Modifications | ActGrid applies `patches/nsdeploy/0001-actgrid-runtime-fixes.patch`. Every changed line is marked `ACTGRID PATCH`. The changes are described in `patches/nsdeploy/README.md`. |

The modified files are distributed under the Apache License, Version 2.0. ActGrid's MIT Licence does not apply to them.

## Website dependencies

The website bundle (`web/`) includes React and React DOM (MIT Licence). Exact versions are pinned in `web/package.json` and `web/package-lock.json`.

## Python dependencies

The API depends on pydantic, FastAPI, Uvicorn and the MCP Python SDK. These are installed from PyPI under their own licences and are not redistributed in this repository. Version ranges are in `pyproject.toml`.
