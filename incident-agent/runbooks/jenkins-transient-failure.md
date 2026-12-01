# Jenkins deploy failed: transient vs real
Transient (safe to re-run, max 2 retries): registry 503/429, "connection reset", "TLS handshake timeout", agent went offline, "no space left" on an ephemeral agent.
Not transient (do NOT re-run): compile error, failing test, "rollout status" timeout where pods crash (look at the pods: that is a runtime failure), missing credentials, bad Helm/YAML value.
## Fix
Transient: retrigger_jenkins. Otherwise explain the failing step and the commit that introduced it.
Category: transient or code/config.
