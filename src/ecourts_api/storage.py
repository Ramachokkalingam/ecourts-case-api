"""State that must outlive one Lambda invocation.

Lambda containers are reused and thrown away without warning, so module-level
memory is a cache at best. Portal sessions (cookies + current app_token) go to
DynamoDB. Large PDFs go to S3 and the API returns a short-lived link.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable


class MemorySessionStore:
    """For local runs and tests. Do not rely on it inside Lambda."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self._items: dict[str, tuple[dict, float]] = {}
        self._clock = clock

    def get(self, key: str) -> dict | None:
        item = self._items.get(key)
        if not item or item[1] <= self._clock():
            return None
        return item[0]

    def put(self, key: str, state: dict, ttl_s: int) -> bool:
        self._items[key] = (state, self._clock() + ttl_s)
        return True


class DynamoSessionStore:
    """One item per portal session, with optimistic locking.

    The app_token rotates on every request, so two invocations sharing one
    session would overwrite each other's token. Each write checks the version
    it read. If another invocation wrote first, this write is dropped and that
    invocation's session wins.
    """

    def __init__(self, table_name: str, client=None, clock: Callable[[], float] = time.time):
        if client is None:
            import boto3

            client = boto3.client("dynamodb")
        self.table_name = table_name
        self.client = client
        self._clock = clock
        self._versions: dict[str, int] = {}

    def get(self, key: str) -> dict | None:
        resp = self.client.get_item(
            TableName=self.table_name, Key={"pk": {"S": key}}, ConsistentRead=True
        )
        item = resp.get("Item")
        if not item:
            self._versions[key] = 0
            return None
        self._versions[key] = int(item["version"]["N"])
        # DynamoDB TTL deletes lazily (it can take days), so check expiry ourselves.
        if int(item["expires_at"]["N"]) <= self._clock():
            return None
        return json.loads(item["state"]["S"])

    def put(self, key: str, state: dict, ttl_s: int) -> bool:
        from botocore.exceptions import ClientError

        expected = self._versions.get(key, 0)
        try:
            self.client.put_item(
                TableName=self.table_name,
                Item={
                    "pk": {"S": key},
                    "state": {"S": json.dumps(state)},
                    "version": {"N": str(expected + 1)},
                    "expires_at": {"N": str(int(self._clock() + ttl_s))},
                },
                ConditionExpression="attribute_not_exists(pk) OR version = :v",
                ExpressionAttributeValues={":v": {"N": str(expected)}},
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise
        self._versions[key] = expected + 1
        return True


class S3PdfStore:
    def __init__(self, bucket: str, client=None, url_ttl_s: int = 900):
        if client is None:
            import boto3

            client = boto3.client("s3")
        self.bucket = bucket
        self.client = client
        self.url_ttl_s = url_ttl_s

    def put(self, key: str, data: bytes) -> str:
        self.client.put_object(
            Bucket=self.bucket, Key=key, Body=data, ContentType="application/pdf"
        )
        return self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=self.url_ttl_s,
        )
