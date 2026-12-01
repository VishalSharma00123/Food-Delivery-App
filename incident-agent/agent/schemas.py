import operator
from typing import Annotated, Literal, Optional, TypedDict

from pydantic import BaseModel, Field


class Classification(BaseModel):
    kind: Literal["jenkins_failure", "runtime_alert"]
    service: str = Field(description="Kubernetes deployment name most likely affected, e.g. order-service. Empty if unknown.")
    summary: str = Field(description="One-line restatement of the problem")


class Diagnosis(BaseModel):
    root_cause: str
    category: Literal["transient", "config", "code", "infrastructure", "unknown"]
    confidence: Literal["low", "medium", "high"]
    target_deployment: str = Field(description="Deployment to act on (may be a dependency, e.g. kafka). Empty if none.")
    evidence: list[str] = Field(description="Short quotes from the gathered evidence that support the root cause")


class Critique(BaseModel):
    sufficient: bool = Field(description="True if every claim in the diagnosis is backed by the evidence")
    gaps: str = Field(description="What is missing or unsupported; empty if sufficient")
    investigate: str = Field(description="A concrete question for the investigator to answer next; empty if sufficient")


class Proposal(BaseModel):
    action: Literal["rollback_deployment", "restart_deployment", "retrigger_jenkins", "none"]
    target: str = Field(description="Deployment name, or Jenkins job name")
    rationale: str
    manual_steps: list[str] = Field(description="What a human should do when action is none, or follow-ups after the action")


class IncidentState(TypedDict, total=False):
    alert: dict
    classification: dict
    evidence: Annotated[list[dict], operator.add]
    iterations: int
    diagnosis: dict
    critique: dict
    proposal: dict
    decision: dict
    result: str
    verification: dict
    report: str
