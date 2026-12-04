# M0 Gate Record: Neuro-SAN / nsDeploy Feasibility

**Date:** 4 December 2026\
**Result:** Passed locally. Public CORS headers will be verified on deployment.\
**Environment:** Windows 11, Python 3.14.2, Node 24.17.0, nsDeploy `main` (shallow clone), `@cognizant-ai-lab/neuro-san` 0.0.6

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | Valid network with at least two agents | Pass | `network/spike/actgrid_spike.hocon`, resolved as 2 agents with front man `cartographer_orchestrator` |
| 2 | Manifest resolves network JSON | Pass | `agent-manifest.json` contains `"hocon": "./actgrid_spike.network.json"` |
| 3 | nsDeploy loads and executes in a browser | Pass, after a local fix | Mock-LLM bundle served at 127.0.0.1:8080; the orchestrator delegated to `experiment_designer` |
| 4 | Agent invokes a registered tool | Pass | The browser called `get_experiment_status` on the stub MCP server (127.0.0.1:9001) cross-origin, and the stub's JSON was returned |
| 5 | Public resources served with correct CORS | Pending deployment | The generated `_headers` sets `Access-Control-Allow-Origin: *` on the manifest, network, links and agent-mcp files. Python's `http.server` does not apply `_headers`; Cloudflare Pages does. |
| 6 | No private API keys exposed | Pass | The manifest holds only a router URL. Key-pattern matches in the bundle are SDK library strings. Visitor keys stay in the browser (BYOK). |

## Findings that affect the design

1.  **Windows build defect in nsDeploy.** `runtime-build/vite.config.mjs` tests module IDs
    with `` `${path.sep}node_modules${path.sep}` ``. Vite uses forward slashes, so on Windows the
    package code lands in the wrong chunk and creates a circular import. The page then fails at
    start-up with `Cannot access 'ExternalAgentParsing' before initialization`. Local fix: test
    with `/[\/]node_modules[\/]/`. This should be reported upstream. Production builds on
    Linux CI are unaffected.
2.  **Consent per tool call.** The runtime asks the visitor to approve each external MCP contact.
    This supports supervised execution (Specification §3.5), but `run_experiment` must still
    enforce approval on the server side; browser consent is not authorisation.
3.  **Static bundles call MCP servers directly.** The Render MCP endpoint therefore needs
    browser CORS. Execution tools must authenticate; read tools may be public.
4.  **The default LLM router is OpenAI-compatible** (`https://api.openai.com/v1`). Visitors' BYOK
    routers must be OpenAI-compatible and permit CORS. This constrains model choice for the
    *agents*, not for the experiment subject model, which runs on the backend.
5.  **The mock LLM passes the user query as the tool argument.** This is expected mock behaviour
    and not a defect in our tools.

## Reproduce

```
cd nsdeploy/runtime-build && npm install --ignore-scripts && npm run build   # with the fix above
python stub_mcp_server.py                                                    # port 9001
PYTHONUTF8=1 python -m nsdeploy actgrid_spike.hocon --static-bundle --mock-llm --out dist-mock
python -m http.server 8080 --directory dist-mock
```

`PYTHONUTF8=1` is required on Windows because the CLI prints Unicode symbols.
