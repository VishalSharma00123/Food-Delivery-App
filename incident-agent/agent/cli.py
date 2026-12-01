"""Interactive local run:  uv run python -m agent.cli "order-service CrashLoopBackOff"
                           uv run python -m agent.cli --jenkins deploy-food-delivery 482"""
import argparse
import asyncio
import json

from langgraph.types import Command

from agent.notify import notify
from agent.runtime import make_graph


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("summary", nargs="?", default="")
    ap.add_argument("--jenkins", nargs=2, metavar=("JOB", "BUILD"))
    ap.add_argument("--yes", action="store_true", help="auto-approve (tests only)")
    a = ap.parse_args()
    alert = ({"source": "jenkins", "job": a.jenkins[0], "build": int(a.jenkins[1]),
              "summary": f"Jenkins job {a.jenkins[0]} build #{a.jenkins[1]} FAILURE"} if a.jenkins
             else {"source": "cli", "summary": a.summary})
    g = await make_graph(notify=notify)
    cfg = {"configurable": {"thread_id": "cli"}}
    out = await g.ainvoke({"alert": alert}, cfg)
    while (await g.aget_state(cfg)).next:
        ans = "approve" if a.yes else input("[approve / reject / investigate <note>] > ").strip()
        decision, _, note = ans.partition(" ")
        out = await g.ainvoke(Command(resume={"decision": decision, "note": note}), cfg)
    print(json.dumps({k: out.get(k) for k in ("result", "verification")}, indent=2, default=str))


asyncio.run(main())
