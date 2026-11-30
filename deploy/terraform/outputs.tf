output "region" {
  value = var.region
}

output "cluster_name" {
  value = aws_eks_cluster.main.name
}

output "kubeconfig_command" {
  value = "aws eks update-kubeconfig --region ${var.region} --name ${aws_eks_cluster.main.name}"
}

output "ecr_repository_urls" {
  value = { for key, repo in aws_ecr_repository.app : key => repo.repository_url }
}

output "publish_role_arn" {
  description = "Role the publish workflow assumes."
  value       = aws_iam_role.publish.arn
}

output "db_address" {
  value = aws_db_instance.main.address
}

output "db_password_secret_arn" {
  description = "Secrets Manager entry holding the generated database password."
  value       = aws_db_instance.main.master_user_secret[0].secret_arn
}

output "dynamo_table" {
  value = aws_dynamodb_table.events.name
}
