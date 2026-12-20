"""LangGraph incident workflow:
receive -> classify -> [k8s | logs | ci | runbook] (parallel via Send) -> analyze -> reflect
   -> (investigate -> analyze)* -> propose -> notify -> approval(interrupt) -> execute -> verify
"""
import asyncio
import json
import re
from typing import Callable

from langchain.agents import create_agent
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt

from agent import actions
from agent.rag import RunbookStore
from agent.schemas import Classification, Critique, Diagnosis, IncidentState, Proposal

MAX_INVESTIGATIONS = 2


def structured(llm, model):
    """Typed LLM output via tool calling. ChatNVIDIA's default `with_structured_output` sends `guided_json`,
    which newer NIM models reject (400), so bind the schema as a tool and parse the tool call instead."""
    if not hasattr(llm, "bind_tools"):  # test doubles
        return llm.with_structured_output(model)
    from langchain_core.output_parsers.openai_tools import PydanticToolsParser
    return llm.bind_tools([model]) | PydanticToolsParser(tools=[model], first_tool_only=True)
BAD_STATES = ("CrashLoop", "Error", "ImagePull", "ErrImage", "OOMKilled", "Pending", "CreateContainer")


def _text(res) -> str:
    """MCP tool results may be str or a list of content blocks."""
    if isinstance(res, str):
        return res
    if isinstance(res, list):
        return "\n".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in res)
    return str(res)


def _unhealthy(pods_out: str) -> list[str]:
    bad = []
    for line in pods_out.splitlines()[1:]:
        cols = line.split()
        if len(cols) >= 3:
            ready, status = cols[1], cols[2]
            n, d = ready.split("/") if "/" in ready else ("1", "1")
            if n != d or any(s in status for s in BAD_STATES):
                bad.append(cols[0])
    return bad


def _digest(evidence: list[dict], limit: int = 14000) -> str:
    parts = [f"### {e['source']} {e.get('args', '')}\n{e['output']}" for e in evidence]
    return "\n\n".join(parts)[-limit:]


