# Perimeter on AWS

Terraform for the demo environment: a VPC, an EKS cluster with a managed node group and control-plane logs in
CloudWatch, a private RDS PostgreSQL, the DynamoDB event table, three ECR repositories, IAM roles and an optional
budget alert.

**Status:** `terraform validate` passes. It has not been planned or applied against an AWS account yet.

## Cost

Roughly USD 0.30 to 0.40 per hour while it is up (EKS control plane, two `t3.large` nodes, the database and public
addresses). This is an estimate: check the AWS pricing pages for your region. Load balancers and volumes cost extra.
A forgotten cluster costs a few hundred dollars a month, so destroy it after each session.

## Apply

You need an AWS account and credentials on your machine (`aws login` or `aws configure`).

```bash
cd deploy/terraform
cp terraform.tfvars.example terraform.tfvars   # then edit it
terraform init
terraform plan -out perimeter.tfplan           # read it before going on
terraform apply perimeter.tfplan               # creates paid resources
$(terraform output -raw kubeconfig_command)
kubectl get nodes
```

If apply fails because the GitHub OIDC provider already exists, set `create_github_oidc_provider = false`.
If your public address changes, update `admin_cidrs` and apply again.

## Things the later steps rely on

- **Database:** it is private, so nothing on your laptop can reach it. Run the schema setup from a pod in the cluster.
  The generated password is in the Secrets Manager entry named by `terraform output db_password_secret_arn`.
- **Engine:** run it under the service account `perimeter-engine` in the namespace `perimeter`, which gives it access
  to the event table.
- **Images:** the publish workflow assumes `publish_role_arn` and only works from `main`. Tags cannot be overwritten.
- **Volumes:** the EBS CSI driver is installed, but set a default StorageClass before charts that need one.

## Destroy

Delete Kubernetes objects that created AWS resources first, or the VPC cannot be removed:

```bash
kubectl get svc -A | grep LoadBalancer   # delete each one listed, and any Ingress
kubectl delete pvc --all --all-namespaces --wait=false
terraform destroy
```

If ArgoCD is installed, remove its Application first so it does not recreate what you delete. Afterwards check the
console for leftover load balancers, volumes and Elastic IP addresses.

## State

State is kept in a local `terraform.tfstate`, which git ignores. Only one person should apply, and the file must not
be deleted while resources exist. To share it, add an S3 backend with locking:

```hcl
terraform {
  backend "s3" {
    bucket       = "<your-state-bucket>"
    key          = "perimeter/terraform.tfstate"
    region       = "ap-south-1"
    use_lockfile = true
    encrypt      = true
  }
}
```

## Deliberate shortcuts

Worker nodes are in public subnets to avoid a NAT gateway. The database has no final snapshot or deletion
protection. Neither choice is suitable for production.
