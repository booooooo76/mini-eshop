import os
import time

import boto3

name = os.environ["TABLE_NAME"]
client = boto3.client("dynamodb")

for attempt in range(30):
    try:
        client.describe_table(TableName=name)
        print(f"table {name} exists")
        break
    except client.exceptions.ResourceNotFoundException:
        client.create_table(
            TableName=name,
            AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
            BillingMode="PAY_PER_REQUEST",
        )
        client.get_waiter("table_exists").wait(TableName=name)
        print(f"table {name} created")
        break
    except Exception as error:
        print(f"waiting for DynamoDB ({type(error).__name__})")
        time.sleep(2)
else:
    raise SystemExit("DynamoDB is not reachable")
