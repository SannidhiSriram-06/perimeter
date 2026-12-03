# Publishing images and deploying with ArgoCD

Order: `terraform apply` (see `deploy/terraform/README.md`), publish the images, create the secrets, install ArgoCD,
apply the Application.

## 1. Let GitHub publish images (once per AWS account)

The publish workflow does nothing until these repository variables exist. They are not secrets.

```bash
gh variable set AWS_PUBLISH_ROLE_ARN --body "$(terraform -chdir=deploy/terraform output -raw publish_role_arn)"
gh variable set AWS_REGION --body "$(terraform -chdir=deploy/terraform output -raw region)"
```

Then run it for the current `main` and wait for all three images:

```bash
gh workflow run "Publish images" --ref main
gh run watch
```

The dashboard calls the BFF at `http://localhost:3001` (through a port-forward). To use another address, set the
repository variable `VITE_API_URL` before publishing.

## 2. Objects the chart expects in the `perimeter` namespace

The chart references these and never creates them:

| Object | Keys | Notes |
| :--- | :--- | :--- |
| Secret `perimeter-app` | `POSTGRES_PASSWORD`, `AUTH_SECRET`, `GROQ_API_KEY`, optional `TELEGRAM_BOT_TOKEN`, `TELEGRAM_DEFAULT_CHAT_ID`, `PERIMETER_LLM_API_KEY`, `PERIMETER_ENGINE_TOKEN` | `POSTGRES_PASSWORD` is the RDS master password |
| Secret `perimeter-webhook` | `token` | Alertmanager and the BFF share it |
| ConfigMap `perimeter-db-ca` | `ca.pem` | RDS CA bundle, for verified TLS |

```bash
curl --proto '=https' --tlsv1.2 -fsSL https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem -o /tmp/rds-ca.pem
kubectl -n perimeter create configmap perimeter-db-ca --from-file=ca.pem=/tmp/rds-ca.pem
```

Load the database schema with `deploy/db/setup_cloud.sh` before the BFF is used.

## 3. Install ArgoCD

```bash
kubectl create namespace argocd
kubectl apply -n argocd --server-side -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.4/manifests/install.yaml
kubectl -n argocd rollout status deploy/argocd-server --timeout=300s
```

## 4. Apply the Application

```bash
deploy/argocd/apply.sh            # or: deploy/argocd/apply.sh <published commit SHA>
kubectl -n argocd get application perimeter
```

The image tag is fixed in the Application, so a new commit is deployed by publishing it and running `apply.sh` again.
Changes to the chart on `main` are picked up by ArgoCD on its own.

## 5. Open the apps

Nothing is exposed to the internet. Use two terminals:

```bash
kubectl -n perimeter port-forward svc/perimeter-dashboard 5173:80
```

```bash
kubectl -n perimeter port-forward svc/perimeter-bff 3001:3001
```

## Teardown

Delete the Application first, so ArgoCD does not recreate what you remove, then follow the destroy steps in
`deploy/terraform/README.md`.

```bash
kubectl -n argocd delete application perimeter
```
