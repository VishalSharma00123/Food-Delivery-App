# OOMKilled after deploy
Symptoms: pod restarts, last state Terminated reason OOMKilled, exit code 137, java.lang.OutOfMemoryError in logs.
## Diagnose
Compare resources.limits.memory in the deployment spec with the previous revision. A recent deploy that lowered the limit is the usual cause.
## Fix
If a recent rollout lowered memory limits or changed JVM flags: roll back the deployment to the previous revision. If no recent change: raise the limit (needs a code/manifest change, human-owned).
Category: config. Action: rollback_deployment.
