# incident-agent: how it works

## 1. The idea in one paragraph
When a Jenkins deploy fails (or a runtime alert fires), a human normally opens Jenkins, Kubernetes and the logs,
forms a theory, looks up the runbook, then rolls back or retries. This service does that investigation
automatically, then posts a diagnosis and a proposed fix. **A human approves before anything is changed.**
It is not a chatbot and not autonomous: it investigates and recommends.

## 2. High-level workflow

```
Jenkins build fails ──POST /webhook/jenkins──▶  FastAPI (agent/api.py)
Alertmanager alert  ──POST /webhook/alertmanager─▶   │ returns incident_id immediately,
                                                      ▼ runs the graph in the background
                         ┌──────────────────── LangGraph (agent/graph.py) ───────────────────┐
                         │ classify (LLM: what/where is the problem?)                         │
                         │    │                                                               │
                         │    ├─▶ k8s_evidence   (pods, events, deployment spec, describe)    │  run in
                         │    ├─▶ logs_evidence  (error-signature summary of pod logs)        │  PARALLEL
                         │    ├─▶ ci_evidence    (Jenkins builds + console log, rollout hist) │  (Send)
                         │    └─▶ runbook_evidence (RAG over runbooks/*.md)                   │
                         │    ▼                                                               │
                         │ analyze (LLM -> Diagnosis: root cause, category, confidence)       │
                         │    ▼                                                               │
                         │ reflect (LLM critic: is every claim backed by evidence?)           │
                         │    ├─ not sufficient & <2 loops ─▶ investigate (ReAct agent) ─▶ analyze
                         │    ▼ sufficient                                                    │
                         │ propose (LLM -> Proposal) + CODE GUARDRAILS that can veto it       │
                         │    ▼                                                               │
                         │ notify (Slack or stdout)                                           │
                         │    ├─ action = none ─▶ END (human fixes it manually)               │
                         │    ▼                                                               │
                         │ approval  ◀── graph PAUSES here (interrupt) ──────────────────┐    │
                         └────────────────────────────────────────────────────────────── │ ───┘
                                                                                          │
   human: POST /incidents/{id}/decision {"decision":"approve|reject|investigate"} ────────┘
                         approve ─▶ execute (rollback / restart / re-trigger Jenkins) ─▶ verify ─▶ END
                         reject  ─▶ END, nothing changed
                         investigate ─▶ back to the investigator with the human's note
```

Worked example (your build 482): Jenkins fails `kubectl rollout status` -> webhook -> classify says
`service=order-service` -> evidence shows pods `OOMKilled`, memory limit dropped 1Gi->128Mi in the latest
revision, runbook "oom-after-deploy" matches -> diagnosis: category `config`, confidence `high` -> proposal
`rollback_deployment order-service` -> you approve -> `kubectl rollout undo` -> verify pods are Ready.

## 3. Code map

| File | Role |
|---|---|
| `agent/api.py` | FastAPI front door: webhooks, status, approve/reject |
| `agent/graph.py` | The LangGraph workflow (all nodes, edges, guardrails) |
| `agent/schemas.py` | Pydantic output models + the graph's state type |
| `agent/runtime.py` | Builds the LLM (NVIDIA) and loads the MCP tools |
| `agent/rag.py` | Runbook search (vector store, BM25 fallback) |
| `agent/actions.py` | The only code that changes anything (write actions) |
| `agent/notify.py` | Posts diagnosis to Slack or stdout |
| `agent/cli.py` | Run an investigation from the terminal |
| `mcp_servers/*.py` | Read-only tools exposed over MCP (k8s, logs, Jenkins) |
| `runbooks/*.md` | Knowledge the agent searches |
| `failures/` | Fixtures, failure injector, eval harness |
| `tests/` | Offline tests with a fake LLM |

## 4. Code walkthrough

### 4.1 `agent/api.py` (FastAPI)
- `lifespan` builds the graph once at startup (`make_graph`) and keeps it in the global `graph`.
- `POST /webhook/jenkins` takes `{job, build, result}`. It ignores `SUCCESS`, otherwise calls `_start(alert)`.
- `_start` makes an `incident_id`, stores `incidents[iid] = {"status": "investigating"}` and launches
  `asyncio.create_task(_run(...))`, so the webhook returns instantly instead of blocking Jenkins.
