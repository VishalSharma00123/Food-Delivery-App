"""MCP server: read-only Kubernetes tools (stdio)."""
from mcp.server.fastmcp import FastMCP
from mcp_servers.kube import kubectl

mcp = FastMCP("k8s-readonly")


@mcp.tool()
def k8s_get_pods(app: str = "", namespace: str = "default") -> str:
    """List pods (status, restarts, node). Filter by `app` label if given."""
    args = ["get", "pods", "-n", namespace, "-o", "wide"]
    if app:
        args += ["-l", f"app={app}"]
    return kubectl(*args)


@mcp.tool()
def k8s_describe_pod(pod: str, namespace: str = "default") -> str:
    """Describe a pod: container state, last termination reason (OOMKilled...), limits, events."""
    return kubectl("describe", "pod", pod, "-n", namespace)


@mcp.tool()
def k8s_get_events(namespace: str = "default") -> str:
    """Recent cluster events sorted by time."""
    return kubectl("get", "events", "-n", namespace, "--sort-by=.lastTimestamp")


@mcp.tool()
def k8s_get_logs(pod: str, previous: bool = False, tail: int = 150, namespace: str = "default") -> str:
    """Tail a pod's logs. Use previous=true for the last crashed container."""
    args = ["logs", pod, "-n", namespace, f"--tail={tail}"]
    if previous:
        args.append("--previous")
    return kubectl(*args)


@mcp.tool()
def k8s_deployment_spec(deployment: str, namespace: str = "default") -> str:
    """Deployment image, env var names, resource requests/limits and replicas as YAML."""
    return kubectl("get", "deployment", deployment, "-n", namespace, "-o", "yaml")


@mcp.tool()
def k8s_rollout_history(deployment: str, namespace: str = "default") -> str:
    """Revision history of a deployment (what was deployed recently)."""
    return kubectl("rollout", "history", f"deployment/{deployment}", "-n", namespace)


if __name__ == "__main__":
    mcp.run()
