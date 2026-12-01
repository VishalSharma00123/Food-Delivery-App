"""Eval harness: inject each failure, run the agent (auto-approve OFF: only checks the diagnosis/proposal),
score against expected, restore. Pass rate = your portfolio metric.
   uv run python failures/eval.py          (needs NVIDIA_API_KEY + minikube; MODIFIES live deployments)"""
import asyncio
import subprocess
import sys
import time

from agent.runtime import make_graph

CASES = [  # (inject kind, deployment, expected category, expected action)
    ("oom", "order-service", {"config"}, "rollback_deployment"),
    ("badimage", "payment-service", {"config"}, "rollback_deployment"),
    ("badconfig", "user-service", {"config"}, "rollback_deployment"),
]


def sh(*a): return subprocess.run(a, capture_output=True, text=True).stdout


async def main():
    g = await make_graph(notify=lambda p: None)
    passed = 0
    for i, (kind, dep, cats, action) in enumerate(CASES):
        sh(sys.executable, "failures/inject.py", kind, dep)
        time.sleep(40)  # let pods crash
        cfg = {"configurable": {"thread_id": f"eval{i}"}}
        out = await g.ainvoke({"alert": {"source": "eval", "summary": f"{dep} pods failing"}}, cfg)
        ok = out["diagnosis"]["category"] in cats and out["proposal"]["action"] == action
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'} {kind}/{dep}: {out['diagnosis']['root_cause'][:90]} -> {out['proposal']['action']}")
        sh(sys.executable, "failures/inject.py", "restore", dep)
    print(f"\n{passed}/{len(CASES)} passed")

asyncio.run(main())
