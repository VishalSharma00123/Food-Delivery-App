"""Offline tests: scripted fake LLM + fake tools. Verifies wiring, guardrails and the approval gate
without network, cluster or API key."""
import pytest
from langgraph.types import Command

from agent import actions
from agent.graph import build_graph, _unhealthy
from agent.rag import RunbookStore
from agent.schemas import Classification, Critique, Diagnosis, Proposal


class FakeLLM:
    def __init__(self, proposal: Proposal, category="config", confidence="high"):
        self.out = {
            Classification: Classification(kind="runtime_alert", service="order-service", summary="order-service crashing"),
            Diagnosis: Diagnosis(root_cause="memory limit 64Mi -> OOMKilled", category=category, confidence=confidence,
                                 target_deployment="order-service", evidence=["OOMKilled"]),
            Critique: Critique(sufficient=True, gaps="", investigate=""),
            Proposal: proposal,
        }

    def with_structured_output(self, schema):
        out = self.out[schema]

        class R:
            async def ainvoke(_, _msg):
                return out
        return R()


class T:
    def __init__(self, text): self.text = text
    async def ainvoke(self, kw): return self.text


TOOLS = {n: T("NAME READY STATUS\norder-service-x 0/1 CrashLoopBackOff") for n in [
    "k8s_get_pods", "k8s_get_events", "k8s_deployment_spec", "k8s_describe_pod", "k8s_rollout_history",
    "logs_error_summary", "jenkins_recent_builds", "jenkins_console_log"]}
ALERT = {"source": "cli", "summary": "order-service CrashLoopBackOff"}


def graph(proposal, calls, **kw):
    actions.rollback_deployment = lambda d: calls.append(("rollback", d)) or "ok"
    actions.verify_deployment = lambda d: {"ok": True}
    sent = []
    return build_graph(TOOLS, FakeLLM(proposal, **kw), store=RunbookStore(use_vectors=False), notify=sent.append), sent


def P(action, target="order-service"):
    return Proposal(action=action, target=target, rationale="r", manual_steps=[])


async def test_nothing_changes_before_approval():
    calls = []
    g, sent = graph(P("rollback_deployment"), calls)
    cfg = {"configurable": {"thread_id": "t1"}}
    await g.ainvoke({"alert": ALERT}, cfg)
    assert calls == [] and (await g.aget_state(cfg)).next == ("approval",)
    assert sent[0]["needs_approval"]


async def test_approve_executes_and_verifies():
    calls = []
    g, _ = graph(P("rollback_deployment"), calls)
    cfg = {"configurable": {"thread_id": "t2"}}
    await g.ainvoke({"alert": ALERT}, cfg)
    out = await g.ainvoke(Command(resume={"decision": "approve"}), cfg)
    assert calls == [("rollback", "order-service")] and out["verification"]["ok"]


async def test_reject_changes_nothing():
    calls = []
    g, _ = graph(P("rollback_deployment"), calls)
    cfg = {"configurable": {"thread_id": "t3"}}
    await g.ainvoke({"alert": ALERT}, cfg)
    out = await g.ainvoke(Command(resume={"decision": "reject"}), cfg)
    assert calls == [] and "rejected" in out["result"]


@pytest.mark.parametrize("proposal,kw", [
    (P("restart_deployment"), {"category": "config"}),            # restart can't fix config
    (P("retrigger_jenkins", "deploy"), {"category": "config"}),   # retry only transient + jenkins alert
    (P("rollback_deployment"), {"confidence": "low"}),            # low confidence -> human
    (P("rollback_deployment", "prod-db"), {}),                    # not allow-listed
])
async def test_guardrails_force_manual(proposal, kw):
    calls = []
    g, sent = graph(proposal, calls, **kw)
    out = await g.ainvoke({"alert": ALERT}, {"configurable": {"thread_id": f"g{id(proposal)}"}})
    assert out["proposal"]["action"] == "none" and calls == [] and not sent[0]["needs_approval"]


def test_unhealthy_parser():
    assert _unhealthy("NAME READY STATUS R\nok 1/1 Running 0\nbad 0/1 Error 3\ncl 1/1 CrashLoopBackOff 9") == ["bad", "cl"]


def test_kubectl_readonly_allowlist():
    from mcp_servers.kube import kubectl
    with pytest.raises(PermissionError):
        kubectl("delete", "pod", "x")
    with pytest.raises(PermissionError):
        kubectl("rollout", "undo", "deployment/x")
