"""Inject / restore failures on the local minikube cluster (modifies live deployments!).
   uv run python failures/inject.py oom order-service     # memory limit 64Mi
   uv run python failures/inject.py badconfig user-service # secretKeyRef to a missing key
   uv run python failures/inject.py badimage payment-service
   uv run python failures/inject.py restore order-service  # rollout undo"""
import json
import subprocess
import sys

PATCHES = {
    "oom": lambda d: {"spec": {"template": {"spec": {"containers": [{"name": d, "resources": {"limits": {"memory": "64Mi"}}}]}}}},
    "badimage": lambda d: {"spec": {"template": {"spec": {"containers": [{"name": d, "image": f"food-delivery/{d}:does-not-exist"}]}}}},
    "badconfig": lambda d: {"spec": {"template": {"spec": {"containers": [{"name": d, "env": [
        {"name": "JWT_SECRET", "valueFrom": {"secretKeyRef": {"name": "app-secrets", "key": "missing-key"}}}]}]}}}},
}

kind, dep = sys.argv[1], sys.argv[2]
cmd = (["kubectl", "rollout", "undo", f"deployment/{dep}"] if kind == "restore"
       else ["kubectl", "patch", f"deployment/{dep}", "-p", json.dumps(PATCHES[kind](dep))])
print(subprocess.run(cmd, capture_output=True, text=True).stdout)
