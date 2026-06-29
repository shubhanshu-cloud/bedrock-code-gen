terraform {
  backend "s3" {
    bucket = "tf-project-states-724090280562-us-east-1-an"
    key    = "code-gen/terraform.tfstate"
    region = "us-east-1"
  }
}