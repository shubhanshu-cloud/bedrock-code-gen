# codegen-infra

Live infrastructure for a Bedrock-powered code generation POC. This repo
deploys actual AWS environments by calling reusable modules from the separate
[`terraform-modules`](https://github.com/shubhanshu-cloud/terraform-modules)
repo, pinned to a specific git tag.

## What this deploys

```
Client (Postman / any HTTP client)
        │
        ▼
  API Gateway (HTTP API, $default route/stage, no auth)
        │
        ▼
  Lambda (codegen-poc-function)
        │
        ├──► Bedrock (amazon.nova-micro-v1:0) — generates code from a prompt
        │
        └──► S3 (codegen-poc-generated-code-<account-id>) — stores the result
```

A client sends `{"message": "...", "language": "..."}` to the API Gateway
invoke URL. The Lambda calls Amazon Bedrock to generate code matching the
request, writes the result to S3, and returns the generated code plus its
S3 URL.

## Repo structure

```
code-gen/
  backend.tf      # S3 remote state backend config
  main.tf         # module calls + Bedrock/S3 IAM policy document
  src/
    index.py       # Lambda handler: Bedrock call + S3 write
README.md
```

There is only one environment (`dev`) for this POC, so there is no nested
`envs/` directory — `code-gen/` itself is the environment.

## Prerequisites

- Terraform >= (matches the version pinned in `terraform-modules`)
- AWS CLI configured with credentials for the target account
- An S3 bucket already created **manually** to hold remote state (this repo
  does not create its own state bucket — see "State backend" below)
- Bedrock model access enabled for `amazon.nova-micro-v1:0` in the target
  region (AWS Console → Bedrock → Model access — a one-time, per-account,
  per-model grant separate from IAM)

## State backend

State is stored remotely in S3, configured in `backend.tf`:

| Setting | Value |
|---|---|
| Bucket | `tf-project-states-<account-id>-us-east-1-an` (created manually, outside Terraform) |
| Key | `code-gen/terraform.tfstate` |
| Region | `us-east-1` |
| Locking | None (DynamoDB lock table intentionally omitted — single operator, accepted tradeoff) |

The state bucket is shared across multiple projects; each project gets its
own `key` prefix so state files never collide. It must have **versioning
enabled** so a corrupted or lost state file can be recovered.

`backend` block arguments must be literal values — Terraform evaluates the
backend before variables/locals are available, so nothing here can be
parameterized.

## Module sources

All three modules are pulled from `terraform-modules`, pinned to a tag:

```hcl
source = "git::https://github.com/shubhanshu-cloud/terraform-modules.git//modules/<name>?ref=v0.1.0"
```

| Module | Purpose |
|---|---|
| `s3` | Generic single-bucket module → `module.code_output`, stores generated code |
| `lambda` | Generic Lambda function module → `module.lambda`, runs the handler |
| `api-gateway` | HTTP API + Lambda proxy integration → `module.api_gateway` |

Bumping a module's tag in this repo is a deliberate choice — other projects
pinned to the same tag are unaffected by changes made for this project.

## Design decisions specific to this project

- **Bucket naming** uses `data.aws_caller_identity.current.account_id`
  rather than a hardcoded account ID, so the name stays correct if this
  config is ever run against a different AWS account.
- **IAM permissions** for the Lambda's execution role are supplied via the
  `lambda` module's `additional_policy_json` / `attach_additional_policy`
  inputs, built from a project-local `aws_iam_policy_document` with two
  statements:
  - `bedrock:InvokeModel` scoped to exactly one model ARN
    (`arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-micro-v1:0`)
  - `s3:PutObject` scoped to `module.code_output.bucket_arn` + `/*`
    (object-level actions need the `/*` suffix — the bucket ARN alone is
    not sufficient)
  Neither the `lambda` nor `s3` module knows anything about Bedrock or this
  project's specific permissions — that logic lives entirely in this repo.
- **Bedrock model**: `amazon.nova-micro-v1:0`, chosen after two earlier
  attempts:
  - `anthropic.claude-v2` — retired by AWS (`ResourceNotFoundException`)
  - `anthropic.claude-haiku-4-5-...` — requires a cross-Region inference
    profile and a more complex, multi-statement IAM policy
  - Nova Micro supports direct on-demand invocation with a single IAM
    statement, and is the lowest-cost model on Bedrock — the right fit for
    a cost-conscious POC. `MODEL_ID` is overridable via an env var without
    a code change, but the IAM policy must be updated to match any new
    model, since it is intentionally scoped tight rather than broad.
- **Lambda timeout** is overridden to `25s` (module default is `10s`) to
  leave headroom for the Bedrock call while staying under API Gateway's
  hard, non-configurable 29-second integration timeout.
- **API Gateway auth** is left at the module default (`NONE`) — the invoke
  URL is open to the public internet. Accepted as a known POC tradeoff, not
  an oversight; revisit before this goes beyond personal testing.
- **No CI/CD.** A GitHub Actions + OIDC workflow was designed but
  deliberately not implemented, since this repo is public and an
  unnecessary CI/CD surface (workflow misconfiguration, overly broad OIDC
  trust policies) was judged a bigger risk than the convenience it adds for
  a single-operator POC. All `apply`/`destroy` runs are manual, from a
  local terminal with scoped-down IAM credentials.

## Usage

```bash
cd code-gen
terraform init
terraform fmt
terraform validate
terraform plan
terraform apply
```

On a brand-new deployment (nothing in state yet), the initial `apply` may
need to be staged in two steps if Terraform reports an "Invalid count
argument" error tied to `attach_additional_policy` depending on a not-yet-
created resource's ARN:

```bash
terraform apply -target=module.code_output
terraform apply
```

This should not occur if `terraform-modules` is pinned at a version
including the `attach_additional_policy` fix (`v0.2.0` or later).

## Testing the deployed API

Get the invoke URL:

```bash
terraform output
```

or from the AWS Console: API Gateway → APIs → `codegen-poc-api` → Stages.

Send a request (no query params, no stage path — `stage_name` and
`route_key` both default to `$default`):

```
POST https://<invoke-url>
Content-Type: application/json

{
  "message": "a function that returns the sum of two numbers",
  "language": "python"
}
```

Expected success response:

```json
{
  "generated_code": "...",
  "s3_url": "s3://codegen-poc-generated-code-<account-id>/generated_code_<timestamp>.<language>"
}
```

If something fails, check CloudWatch Logs first — `/aws/lambda/codegen-poc-function`
— since the handler returns generic error messages over HTTP and logs the
real exception internally.

## Known polish items (not yet addressed)

- Generated code is saved to S3 with markdown code fences intact (e.g.
  ` ```python ... ``` `), not stripped.
- The S3 object's file extension is the literal `language` string sent in
  the request (e.g. `.python`, not `.py`) — there is no language-to-
  extension mapping yet.

## Tearing down

```bash
terraform destroy
```

`force_destroy = true` on the S3 bucket (the `s3` module's default) means
this will remove the bucket and its contents without requiring it to be
emptied first.