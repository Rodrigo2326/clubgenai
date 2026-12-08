import json

def lambda_handler(event, context):
    connection_id = event["requestContext"]["connectionId"]
    # Aqui luego guardaras en DynamoDB si quieres control de sesiones
    return {
        "statusCode": 200,
        "body": json.dumps({"ok": True, "connectionId": connection_id})
    }