- `_run` calls `graph.ainvoke(payload, {"configurable": {"thread_id": iid}})`. The `thread_id` is how LangGraph's
  checkpointer remembers this incident. After it returns, `graph.aget_state` tells us if the graph is paused
  (`state.next` non-empty = waiting for approval) or finished.
- `POST /incidents/{id}/decision` resumes the paused graph with `Command(resume={...})`.
  It refuses (409) unless the status is `awaiting_approval`.
- `POST /webhook/alertmanager` does the same for Prometheus-style alerts.
- `GET /incidents/{id}` returns status and the latest state.

### 4.2 `agent/schemas.py`
- `IncidentState` (a `TypedDict`) is the shared memory passed between nodes: `alert`, `classification`,
  `evidence`, `iterations`, `diagnosis`, `critique`, `proposal`, `decision`, `result`, `verification`.
- `evidence: Annotated[list[dict], operator.add]` is a **reducer**. The four parallel evidence nodes each return
  `{"evidence": [...]}` and LangGraph concatenates them instead of overwriting.
- `Classification`, `Diagnosis`, `Critique`, `Proposal` are Pydantic models. The LLM is forced to answer in
  exactly these shapes via `llm.with_structured_output(Model)`, so downstream code gets typed fields, not prose.
  `category` and `action` are `Literal[...]` enums, which is what lets the guardrails be simple `if` checks.

### 4.3 `agent/runtime.py`
- `SERVERS` describes three MCP servers launched as subprocesses over stdio
  (`python -m mcp_servers.k8s_server`, etc.).
- `load_tools()` uses `MultiServerMCPClient(SERVERS).get_tools()` to turn every MCP tool into a LangChain tool,
  returned as `{name: tool}`.
- `make_llm()` returns `ChatNVIDIA` (default `meta/llama-3.3-70b-instruct`, override with `AGENT_MODEL`).
- `load_dotenv` reads `incident-agent/.env` (shell variables win).

### 4.4 `mcp_servers/` (the agent's hands, read-only)
- `kube.py`: one `kubectl()` helper with an **allow-list** (`get`, `describe`, `logs`, `rollout history`, `top`).
  Anything else raises `PermissionError`, so even a bug cannot delete or patch. Output is truncated to 12 kB for
  the LLM's context.
- `k8s_server.py`: tools `k8s_get_pods`, `k8s_describe_pod`, `k8s_get_events`, `k8s_get_logs`,
  `k8s_deployment_spec`, `k8s_rollout_history`. Built with `FastMCP` and the `@mcp.tool()` decorator; the
  docstring becomes the tool description the LLM sees.
- `logs_server.py`: `logs_search` (regex) and `logs_error_summary`, which counts known signatures
  (OutOfMemoryError, ConnectionRefused, UnknownHost, MissingConfig, ImagePull...) with one sample line each.
  The source is `kubectl logs`; swapping in Loki or CloudWatch only changes `_fetch`.
- `jenkins_server.py`: `jenkins_recent_builds` and `jenkins_console_log`. If `JENKINS_URL` is set it calls the
  real Jenkins JSON API with basic auth; otherwise it reads `failures/jenkins_fixtures.json`.

### 4.5 `agent/graph.py` (the core)
`build_graph(tools, llm, store, notify, checkpointer)` builds a `StateGraph` over `IncidentState`.

1. **classify**: for Jenkins alerts it first fetches the console tail, then asks the LLM for a `Classification`
   (the affected deployment name, one-line summary).
2. **fan_out** (`add_conditional_edges` returning a list of `Send`): LangGraph runs the four evidence nodes in
   the same step, in parallel.
   - `k8s_evidence`: pods for the service, cluster events, deployment spec, and `describe` on the first
     unhealthy pod (`_unhealthy()` parses READY/STATUS columns).
   - `logs_evidence`: `logs_error_summary` on `deployment/<svc>`.
   - `ci_evidence`: Jenkins builds + console log (Jenkins alerts only) and `k8s_rollout_history`.
   - `runbook_evidence`: RAG search using the alert text.
   Every call goes through `run()`, which catches exceptions and records `TOOL ERROR`, so one broken tool does
   not kill the investigation.
3. **analyze**: the LLM gets the alert plus `_digest(evidence)` and must return a `Diagnosis` using only the
   evidence; if unsure it must say `confidence=low`.
