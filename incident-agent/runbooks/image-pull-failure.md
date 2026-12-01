# ImagePullBackOff / ErrImagePull
Symptoms: pod stuck in ImagePullBackOff, event "manifest unknown" or "pull access denied".
## Diagnose
Check the image tag in the deployment spec. A typo or a tag that was never built is a config problem; a registry 5xx or rate limit is transient.
## Fix
Bad tag after a rollout: roll back the deployment. Registry 503/429/timeouts: wait and retry (restart the deployment or re-run the Jenkins build).
Category: config (bad tag) or transient (registry outage).
