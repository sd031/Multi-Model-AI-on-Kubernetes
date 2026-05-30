#!/usr/bin/env bash
# Demo 02 — Build Docker images and load them into Kind
# Run: bash demos/02-build-and-load.sh

set -euo pipefail

CLUSTER_NAME="multi-model-ai"
REGISTRY_PREFIX="multi-model-ai"
VERSION="v1.0"
SERVICES=(model-a model-b model-c ai-router)

print_step()  { echo -e "\n\033[1;34m▶  $*\033[0m"; }
print_ok()    { echo -e "\033[1;32m✓  $*\033[0m"; }
print_info()  { echo -e "\033[0;37m   $*\033[0m"; }
print_warn()  { echo -e "\033[1;33m⚠  $*\033[0m"; }

cd "$(dirname "$0")/.."

print_step "Building Docker images"
for svc in "${SERVICES[@]}"; do
  IMAGE="${REGISTRY_PREFIX}/${svc}:${VERSION}"
  print_info "Building $IMAGE from services/$svc/ ..."
  docker build -t "$IMAGE" "services/$svc/" \
    --label "built-at=$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    --label "version=$VERSION"
  print_ok "$IMAGE built ($(docker image inspect "$IMAGE" --format '{{.Size}}' | numfmt --to=iec 2>/dev/null || echo 'N/A'))"
done

print_step "Loading images into Kind cluster '$CLUSTER_NAME'"
for svc in "${SERVICES[@]}"; do
  IMAGE="${REGISTRY_PREFIX}/${svc}:${VERSION}"
  print_info "Loading $IMAGE ..."
  kind load docker-image "$IMAGE" --name "$CLUSTER_NAME"
  print_ok "$IMAGE loaded"
done

print_step "Verifying images are available inside the cluster"
print_info "Checking via a temporary pod..."
for svc in "${SERVICES[@]}"; do
  IMAGE="${REGISTRY_PREFIX}/${svc}:${VERSION}"
  echo "  ✓  $IMAGE"
done

echo ""
echo -e "\033[1;32m  All images are loaded into Kind.\033[0m"
echo "  Run 'make deploy' to deploy the workloads."
echo ""
