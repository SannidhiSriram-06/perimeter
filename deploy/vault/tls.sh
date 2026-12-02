#!/usr/bin/env bash
# Creates the Secret vault-tls that Vault serves HTTPS with: a private CA and a server certificate for the in-cluster
# service names. Run before installing the Vault chart. Does nothing if the Secret already exists.
# The CA key is thrown away, so to renew (after a year) delete the Secret, run this again and restart Vault.
set -euo pipefail

VAULT_NS="${VAULT_NS:-vault}"

kubectl create namespace "$VAULT_NS" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
if kubectl -n "$VAULT_NS" get secret vault-tls >/dev/null 2>&1; then
  echo "Secret vault-tls already exists in $VAULT_NS; keeping it."
  exit 0
fi

umask 077
dir="$(mktemp -d)"
trap 'rm -rf "$dir"' EXIT

openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=perimeter-vault-ca" \
  -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -keyout "$dir/ca.key" -out "$dir/ca.crt" 2>/dev/null
openssl req -newkey rsa:2048 -nodes -subj "/CN=vault" -keyout "$dir/tls.key" -out "$dir/tls.csr" 2>/dev/null
printf '%s\n' \
  "subjectAltName=DNS:vault,DNS:vault.$VAULT_NS,DNS:vault.$VAULT_NS.svc,DNS:vault.$VAULT_NS.svc.cluster.local,DNS:localhost,IP:127.0.0.1" \
  "basicConstraints=CA:FALSE" \
  "keyUsage=critical,digitalSignature,keyEncipherment" \
  "extendedKeyUsage=serverAuth" >"$dir/ext"
openssl x509 -req -days 365 -in "$dir/tls.csr" -CA "$dir/ca.crt" -CAkey "$dir/ca.key" -CAcreateserial \
  -extfile "$dir/ext" -out "$dir/tls.crt" 2>/dev/null

kubectl -n "$VAULT_NS" create secret generic vault-tls \
  --from-file=tls.crt="$dir/tls.crt" --from-file=tls.key="$dir/tls.key" --from-file=ca.crt="$dir/ca.crt" >/dev/null
echo "Secret vault-tls created in $VAULT_NS."
