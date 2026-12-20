"""Wires LLM + MCP tools + graph together."""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from langchain_nvidia_ai_endpoints import ChatNVIDIA
from langchain_mcp_adapters.client import MultiServerMCPClient

from agent.graph import build_graph

ROOT = Path(__file__).parent.parent
load_dotenv(ROOT / ".env", override=False)

SERVERS = {
    name: {"transport": "stdio", "command": sys.executable, "args": ["-m", f"mcp_servers.{name}_server"], "cwd": str(ROOT),
           "env": {**os.environ}}
    for name in ("k8s", "logs", "jenkins")
}


async def load_tools() -> dict:
    client = MultiServerMCPClient(SERVERS)
    return {t.name: t for t in await client.get_tools()}


def make_llm():
    """NVIDIA NIM chat model (build.nvidia.com). Requires NVIDIA_API_KEY in .env."""
    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "NVIDIA_API_KEY is missing. Set it in incident-agent/.env "
            "(get a key at https://build.nvidia.com)."
        )
    model = os.getenv("AGENT_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b").strip()
    return ChatNVIDIA(
        model=model,
        api_key=api_key,
        temperature=0,
        max_tokens=4096,
    )


async def  make_graph(notify=print):
    return build_graph(await load_tools(), make_llm(), notify=notify)
