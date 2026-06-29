import boto3
import botocore.config
import json
import os
from datetime import datetime

def bedrock_code_gen(message: str, language: str) -> str:
    """
    Generates code using AWS Bedrock based on the provided message and language.

    Args:
        message (str): The input message or prompt for code generation.
        language (str): The programming language for the generated code.

    Returns:
        str: The generated code as a string.
    """
    model_id = os.environ.get("MODEL_ID", "amazon.nova-micro-v1:0")

    system_list = [
        {"text": "You are a helpful coding assistant. Respond only with the requested code, no explanation."}
    ]
    message_list = [
        {"role": "user", "content": [{"text": f"Write {language} code for the following request: {message}."}]}
    ]
    inf_params = {"maxTokens": 2048, "topP": 0.2, "temperature": 0.1}

    body = {
        "schemaVersion": "messages-v1",
        "messages": message_list,
        "system": system_list,
        "inferenceConfig": inf_params,
    }

    try:
        bedrock = boto3.client(
            "bedrock-runtime",
            region_name="us-east-1",
            config=botocore.config.Config(read_timeout=300, retries={"max_attempts": 3})
        )
        response = bedrock.invoke_model(
            modelId=model_id,
            contentType="application/json",
            accept="application/json",
            body=json.dumps(body)
        )
        response_content = (response.get("body").read()).decode("utf-8")
        response_json = json.loads(response_content)
        generated_code = response_json["output"]["message"]["content"][0]["text"].strip()

    except Exception as e:
        print(f"Error occurred: {e}")
        generated_code = ""

    return generated_code

def save_code_to_s3(code: str, language: str) -> str:
    """
    Saves the generated code to an S3 bucket.

    Args:
        code (str): The generated code to be saved.
        language (str): The programming language of the generated code.

    Returns:
        str: The S3 object URL where the code is saved.
    """
    s3 = boto3.client("s3")
    bucket_name = os.environ["OUTPUT_BUCKET"]
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    file_name = f"generated_code_{timestamp}.{language}"

    try:
        s3.put_object(Bucket=bucket_name, Key=file_name, Body=code)
        s3_url = f"s3://{bucket_name}/{file_name}"
        return s3_url
    except Exception as e:
        print(f"Error occurred while saving to S3: {e}")
        return ""


def lambda_handler(event, context):
    """
    AWS Lambda handler function to process incoming events.

    Args:
        event (dict): The event data passed to the Lambda function.
        context (object): The runtime information of the Lambda function.

    Returns:
        dict: A response containing the generated code and its S3 URL.
    """
    try:
        request_body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return {
            "statusCode": 400,
            "body": json.dumps({"error": "Request body must be valid JSON."})
        }

    message = request_body.get("message", "")
    language = request_body.get("language", "python")

    if not message:
        return {
            "statusCode": 400,
            "body": json.dumps({"error": "Message is required for code generation."})
        }

    generated_code = bedrock_code_gen(message, language)

    if not generated_code:
        return {
            "statusCode": 500,
            "body": json.dumps({"error": "Failed to generate code."})
        }

    s3_url = save_code_to_s3(generated_code, language)

    if not s3_url:
        return {
            "statusCode": 500,
            "body": json.dumps({"error": "Failed to save code to S3."})
        }

    return {
        "statusCode": 200,
        "body": json.dumps({
            "generated_code": generated_code,
            "s3_url": s3_url
        })
    }