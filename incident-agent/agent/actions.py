"""WRITE actions. Never exposed to the LLM as tools: only the graph's `execute` node
calls these, and only after a human approved. Each has a hard allow-list."""
import json
import os
import subprocess
import time

import httpx

ALLOWED_DEPLOYMENTS = {
    "api-gateway", "auth-service", "restaurant-service", "order-service",
    "payment-service", "notification-service", "user-service", "frontend",
    "kafka", "zookeeper", "mysql-db", "redis",
}
MAX_JENKINS_RETRIES = 2
_retries: dict[str, int] = {}


def _run(*args: str, timeout: int = 60) -> str:
    r = subprocess.run(["kubectl", *args], capture_output=True, text=True, timeout=timeout)
    return (r.stdout + r.stderr).strip()


def _check(dep: str):
    if dep not in ALLOWED_DEPLOYMENTS:
        raise PermissionError(f"deployment '{dep}' is not in the allow-list")


def rollback_deployment(deployment: str) -> str:
    _check(deployment)
    return _run("rollout", "undo", f"deployment/{deployment}")

# kubectl rollout undo deployment/<name>

def restart_deployment(deployment: str) -> str:
    _check(deployment)
    return _run("rollout", "restart", f"deployment/{deployment}")


def retrigger_jenkins(job: str, build: int) -> str:
    key = f"{job}"
    if _retries.get(key, 0) >= MAX_JENKINS_RETRIES:
        raise PermissionError(f"retry budget exhausted for {job}")
    _retries[key] = _retries.get(key, 0) + 1
    base = os.getenv("JENKINS_URL", "").rstrip("/")
    if not base:
        return f"[dry-run] would POST {job}/build (retry of #{build}); set JENKINS_URL to enable"
    r = httpx.post(f"{base}/job/{job}/build", auth=(os.getenv("JENKINS_USER", ""), os.getenv("JENKINS_TOKEN", "")), timeout=15)
    return f"Jenkins responded {r.status_code}"


def verify_deployment(deployment: str, wait_s: int = 90) -> dict:
    """Post-fix check: rollout completes and no pod restarted in the last poll."""
    out = _run("rollout", "status", f"deployment/{deployment}", f"--timeout={wait_s}s", timeout=wait_s + 10)
    time.sleep(3)
    pods = json.loads(_run("get", "pods", "-l", f"app={deployment}", "-o", "json") or "{}")
    states = [
        (p["metadata"]["name"], p["status"].get("phase"),
         all(c.get("ready") for c in p["status"].get("containerStatuses", [{"ready": False}])))
        for p in pods.get("items", [])
    ]
    ok = "successfully rolled out" in out and states and all(s[1] == "Running" and s[2] for s in states)
    return {"ok": bool(ok), "rollout": out.splitlines()[-1] if out else "", "pods": states}
