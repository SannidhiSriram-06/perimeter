#!/usr/bin/env bash
# Applies PostgreSQL schema, migrations, and cloud user passwords to private AWS RDS
# by running psql inside an ephemeral pod in the EKS cluster.
#
# Required environment variables:
#   PERIMETER_CLOUD_USER_PASSWORD  Password assigned to all seeded users (must differ from the dev seed password).
#
# Optional overrides:
#   NAMESPACE       Kubernetes namespace (default: perimeter)
#   TF_DIR          Terraform directory (default: deploy/terraform)
#   AWS_REGION      AWS region (default: terraform output region, else us-east-1)
#   DB_HOST         RDS hostname (default: terraform output db_address)
#   DB_SECRET_ARN   Secrets Manager ARN (default: terraform output db_password_secret_arn)
#   DB_NAME         Database name (default: perimeter_db)
#   DB_USER         Database user (default: perimeter)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
TF_DIR="${TF_DIR:-$ROOT/deploy/terraform}"
NAMESPACE="${NAMESPACE:-perimeter}"
DB_NAME="${DB_NAME:-perimeter_db}"
DB_USER="${DB_USER:-perimeter}"
POD_NAME="perimeter-db-setup-$$"
SECRET_NAME="perimeter-db-setup-auth-$$"
DEV_SEED_SHA256="d9c6dd2478751dbdbe58d907f1cc46d204b8bc26200a089657f0ee1d489f83e2"

if [[ -z "${PERIMETER_CLOUD_USER_PASSWORD:-}" ]]; then
  echo "ERROR: PERIMETER_CLOUD_USER_PASSWORD must be set." >&2
  exit 1
fi

for cmd in aws kubectl node python3; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: Required tool '$cmd' not found in PATH." >&2
    exit 1
  fi
done

GIVEN_SHA256="$(
  node -e '
    const { createHash } = require("node:crypto");
    process.stdout.write(createHash("sha256").update(process.env.PERIMETER_CLOUD_USER_PASSWORD, "utf8").digest("hex"));
  '
)"

if [[ "$GIVEN_SHA256" == "$DEV_SEED_SHA256" ]]; then
  echo "ERROR: PERIMETER_CLOUD_USER_PASSWORD must not be the public dev seed password." >&2
  exit 1
fi

AWS_REGION="${AWS_REGION:-$(terraform -chdir="$TF_DIR" output -raw region 2>/dev/null || echo us-east-1)}"
DB_HOST="${DB_HOST:-$(terraform -chdir="$TF_DIR" output -raw db_address)}"
DB_SECRET_ARN="${DB_SECRET_ARN:-$(terraform -chdir="$TF_DIR" output -raw db_password_secret_arn)}"

MASTER_PASSWORD="$(
  aws secretsmanager get-secret-value \
    --region "$AWS_REGION" \
    --secret-id "$DB_SECRET_ARN" \
    --query SecretString \
    --output text | python3 -c 'import json, sys; print(json.load(sys.stdin)["password"])'
)"

# Matches services/bff-server/src/auth/password.ts (scrypt$<16-byte salt hex>$<64-byte key hex>).
APP_HASH="$(
  node -e '
    const { randomBytes, scryptSync } = require("node:crypto");
    const salt = randomBytes(16);
    const key = scryptSync(process.env.PERIMETER_CLOUD_USER_PASSWORD, salt, 64);
    process.stdout.write(`scrypt$${salt.toString("hex")}$${key.toString("hex")}`);
  '
)"

cleanup() {
  kubectl -n "$NAMESPACE" delete secret "$SECRET_NAME" --ignore-not-found >/dev/null 2>&1 || true
  kubectl -n "$NAMESPACE" delete pod "$POD_NAME" --ignore-not-found >/dev/null 2>&1 || true
}
trap cleanup EXIT

kubectl -n "$NAMESPACE" create secret generic "$SECRET_NAME" \
  --from-literal=PGPASSWORD="$MASTER_PASSWORD" >/dev/null

{
  cat "$HERE/init.sql"
  printf '\n'
  for migration in "$HERE"/migrations/*.sql; do
    [[ -f "$migration" ]] || continue
    cat "$migration"
    printf '\n'
  done
  printf "UPDATE users SET password_hash = :'app_pw_hash';\n"
} | kubectl -n "$NAMESPACE" run "$POD_NAME" \
  --rm -i --restart=Never \
  --image=postgres:16-alpine \
  --overrides="{
    \"spec\": {
      \"containers\": [{
        \"name\": \"$POD_NAME\",
        \"image\": \"postgres:16-alpine\",
        \"stdin\": true,
        \"stdinOnce\": true,
        \"args\": [\"psql\", \"-h\", \"$DB_HOST\", \"-U\", \"$DB_USER\", \"-d\", \"$DB_NAME\", \"-v\", \"ON_ERROR_STOP=1\", \"-v\", \"app_pw_hash=$APP_HASH\"],
        \"env\": [
          {\"name\": \"PGSSLMODE\", \"value\": \"require\"},
          {\"name\": \"PGPASSWORD\", \"valueFrom\": {\"secretKeyRef\": {\"name\": \"$SECRET_NAME\", \"key\": \"PGPASSWORD\"}}}
        ]
      }]
    }
  }"

echo "Cloud RDS schema, migrations, and user password hashes applied cleanly."
