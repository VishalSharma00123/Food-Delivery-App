# Dependency down (Kafka, MySQL, Redis)
Symptoms: service logs "Connection refused", "UnknownHostException", "Broker may not be available", readiness failing while the dependency pod is not Ready.
## Diagnose
Find the dependency pod (kafka, zookeeper, mysql-db, redis) and read ITS logs and events. Fix the dependency first; dependents recover on their own.
## Fix
Restart the dependency deployment if it crashed transiently. If it crashes repeatedly (exit code 1 on start), read its previous logs: stale zookeeper state or bad advertised listeners need a human.
Category: infrastructure. Action: restart_deployment on the dependency, or none (manual).
