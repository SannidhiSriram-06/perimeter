#!/usr/bin/env bash
# Initialises and unseals Vault, stores Perimeter's secrets in it, and has External Secrets create the Kubernetes
# Secrets perimeter-app and perimeter-webhook. Safe to re-run: it also unseals Vault after a restart.
#
# Install first: tls.sh, then Vault (chart hashicorp/vault with values.yaml) and the External Secrets Operator.
#
# Secrets come from the environment and are never written to the repository or passed as command arguments:
#   POSTGRES_PASSWORD      Default: the RDS master password, read from AWS Secrets Manager.
#   GROQ_API_KEY           Optional. Without it incidents get no draft.
#   TELEGRAM_BOT_TOKEN     Optional. Without it paging is recorded as skipped.
#   TELEGRAM_DEFAULT_CHAT_ID  Optional. Receives admin escalations.
#   PERIMETER_ENGINE_TOKEN    Generated when unset.
#   PERIMETER_LLM_API_KEY  Optional, for a self-hosted model.
#   AUTH_SECRET, WEBHOOK_SECRET  Optional. Generated when unset.
# Existing secrets are kept. Set REWRITE_SECRETS=1 to write them again.
#
# The unseal key and root token go to INIT_FILE (default ~/.perimeter/vault-init.json). Keep that file safe.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
VAULT_NS="${VAULT_NS:-vault}"
APP_NS="${APP_NS:-perimeter}"
INIT_FILE="${INIT_FILE:-$HOME/.perimeter/vault-init.json}"
TF_DIR="${TF_DIR:-$ROOT/deploy/terraform}"

json_field() {
  local field="$1"
  python3 -c 'import json, sys; d = json.load(sys.stdin); v = d[sys.argv[1]]; print(v[0] if isinstance(v, list) else v)' "$field"
}
in_pod() { kubectl -n "$VAULT_NS" exec -i vault-0 -- "$@"; }

kubectl -n "$VAULT_NS" wait --for=jsonpath='{.status.phase}'=Running pod/vault-0 --timeout=180s >/dev/null

# `vault status` exits 2 while sealed, which is expected here.
status() { in_pod vault status -format=json </dev/null || true; }

state=""
for _ in $(seq 1 30); do
  state="$(status)"
  [[ -n "$state" ]] && break
  sleep 2
done

if [[ "$(json_field initialized <<<"$state")" == "False" ]]; then
  mkdir -p "$(dirname "$INIT_FILE")"
  (umask 077 && in_pod vault operator init -key-shares=1 -key-threshold=1 -format=json </dev/null >"$INIT_FILE")
  echo "Vault initialised. Unseal key and root token saved to $INIT_FILE"
  state="$(status)"
fi

if [[ ! -s "$INIT_FILE" ]]; then
  echo "ERROR: Vault is already initialised but $INIT_FILE is missing, so it cannot be unsealed or configured." >&2
  exit 1
fi

if [[ "$(json_field sealed <<<"$state")" == "True" ]]; then
  # The key is typed into the pod's stdin so that it never appears in a process list on this machine.
  # shellcheck disable=SC2016
  json_field unseal_keys_b64 <"$INIT_FILE" |
    in_pod sh -c 'read -r key; vault operator unseal "$key"' >/dev/null
  echo "Vault unsealed."
fi

ROOT_TOKEN="$(json_field root_token <"$INIT_FILE")"

# Runs `vault <args>`, sending the token as the first stdin line and anything piped in after it.
vaultc() {
  # shellcheck disable=SC2016
  { printf '%s\n' "$ROOT_TOKEN"; cat; } |
    in_pod sh -c 'read -r VAULT_TOKEN; export VAULT_TOKEN; exec vault "$@"' vault "$@"
}

vaultc secrets list -format=json </dev/null | grep -q '"perimeter/"' ||
  vaultc secrets enable -path=perimeter -version=2 kv </dev/null >/dev/null
vaultc auth list -format=json </dev/null | grep -q '"kubernetes/"' ||
  vaultc auth enable kubernetes </dev/null >/dev/null
vaultc write auth/kubernetes/config kubernetes_host=https://kubernetes.default.svc:443 </dev/null >/dev/null
echo 'path "perimeter/data/*" { capabilities = ["read"] }' | vaultc policy write perimeter-read - >/dev/null
vaultc write auth/kubernetes/role/perimeter-external-secrets \
  bound_service_account_names=perimeter-secrets \
  bound_service_account_namespaces="$APP_NS" \
  audience=vault token_policies=perimeter-read token_ttl=1h </dev/null >/dev/null

if [[ -z "${REWRITE_SECRETS:-}" ]] && vaultc kv get perimeter/app </dev/null >/dev/null 2>&1; then
  echo "Secrets already stored; keeping them (set REWRITE_SECRETS=1 to write them again)."
else
  if [[ -z "${POSTGRES_PASSWORD:-}" ]]; then
    secret_arn="$(terraform -chdir="$TF_DIR" output -raw db_password_secret_arn)"
    region="$(terraform -chdir="$TF_DIR" output -raw region)"
    POSTGRES_PASSWORD="$(aws secretsmanager get-secret-value --region "$region" --secret-id "$secret_arn" \
      --query SecretString --output text | json_field password)"
  fi
  AUTH_SECRET="${AUTH_SECRET:-$(openssl rand -hex 32)}"
  WEBHOOK_SECRET="${WEBHOOK_SECRET:-$(openssl rand -hex 32)}"
  PERIMETER_ENGINE_TOKEN="${PERIMETER_ENGINE_TOKEN:-$(openssl rand -hex 32)}"
  export POSTGRES_PASSWORD AUTH_SECRET WEBHOOK_SECRET PERIMETER_ENGINE_TOKEN

  python3 -c '
import json, os
keys = ["POSTGRES_PASSWORD", "AUTH_SECRET", "GROQ_API_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_DEFAULT_CHAT_ID", "PERIMETER_LLM_API_KEY", "PERIMETER_ENGINE_TOKEN"]
print(json.dumps({k: os.environ.get(k, "") for k in keys}))
' | vaultc kv put perimeter/app - >/dev/null
  python3 -c 'import json, os; print(json.dumps({"token": os.environ["WEBHOOK_SECRET"]}))' |
    vaultc kv put perimeter/webhook - >/dev/null
  echo "Secrets written to Vault."
fi

kubectl create namespace "$APP_NS" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
# External Secrets verifies Vault with this CA. Only the public certificate is copied.
kubectl -n "$VAULT_NS" get secret vault-tls -o jsonpath='{.data.ca\.crt}' | base64 --decode |
  kubectl -n "$APP_NS" create configmap vault-ca --from-file=ca.crt=/dev/stdin --dry-run=client -o yaml |
  kubectl -n "$APP_NS" apply -f - >/dev/null
sed "s|https://vault.vault.svc:8200|https://vault.$VAULT_NS.svc:8200|" "$HERE/external-secrets.yaml" |
  kubectl -n "$APP_NS" apply -f -
kubectl -n "$APP_NS" wait --for=condition=Ready externalsecret/perimeter-app externalsecret/perimeter-webhook --timeout=120s
echo "Kubernetes Secrets perimeter-app and perimeter-webhook are in sync with Vault."
