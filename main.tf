data "aws_caller_identity" "current" {}

module "code_output" {
  source = "git::https://github.com/shubhanshu-cloud/terraform-modules.git//modules/s3?ref=v0.1.0"

  bucket_name = "codegen-poc-generated-code-${data.aws_caller_identity.current.account_id}"

  tags = {
    Project = "codegen-poc"
  }
}

data "aws_iam_policy_document" "lambda_permissions" {
  statement {
    effect = "Allow"

    actions = [
      "bedrock:InvokeModel",
    ]

    resources = [
      "arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-micro-v1:0",
    ]
  }

  statement {
    effect = "Allow"

    actions = [
      "s3:PutObject",
    ]

    resources = [
      "${module.code_output.bucket_arn}/*",
    ]
  }
}

data "archive_file" "lambda_zip" {
  type        = "zip"
  source_dir  = "${path.module}/src"
  output_path = "${path.module}/build/lambda.zip"
}

module "lambda" {
  source = "git::https://github.com/shubhanshu-cloud/terraform-modules.git//modules/lambda?ref=v0.1.0"

  function_name = "codegen-poc-function"
  handler       = "index.lambda_handler"

  filename         = data.archive_file.lambda_zip.output_path
  source_code_hash = data.archive_file.lambda_zip.output_base64sha256

  timeout = 25

  environment_variables = {
    OUTPUT_BUCKET = module.code_output.bucket_name
  }

  additional_policy_json = data.aws_iam_policy_document.lambda_permissions.json

  tags = {
    Project = "codegen-poc"
  }
}

module "api_gateway" {
  source = "git::https://github.com/shubhanshu-cloud/terraform-modules.git//modules/api-gateway?ref=v0.1.0"

  name = "codegen-poc-api"

  lambda_invoke_arn    = module.lambda.function_invoke_arn
  lambda_function_name = module.lambda.function_name

  tags = {
    Project = "codegen-poc"
  }
}