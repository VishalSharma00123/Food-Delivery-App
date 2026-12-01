"""Shared, READ-ONLY kubectl runner. Only allow-listed verbs can ever execute."""
import subprocess

ALLOWED = {("get",), ("describe",), ("logs",), ("rollout", "history"), ("top",)}


def kubectl(*args: str, timeout: int = 20) -> str:
    verb = tuple(args[: 2 if args and args[0] == "rollout" else 1])
    if verb not in ALLOWED:
        raise PermissionError(f"kubectl {' '.join(verb)} is not allowed (read-only server)")
    r = subprocess.run(["kubectl", *args], capture_output=True, text=True, timeout=timeout)
    out = r.stdout if r.returncode == 0 else f"ERROR: {r.stderr.strip()}"
    return out[-12000:]  # keep tool output bounded for the LLM context
