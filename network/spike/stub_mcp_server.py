"""M0 gate stub: one read-only MCP tool over streamable HTTP with browser CORS."""
import uvicorn
from mcp.server.fastmcp import FastMCP
from starlette.middleware.cors import CORSMiddleware

mcp = FastMCP("actgrid-stub")


@mcp.tool()
def get_experiment_status(experiment_id: str) -> dict:
    """Retrieve the execution status of an experiment (stub data)."""
    return {"experiment_id": experiment_id, "status": "approved_not_started",
            "runs_completed": 0, "runs_planned": 250, "source": "actgrid-stub"}


app = mcp.streamable_http_app()
app = CORSMiddleware(app, allow_origins=["*"], allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
                     allow_headers=["*"], expose_headers=["mcp-session-id"])

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=9001)