4. **reflect** (the Reflection pattern from the course): a second LLM call plays skeptical reviewer and returns
   a `Critique(sufficient, gaps, investigate)`. `after_reflect` routes to **investigate** when it is not
   sufficient and `iterations < MAX_INVESTIGATIONS (2)`, else to **propose**.
5. **investigate**: a ReAct agent (`create_agent`) given all the MCP tools plus a `runbook_search` tool. It
   answers the critic's question, its answer is appended to `evidence`, `iterations` is incremented, and the
   graph loops back to **analyze**.
6. **propose**: the LLM returns a `Proposal` (`rollback_deployment`, `restart_deployment`,
   `retrigger_jenkins`, or `none`). Then **code guardrails override it**:
   - confidence `low` -> `none`
   - `retrigger_jenkins` only for `transient` failures that came from Jenkins
   - `restart_deployment` never for `config`/`code` problems (it would just crash again)
   - rollback/restart only on allow-listed deployments
   When a guardrail fires, the action becomes `none` and "Auto-fix withheld: <reason>" is added to the manual steps.
7. **notify**: calls `notify(...)`. It is its own node on purpose: when a graph resumes after `interrupt`, the
   interrupted node re-runs from its first line, so side effects like posting to Slack must not live there.
8. **approval**: `interrupt({...})` freezes the graph and saves state in the checkpointer (`MemorySaver`).
   On resume it reads the human's decision and returns `Command(goto=...)`: approve -> `execute`,
   investigate -> `investigate` (with the human's note as the question), reject -> `END`.
9. **execute**: runs the chosen function from `actions.py` in a worker thread.
10. **verify**: for k8s actions, runs `rollout status` then checks every pod is Running and Ready.
    For a Jenkins retry it just tells you to check the new build.

### 4.6 `agent/actions.py` (the only write path)
`rollback_deployment` (`kubectl rollout undo`), `restart_deployment` (`rollout restart`) and `retrigger_jenkins`
(POST `/job/<job>/build`, or a dry-run message if `JENKINS_URL` is unset). These are **not** MCP tools and the
LLM never sees them. Only the `execute` node calls them, after approval. Hard limits: a deployment allow-list
and a retry budget of 2 per job.

### 4.7 `agent/rag.py`
`RunbookStore` loads `runbooks/*.md`. With `NVIDIA_API_KEY` it embeds them with NVIDIA embeddings into an
in-memory vector store (search by meaning). Without a key it uses BM25 keyword scoring so tests still work.
`search(query, k)` returns `{source, score, text}` for the top matches.

### 4.8 Supporting pieces
- `notify.py`: formats root cause, evidence, proposal and posts to `SLACK_WEBHOOK_URL`, else prints.
- `cli.py`: runs the same graph locally and asks "approve / reject / investigate" in the terminal.
- `failures/inject.py` breaks a deployment on purpose (low memory limit, bad image tag, bad secret key);
  `failures/eval.py` injects each failure, runs the agent and scores diagnosis + proposal (the pass rate).
- `tests/test_graph_offline.py` uses a scripted fake LLM and fake tools to prove: nothing changes before
  approval, approve executes, reject changes nothing, each guardrail forces manual mode, and `kubectl` write
  verbs are blocked.

## 5. Safety model (why it is trustworthy)
1. The LLM only has read-only tools; write functions are not exposed to it.
2. `kubectl` helper allow-lists read verbs and raises on anything else.
3. Guardrails in plain Python can veto the LLM's proposal.
4. A human must approve through `interrupt` before `execute` ever runs.
5. Allow-listed deployments, capped retries, and a post-fix verify step.

## 6. Current limitations
- `MemorySaver` and the `incidents` dict live in memory: a restart loses pending incidents (use a SQLite or
  Postgres checkpointer for real use).
- Each MCP tool call starts a fresh subprocess, which is simple but slow.
- Jenkins data is fixtures until `JENKINS_URL`, `JENKINS_USER`, `JENKINS_TOKEN` are set.
- The offline tests use a fake LLM. Real-model quality depends on the NVIDIA model you choose; structured output
  needs a model that supports tool calling.
- The Slack message has no buttons yet; approval is via the API or CLI.
- Prompts have not been tuned against real failures; use `failures/eval.py` to measure and iterate.
