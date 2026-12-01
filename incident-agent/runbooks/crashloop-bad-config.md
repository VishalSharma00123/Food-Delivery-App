# CrashLoopBackOff from bad configuration
Symptoms: CrashLoopBackOff, exit code 1, logs show "Could not resolve placeholder", "APPLICATION FAILED TO START", missing env var or wrong secret key.
## Diagnose
Read previous container logs. Check env/envFrom/secretKeyRef names in the deployment spec against the ConfigMap/Secret.
## Fix
If a recent rollout introduced the bad value: roll back the deployment. A restart does NOT help because the config is still wrong.
Category: config. Action: rollback_deployment.
