"""MCP server: log search + error-signature summary (stdio). Source: kubectl logs
(swap `_fetch` for Loki / CloudWatch without changing the tool contract)."""
import re
from collections import Counter

from mcp.server.fastmcp import FastMCP
from mcp_servers.kube import kubectl

mcp = FastMCP("logs")

SIGNATURES = {
    "OutOfMemoryError": r"OutOfMemoryError|OOMKilled|Java heap space",
    "ConnectionRefused": r"Connection refused|ConnectException|Connection to .* refused",
    "UnknownHost": r"UnknownHostException|Name or service not known|could not translate host",
    "AuthFailure": r"Access denied for user|Authentication failed|SASL|401 Unauthorized",
    "MissingConfig": r"Could not resolve placeholder|Missing required|APPLICATION FAILED TO START",
    "Timeout": r"[Tt]imed? ?out|TimeoutException",
    "BindOrPort": r"Address already in use|Port \d+ was already in use",
    "ImagePull": r"ImagePullBackOff|ErrImagePull|manifest unknown",
}


def _fetch(target: str, tail: int, previous: bool) -> str:
    args = ["logs", target, f"--tail={tail}"] + (["--previous"] if previous else [])
    out = kubectl(*args)
    if out.startswith("ERROR") and previous:  # no crashed container -> current logs
        out = kubectl("logs", target, f"--tail={tail}")
    return out


@mcp.tool()
def logs_search(target: str, pattern: str, tail: int = 500, previous: bool = False) -> str:
    """Regex-search logs of `deployment/<name>` or a pod. Returns up to 40 matching lines."""
    rx = re.compile(pattern, re.I)
    hits = [l for l in _fetch(target, tail, previous).splitlines() if rx.search(l)]
    return "\n".join(hits[-40:]) or "no matches"


@mcp.tool()
def logs_error_summary(target: str, tail: int = 500, previous: bool = True) -> str:
    """Count known error signatures in recent logs and show one sample line each."""
    text = _fetch(target, tail, previous)
    if text.startswith("ERROR"):
        return text
    counts, sample = Counter(), {}
    for line in text.splitlines():
        for name, rx in SIGNATURES.items():
            if re.search(rx, line):
                counts[name] += 1
                sample.setdefault(name, line.strip()[:300])
    if not counts:
        return "no known error signatures; last lines:\n" + "\n".join(text.splitlines()[-10:])
    return "\n".join(f"{n}: {c}x  e.g. {sample[n]}" for n, c in counts.most_common())


if __name__ == "__main__":
    mcp.run()