def build_graph(tools: dict, llm, store: RunbookStore | None = None,
                notify: Callable[[dict], None] = print, checkpointer=None):
    store = store or RunbookStore()
    call = lambda name, **kw: tools[name].ainvoke(kw)

    async def run(name: str, **kw) -> dict:
        try:
            out = _text(await call(name, **kw))
        except Exception as e:  # a failing tool must not kill the investigation
            out = f"TOOL ERROR: {e}"
        return {"source": name, "args": kw, "output": out}

    # ---------- classify ----------
    async def classify(state: IncidentState):
        alert = state["alert"]
        extra = ""
        if alert.get("source") == "jenkins":
            log = _text(await call("jenkins_console_log", job=alert["job"], build=int(alert["build"]), tail_lines=40))
            extra = f"\nJenkins console tail:\n{log}"
        c = await structured(llm, Classification).ainvoke(
            f"Classify this production alert for a food-delivery microservice platform.\nAlert: {json.dumps(alert)}{extra}")
        return {"classification": c.model_dump(), "iterations": 0, "evidence": []}

    def fan_out(state: IncidentState):
        return [Send(n, state) for n in ("k8s_evidence", "logs_evidence", "ci_evidence", "runbook_evidence")]

    # ---------- parallel evidence gathering ----------
    async def k8s_evidence(state: IncidentState):
        svc = state["classification"]["service"]
        pods = await run("k8s_get_pods", app=svc) if svc else await run("k8s_get_pods")
        ev = [pods, await run("k8s_get_events")]
        if svc:
            ev.append(await run("k8s_deployment_spec", deployment=svc))
        bad = _unhealthy(pods["output"])[:1]
        if bad:
            ev.append(await run("k8s_describe_pod", pod=bad[0]))
        return {"evidence": ev}

    async def logs_evidence(state: IncidentState):
        svc = state["classification"]["service"]
        if not svc:
            return {"evidence": []}
        return {"evidence": [await run("logs_error_summary", target=f"deployment/{svc}")]}

    async def ci_evidence(state: IncidentState):
        alert, svc = state["alert"], state["classification"]["service"]
        ev = []
        if alert.get("source") == "jenkins":
            ev.append(await run("jenkins_recent_builds", job=alert["job"]))
            ev.append(await run("jenkins_console_log", job=alert["job"], build=int(alert["build"])))
        if svc:
            ev.append(await run("k8s_rollout_history", deployment=svc))
        return {"evidence": ev}

    async def runbook_evidence(state: IncidentState):
        q = f"{state['alert'].get('summary', '')} {state['classification']['summary']}"
        hits = store.search(q, k=3)
        return {"evidence": [{"source": "runbook_search", "args": {"query": q}, "output": json.dumps(hits)[:6000]}]}

    # ---------- analyze / reflect / investigate ----------
    async def analyze(state: IncidentState):
        d = await structured(llm, Diagnosis).ainvoke(
            "You are an on-call SRE. Find the root cause from the evidence only. If evidence is "
            "insufficient say confidence low and category unknown. Use runbook_search hits as guidance.\n\n"
            f"Alert: {json.dumps(state['alert'])}\n\nEvidence:\n{_digest(state['evidence'])}")
        return {"diagnosis": d.model_dump()}

    async def reflect(state: IncidentState):
        c = await structured(llm, Critique).ainvoke(
            "Critique this diagnosis like a skeptical reviewer. Is every claim supported by the evidence? "
            "Would a different cause explain the same facts? Do not demand more evidence than needed.\n\n"
            f"Diagnosis: {json.dumps(state['diagnosis'])}\n\nEvidence:\n{_digest(state['evidence'])}")
        return {"critique": c.model_dump()}

    def after_reflect(state: IncidentState):
        c = state["critique"]
        if not c["sufficient"] and state["iterations"] < MAX_INVESTIGATIONS:
            return "investigate"
        return "propose"

    async def investigate(state: IncidentState):
        """ReAct sub-agent with the read-only tools + runbook search, answering the critic's question."""
        from langchain_core.tools import tool

        @tool
        def runbook_search(query: str) -> str:
            """Search runbooks and past incidents."""
            return json.dumps(store.search(query, k=3))[:5000]

        agent = create_agent(llm, [*tools.values(), runbook_search],
                             system_prompt="You are an SRE investigator. Use the read-only tools to answer the question. "
                                           "Make at most 4 tool calls, then answer. Be brief, quote exact evidence, never guess.")
        q = state["critique"]["investigate"] or state["critique"]["gaps"]
        try:
            res = await agent.ainvoke({"messages": [("user", f"Alert: {json.dumps(state['alert'])}\nQuestion: {q}")]},
                                      {"recursion_limit": 16})
            answer = _text(res["messages"][-1].content) or "investigator returned no answer"
        except Exception as e:  # step limit / tool or model error: keep going with the evidence we already have
            answer = f"investigator stopped early ({type(e).__name__}); no extra evidence collected"
        return {"evidence": [{"source": "investigator", "args": {"question": q}, "output": answer}],
                "iterations": state["iterations"] + 1}

    # ---------- propose (LLM) + deterministic guardrails ----------
    async def propose(state: IncidentState):
        d, alert = state["diagnosis"], state["alert"]
        p = await structured(llm, Proposal).ainvoke(
            "Propose ONE fix following the runbooks. Actions: rollback_deployment (undo last rollout), "
            "restart_deployment (only for transient crashes of a healthy config), retrigger_jenkins "
            "(only transient CI failures), or none (a human must fix it; give manual_steps).\n\n"
            f"Diagnosis: {json.dumps(d)}\nAlert: {json.dumps(alert)}\nEvidence:\n{_digest(state['evidence'], 8000)}")
        p = p.model_dump()
        # --- guardrails the LLM cannot override ---
        why = None
        if d["confidence"] == "low":
            why = "confidence is low"
        elif p["action"] == "retrigger_jenkins" and (d["category"] != "transient" or alert.get("source") != "jenkins"):
            why = "a retry only helps transient CI failures"
        elif p["action"] == "restart_deployment" and d["category"] in ("config", "code"):
            why = "restarting cannot fix a config/code problem"
        elif p["action"] in ("rollback_deployment", "restart_deployment") and p["target"] not in actions.ALLOWED_DEPLOYMENTS:
            why = f"'{p['target']}' is not an allow-listed deployment"
        if why:
            p["manual_steps"].insert(0, f"Auto-fix withheld: {why}.")
            p["action"] = "none"
        return {"proposal": p}

    def notify_node(state: IncidentState):
        notify({"alert": state["alert"], "diagnosis": state["diagnosis"], "proposal": state["proposal"],
                "needs_approval": state["proposal"]["action"] != "none"})
        return {}

    def after_notify(state: IncidentState):
        return "approval" if state["proposal"]["action"] != "none" else END

    # ---------- human in the loop ----------
    def approval(state: IncidentState):
        decision = interrupt({"proposal": state["proposal"], "diagnosis": state["diagnosis"]})
        d = decision.get("decision")
        if d == "approve":
            return Command(goto="execute", update={"decision": decision})
        if d == "investigate":
            return Command(goto="investigate",
                           update={"decision": decision, "critique": {"investigate": decision.get("note", "Look deeper."), "gaps": "", "sufficient": False}})
        return Command(goto=END, update={"decision": decision, "result": "rejected by human; no changes made"})

    async def execute(state: IncidentState):
        p, alert = state["proposal"], state["alert"]
        fn = {"rollback_deployment": lambda: actions.rollback_deployment(p["target"]),
              "restart_deployment": lambda: actions.restart_deployment(p["target"]),
              "retrigger_jenkins": lambda: actions.retrigger_jenkins(p["target"], int(alert.get("build", 0)))}[p["action"]]
        return {"result": await asyncio.to_thread(fn)}

    async def verify(state: IncidentState):
        p = state["proposal"]
        if p["action"] == "retrigger_jenkins":
            return {"verification": {"ok": None, "note": "check the new Jenkins build"}}
        return {"verification": await asyncio.to_thread(actions.verify_deployment, p["target"])}

    g = StateGraph(IncidentState)
    for name, fn in [("classify", classify), ("k8s_evidence", k8s_evidence), ("logs_evidence", logs_evidence),
                     ("ci_evidence", ci_evidence), ("runbook_evidence", runbook_evidence), ("analyze", analyze),
                     ("reflect", reflect), ("investigate", investigate), ("propose", propose),
                     ("notify", notify_node), ("approval", approval), ("execute", execute), ("verify", verify)]:
        g.add_node(name, fn)
    g.add_edge(START, "classify")
    g.add_conditional_edges("classify", fan_out, ["k8s_evidence", "logs_evidence", "ci_evidence", "runbook_evidence"])
    for n in ("k8s_evidence", "logs_evidence", "ci_evidence", "runbook_evidence"):
        g.add_edge(n, "analyze")
    g.add_edge("analyze", "reflect")
    g.add_conditional_edges("reflect", after_reflect, ["investigate", "propose"])
    g.add_edge("investigate", "analyze")
    g.add_edge("propose", "notify")
    g.add_conditional_edges("notify", after_notify, ["approval", END])
    g.add_edge("execute", "verify")
    g.add_edge("verify", END)
    return g.compile(checkpointer=checkpointer or MemorySaver())
