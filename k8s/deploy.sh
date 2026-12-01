#!/usr/bin/env bash
# Deploy food-delivery stack to the current kubectl context (minikube or kind).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
K8S="$ROOT/k8s"

echo "==> Applying secrets/config + infra"
kubectl apply -f "$K8S/secrets-and-config.yaml"
kubectl apply -f "$K8S/mysql.yaml"
kubectl apply -f "$K8S/redis.yaml"
kubectl apply -f "$K8S/zookeeper.yaml"

echo "==> Waiting for MySQL / Redis / Zookeeper"
kubectl rollout status deployment/mysql-db --timeout=180s
kubectl rollout status deployment/redis --timeout=120s
kubectl rollout status deployment/zookeeper --timeout=120s

echo "==> Applying Kafka"
kubectl apply -f "$K8S/kafka.yaml"
kubectl rollout status deployment/kafka --timeout=180s

echo "==> Applying app services"
kubectl apply -f "$K8S/auth-service.yaml"
kubectl apply -f "$K8S/restaurant-service.yaml"
kubectl apply -f "$K8S/order-service.yaml"
kubectl apply -f "$K8S/payment-service.yaml"
kubectl apply -f "$K8S/notification-service.yaml"
kubectl apply -f "$K8S/user-service.yaml"
kubectl apply -f "$K8S/api-gateway.yaml"
kubectl apply -f "$K8S/frontend.yaml"

echo "==> Waiting for app rollouts"
for d in auth-service restaurant-service order-service payment-service notification-service user-service api-gateway frontend; do
  kubectl rollout status "deployment/$d" --timeout=240s || true
done

echo "==> Pods"
kubectl get pods -o wide
echo "==> Services"
kubectl get svc
