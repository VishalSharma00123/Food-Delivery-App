# Past incident: order-service OOM after memory limit cut (build 482)
Root cause: manifest change lowered order-service memory limit from 1Gi to 128Mi; Spring Boot JVM needs ~300Mi. Pods OOMKilled within seconds of start. Resolution: kubectl rollout undo deployment/order-service, then fix the manifest in a PR. Verified: pods Running 1/1, restarts stopped.
