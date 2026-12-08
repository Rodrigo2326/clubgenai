import json
import os
from decimal import Decimal
import boto3

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["BOTS_TABLE"])

def dec_to_num(x):
    if isinstance(x, list):
        return [dec_to_num(i) for i in x]
    if isinstance(x, dict):
        return {k: dec_to_num(v) for k, v in x.items()}
    if isinstance(x, Decimal):
        return float(x) if x % 1 else int(x)
    return x

def lambda_handler(event, context):
    resp = table.scan()
    items = dec_to_num(resp.get("Items", []))
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({"items": items})
    }
