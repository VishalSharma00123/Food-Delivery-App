"""FastAPI front door. Webhooks start an investigation; a second call approves/rejects."""
import asyncio
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from langgraph.types import Command
from pydantic import BaseModel

from agent.notify import notify
from agent.runtime import make_graph

graph = None
incidents: dict[str, dict] = {}


@asynccontextmanager
async def lifespan(app):
    global graph
    graph = await make_graph(notify=notify)
    yield


app = FastAPI(title="incident-agent", lifespan=lifespan)


async def _run(iid: str, payload):
    cfg = {"configurable": {"thread_id": iid}}
    try:
        await graph.ainvoke(payload, cfg)
        state = await graph.aget_state(cfg)
        incidents[iid]["status"] = "awaiting_approval" if state.next else "done"
        incidents[iid]["state"] = state.values
    except Exception as e:
        incidents[iid].update(status="error", error=str(e))


def _start(alert: dict) -> dict:
    iid = uuid.uuid4().hex[:8]
    incidents[iid] = {"status": "investigating"}
    asyncio.create_task(_run(iid, {"alert": alert}))
    return {"incident_id": iid}


class JenkinsEvent(BaseModel):
    job: str
    build: int
    result: str = "FAILURE"


@app.post("/webhook/jenkins")
async def jenkins_webhook(e: JenkinsEvent):
    if e.result not in ("FAILURE", "UNSTABLE", "ABORTED"):
        return {"ignored": e.result}
    return _start({"source": "jenkins", "job": e.job, "build": e.build,
                   "summary": f"Jenkins job {e.job} build #{e.build} {e.result}"})


@app.post("/webhook/alertmanager")
async def alertmanager(body: dict):
    out = []
    for a in body.get("alerts", []):
        if a.get("status") == "firing":
            ann = a.get("annotations", {})
            out.append(_start({"source": "alertmanager", "labels": a.get("labels", {}),
                               "summary": ann.get("summary") or a.get("labels", {}).get("alertname", "alert")}))
    return out


@app.get("/incidents/{iid}")
async def get_incident(iid: str):
    if iid not in incidents:
        raise HTTPException(404)
    return incidents[iid]


class Decision(BaseModel):
    decision: str  # approve | reject | investigate
    note: str = ""


@app.post("/incidents/{iid}/decision")
async def decide(iid: str, d: Decision):
    if incidents.get(iid, {}).get("status") != "awaiting_approval":
        raise HTTPException(409, "incident is not awaiting approval")
    incidents[iid]["status"] = "executing"
    asyncio.create_task(_run(iid, Command(resume=d.model_dump())))
    return {"ok": True}
