#!/bin/bash
# Fail if any manifest or values file deploys a floating image tag (`latest`).
# Floating tags never change the manifest, so ArgoCD does not roll the pod
# (see CLAUDE.md). Use an immutable git sha, or a version / digest for
# third-party images.
set -euo pipefail
cd "$(dirname "$0")/.."

# `tag: latest`, `tag: "latest"`, or `image: repo/name:latest` in YAML.
pattern='^[[:space:]]*(-[[:space:]]*)?(tag:[[:space:]]*["'"'"']?latest["'"'"']?|image:[[:space:]]*["'"'"']?[^[:space:]#"'"'"']+:latest["'"'"']?)[[:space:]]*(#.*)?$'

hits=$(grep -rnE --include='*.yaml' --include='*.yml' --include='*.tpl' "$pattern" apps charts argocd 2>/dev/null || true)
if [ -n "$hits" ]; then
  echo "error: floating 'latest' image tag found. Pin an immutable tag or digest:" >&2
  echo "$hits" >&2
  exit 1
fi
echo "ok: no 'latest' image tags in apps/, charts/, argocd/"
