# incident-agent

AI on-call assistant for the food-delivery platform. A Jenkins failure webhook or a runtime alert triggers an
investigation (k8s + logs + Jenkins via **MCP servers**, runbooks via **RAG**) orchestrated as a **LangGraph**;
a human approves before anything changes.

```
alert -> classify -> [k8s | logs | ci | runbook] (parallel Send) -> analyze -> reflect
      -> (investigate ReAct agent -> analyze)* -> propose (+guardrails) -> notify -> approval(interrupt)
      -> execute -> verify
```

| Part | File | Course section |
|---|---|---|
| MCP servers (k8s read-only, logs, Jenkins) | `mcp_servers/` | 17-19 |
| MCP client (`MultiServerMCPClient`) | `agent/runtime.py` | 19 |
| Graph, state, conditional edges, Send, interrupt | `agent/graph.py` | 13 |
| Reflection (critic loop) | `reflect` node | 14-15 |
| ReAct tool-calling investigator | `investigate` node | 3-8 |
| Runbook RAG (BM25; swap for Chroma/FAISS) | `agent/rag.py`, `runbooks/` | 9-10, 16 |
| Production: API, Docker, k8s, tracing | `agent/api.py`, `Dockerfile`, `../k8s/incident-agent.yaml` | 12 |

Safety: write actions (`agent/actions.py`) are NOT tools the LLM can see; only `execute` runs them, after approval,
against an allow-list. Code guardrails override the LLM (no restart for config bugs, no retry for non-transient CI
failures, low confidence = manual only, max 2 Jenkins retries).

```bash
cp .env.example .env            # add NVIDIA_API_KEY (build.nvidia.com)
uv sync
uv run pytest                   # offline tests, no key/cluster needed
uv run python -m agent.cli "kafka pod is in Error state"
uv run python -m agent.cli --jenkins food-delivery-pipeline 482      # uses fixtures unless JENKINS_URL set
uv run uvicorn agent.api:app --port 8090                           # webhooks
curl -XPOST localhost:8090/webhook/jenkins -H 'content-type: application/json' -d '{"job":"food-delivery-pipeline","build":482}'
curl -XPOST localhost:8090/incidents/<id>/decision -H 'content-type: application/json' -d '{"decision":"approve"}'
uv run python failures/eval.py  # injects failures into minikube and scores the agent
```
Jenkins `Jenkinsfile`: `post { failure { sh "curl -XPOST http://incident-agent:8090/webhook/jenkins -H 'content-type: application/json' -d '{\"job\":\"${JOB_NAME}\",\"build\":${BUILD_NUMBER}}'" } }`
