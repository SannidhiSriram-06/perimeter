#!/usr/bin/env bash
# Fills the account-specific values into application.yaml from Terraform outputs and applies it.
#
# Usage: deploy/argocd/apply.sh [image-tag]
#   image-tag   Commit SHA that publish.yml pushed. Default: the current origin/main.
# Set DRY_RUN=1 to print the rendered Application instead of applying it.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
TF_DIR="${TF_DIR:-$ROOT/deploy/terraform}"

tf() { terraform -chdir="$TF_DIR" output -raw "$1"; }

IMAGE_TAG="${1:-$(git -C "$ROOT" rev-parse origin/main)}"
# Every repository URL is <registry>/perimeter/<name>; the registry is the part before the first slash.
ENGINE_REPOSITORY="$(terraform -chdir="$TF_DIR" output -json ecr_repository_urls |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["engine"])')"
IMAGE_REGISTRY="${ENGINE_REPOSITORY%%/*}"
DB_HOST="$(tf db_address)"
AWS_REGION_NAME="$(tf region)"
DYNAMO_TABLE="$(tf dynamo_table)"

rendered="$(sed \
  -e "s|REPLACE_IMAGE_REGISTRY|$IMAGE_REGISTRY|" \
  -e "s|REPLACE_IMAGE_TAG|$IMAGE_TAG|" \
  -e "s|REPLACE_DB_HOST|$DB_HOST|" \
  -e "s|REPLACE_AWS_REGION|$AWS_REGION_NAME|" \
  -e "s|REPLACE_DYNAMO_TABLE|$DYNAMO_TABLE|" \
  "$HERE/application.yaml")"

if [[ -n "${DRY_RUN:-}" ]]; then
  printf '%s\n' "$rendered"
else
  printf '%s\n' "$rendered" | kubectl apply -f -
fi
