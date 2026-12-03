# Deploying Perimeter

| Where | How |
| :--- | :--- |
| Laptop, three containers | Docker Compose (below) |
| Local Kubernetes | `bash deploy/k8s/up.sh`, see [k8s/README.md](k8s/README.md) |
| AWS (EKS) | [Cloud runbook](#cloud-runbook-aws) at the end of this page |

## Local Development Stack

This folder holds the Docker Compose stack for running Perimeter locally with
one command: PostgreSQL, the correlation engine (port 8000) and the BFF (port 3001).
All ports are bound to 127.0.0.1 only.

## Prerequisites

- Docker Desktop, or Docker Engine with the Compose plugin
- Git clone of this repository

## 1. Create your environment file

From the repository root:

```bash
cp .env.example .env
```

Edit `.env` if you need different ports or credentials. Keep `.env` out of git and run `chmod 600 .env`. Set `GROQ_API_KEY` if you want root-cause drafts (without it incidents are still stored, with no draft).

## 2. Start the stack

From the repository root:

```bash
docker compose --env-file .env -f deploy/docker-compose.yml up -d --build
```

This builds and starts three containers: `perimeter-postgres` (5432), `perimeter-engine` (8000) and `perimeter-bff` (3001). `./scripts/demo.sh` does the same, then posts one alert and prints the stored incident. Both reuse the existing database volume, so they add rows to any data already there.

On first start, PostgreSQL runs `deploy/db/init.sql` automatically to create
the schema and seed data. The seed is for development only: all four demo users share the password `perimeter-dev`. The init script only runs when the data volume is
empty. An existing database is brought up to date with the migrations in section 4.

Check that the database is healthy:

```bash
docker compose --env-file .env -f deploy/docker-compose.yml ps
```

## 3. Verify the PostgreSQL connection

```bash
docker exec -it perimeter-postgres psql -U perimeter -d perimeter_db
```

Then run a quick check:

```sql
SELECT id, name FROM teams;
```

You should see `team-payments` and `team-core-platform`. Type `\q` to exit.

## 4. Database Migrations

Migrations are stored in `deploy/db/migrations/` and use idempotent `ADD COLUMN IF NOT EXISTS` statements so they can be run against an existing database without data loss.

To apply all migrations to a running `perimeter-postgres` container (safe to repeat):

```bash
cat deploy/db/migrations/*.sql | docker exec -i perimeter-postgres psql -U perimeter -d perimeter_db -v ON_ERROR_STOP=1
```

Or via direct psql connection:

```bash
for f in deploy/db/migrations/*.sql; do psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f "$f"; done
```

Fresh databases initialised with `deploy/db/init.sql` already contain everything the migrations add.

## 5. Reset the database

Re-running `init.sql` requires an empty volume. This deletes all local data:

```bash
docker compose --env-file .env -f deploy/docker-compose.yml down -v
docker compose --env-file .env -f deploy/docker-compose.yml up -d
```

## 6. Stop the stack

```bash
docker compose --env-file .env -f deploy/docker-compose.yml down
```

---

## Cloud runbook (AWS)

Run from the repository root. Roughly USD 0.30 to 0.40 per hour while it is up (an estimate: check AWS pricing), so
finish with the teardown. This runbook has not yet been run against a real AWS account.

**Before you start:** AWS credentials (`aws login` or `aws configure`), a Groq API key, optionally a Telegram bot
token, and `terraform`, `aws`, `kubectl`, `helm`, `docker`, `gh`, `node` and `python3` installed.

### 1. Infrastructure

Fill in `deploy/terraform/terraform.tfvars` (your public address, and `budget_alert_email` for a cost alert), read
the plan, then apply. Details: [terraform/README.md](terraform/README.md).

```bash
cd deploy/terraform
cp terraform.tfvars.example terraform.tfvars   # then edit it
terraform init
terraform plan -out perimeter.tfplan
terraform apply perimeter.tfplan               # creates paid resources
$(terraform output -raw kubeconfig_command)
cd ../..
```

### 2. Storage class and namespace

```bash
kubectl apply -f deploy/vault/storageclass-eks.yaml
kubectl create namespace perimeter
```

### 3. Vault and secrets

```bash
helm repo add hashicorp https://helm.releases.hashicorp.com
helm repo add external-secrets https://charts.external-secrets.io
deploy/vault/tls.sh                            # certificate Vault serves HTTPS with
helm upgrade --install vault hashicorp/vault --version 0.35.0 -n vault --create-namespace -f deploy/vault/values.yaml
helm upgrade --install external-secrets external-secrets/external-secrets --version 2.15.0 \
  -n external-secrets --create-namespace --wait
```

Export the keys in your own shell (do not put them in a file in the repository), then run the setup:

```bash
read -rs GROQ_API_KEY && export GROQ_API_KEY
read -rs TELEGRAM_BOT_TOKEN && export TELEGRAM_BOT_TOKEN   # press Enter to skip
deploy/vault/setup.sh
```

The script reads the RDS master password from AWS Secrets Manager itself. It saves Vault's unseal key and root token
to `~/.perimeter/vault-init.json`.

- Vault is sealed again after its pod restarts: run `deploy/vault/setup.sh` again.
- RDS rotates the master password every 7 days. After a rotation, run `REWRITE_SECRETS=1 deploy/vault/setup.sh`
  (with the keys exported again) and restart the BFF.

### 4. Database

```bash
curl --proto '=https' --tlsv1.2 -fsSL https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem -o /tmp/rds-ca.pem
kubectl -n perimeter create configmap perimeter-db-ca --from-file=ca.pem=/tmp/rds-ca.pem
read -rs PERIMETER_CLOUD_USER_PASSWORD && export PERIMETER_CLOUD_USER_PASSWORD   # login password for the demo users
DATABASE_CA_FILE=/tmp/rds-ca.pem deploy/db/setup_cloud.sh
```

### 5. Images and application

Publish the images and install ArgoCD as in [argocd/README.md](argocd/README.md), then:

```bash
deploy/argocd/apply.sh
kubectl -n perimeter rollout status deploy/perimeter-bff --timeout=300s
```

### 6. Monitoring, collector and alert rules

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts
kubectl -n perimeter create secret generic perimeter-grafana-admin \
  --from-literal=admin-user=admin --from-literal=admin-password="$(openssl rand -hex 16)"
helm upgrade --install perimeter-monitoring prometheus-community/kube-prometheus-stack \
  --version 93.4.1 -n perimeter -f deploy/k8s/values/prometheus-values.yaml --wait --timeout 10m
helm upgrade --install perimeter-otel-collector open-telemetry/opentelemetry-collector \
  --version 0.180.0 -n perimeter -f deploy/k8s/values/otel-collector-values.yaml --wait
kubectl apply -f deploy/k8s/alerts/
```

Chart versions match `deploy/k8s/up.sh`; change them in both places.

### 7. Test services and Chaos Mesh

The test services are demo-only, so their repository is not part of Terraform. Create it, push, and deploy:

```bash
REGION="$(terraform -chdir=deploy/terraform output -raw region)"
REGISTRY="$(aws sts get-caller-identity --query Account --output text).dkr.ecr.$REGION.amazonaws.com"
aws ecr create-repository --region "$REGION" --repository-name perimeter/test-services
aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$REGISTRY"
docker build --platform linux/amd64 -t "$REGISTRY/perimeter/test-services:demo" services/test-services
docker push "$REGISTRY/perimeter/test-services:demo"
kubectl kustomize deploy/k8s/test-services |
  sed "s|image: perimeter/test-services:latest|image: $REGISTRY/perimeter/test-services:demo|" |
  kubectl apply -f -
```

```bash
helm repo add chaos-mesh https://charts.chaos-mesh.org
helm upgrade --install chaos-mesh chaos-mesh/chaos-mesh --version 2.8.9 -n chaos-mesh --create-namespace \
  --set chaosDaemon.runtime=containerd --set chaosDaemon.socketPath=/run/containerd/containerd.sock --wait
```

### 8. Demo check

Inject a fault (`kubectl apply -f evaluation/chaos/01-pod-kill-payment-gateway.yaml`), then watch for the alert, the
incident with its blast radius, and the draft on the dashboard. `POST /correlate` on the engine must answer with
`"telemetry_source": "live"`. For paging, set `TELEGRAM_BOT_TOKEN` and give each engineer a numeric chat ID in the team directory. Finalizing
from the team view is not built. Record the run.

With Groq, the compressed incident context leaves the cluster. Only a self-hosted model (`PERIMETER_LLM_BASE_URL`)
keeps it inside. State which one the demo used.

### 9. Teardown

```bash
kubectl -n argocd delete application perimeter
helm uninstall perimeter-monitoring -n perimeter
helm uninstall vault -n vault
kubectl delete pvc --all --all-namespaces --wait=false
kubectl get svc -A | grep LoadBalancer        # delete each one listed
aws ecr delete-repository --region "$(terraform -chdir=deploy/terraform output -raw region)" \
  --repository-name perimeter/test-services --force
gh variable delete AWS_PUBLISH_ROLE_ARN       # otherwise the publish workflow fails on the next merge
gh variable delete AWS_REGION
terraform -chdir=deploy/terraform destroy
rm -f ~/.perimeter/vault-init.json /tmp/rds-ca.pem
```

Afterwards check the AWS console for leftover load balancers, volumes and Elastic IP addresses.
