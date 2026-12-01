"""MCP server: Jenkins READ tools (stdio). Real Jenkins when JENKINS_URL is set
(JENKINS_USER / JENKINS_TOKEN), otherwise fixtures in failures/jenkins_fixtures.json."""
import json
import os
from pathlib import Path

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("jenkins")
BASE = os.getenv("JENKINS_URL", "").rstrip("/")
AUTH = (os.getenv("JENKINS_USER", ""), os.getenv("JENKINS_TOKEN", "")) if BASE else None
FIXTURES = Path(__file__).parent.parent / "failures" / "jenkins_fixtures.json"


def _get(path: str) -> httpx.Response:
    r = httpx.get(f"{BASE}{path}", auth=AUTH, timeout=15)
    r.raise_for_status()
    return r


def _fx() -> dict:
    return json.loads(FIXTURES.read_text())


@mcp.tool()
def jenkins_recent_builds(job: str, limit: int = 5) -> str:
    """Recent builds of a job: number, result, time, and the commits/changes in each."""
    if not BASE:
        return json.dumps(_fx().get(job, {}).get("builds", [])[:limit], indent=1)
    data = _get(f"/job/{job}/api/json?tree=builds[number,result,timestamp,changeSet[items[commitId,msg,author[fullName]]]]{{0,{limit}}}").json()
    return json.dumps(data["builds"], indent=1)


@mcp.tool()
def jenkins_console_log(job: str, build: int, tail_lines: int = 80) -> str:
    """Last lines of a build's console output (where the failure message lives)."""
    text = _fx().get(job, {}).get("console", {}).get(str(build), "not found") if not BASE \
        else _get(f"/job/{job}/{build}/consoleText").text
    return "\n".join(text.splitlines()[-tail_lines:])


if __name__ == "__main__":
    mcp.run()
