import pytest
from botocore.exceptions import ClientError

from ecourts_api.storage import DynamoSessionStore, MemorySessionStore, S3PdfStore


class FakeDynamo:
    """Implements just enough of the low-level client, including the condition."""

    def __init__(self):
        self.items = {}

    def get_item(self, TableName, Key, ConsistentRead):
        item = self.items.get(Key["pk"]["S"])
        return {"Item": item} if item else {}

    def put_item(self, TableName, Item, ConditionExpression, ExpressionAttributeValues):
        current = self.items.get(Item["pk"]["S"])
        expected = ExpressionAttributeValues[":v"]["N"]
        if current is not None and current["version"]["N"] != expected:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem")
        self.items[Item["pk"]["S"]] = Item


def test_memory_store_expires():
    now = [1000.0]
    store = MemorySessionStore(clock=lambda: now[0])
    store.put("k", {"a": 1}, ttl_s=10)
    assert store.get("k") == {"a": 1}
    now[0] = 1011
    assert store.get("k") is None


def test_dynamo_round_trip_and_expiry():
    now = [1000.0]
    store = DynamoSessionStore("t", client=FakeDynamo(), clock=lambda: now[0])
    assert store.get("k") is None
    assert store.put("k", {"app_token": "T"}, ttl_s=60)
    assert store.get("k") == {"app_token": "T"}
    now[0] = 2000
    assert store.get("k") is None  # expired even though TTL has not deleted it yet


def test_concurrent_writers_do_not_clobber_each_other():
    db = FakeDynamo()
    a = DynamoSessionStore("t", client=db, clock=lambda: 0)
    b = DynamoSessionStore("t", client=db, clock=lambda: 0)
    a.get("k")
    b.get("k")
    assert a.put("k", {"app_token": "A"}, ttl_s=60) is True
    assert b.put("k", {"app_token": "B"}, ttl_s=60) is False  # b read a stale version
    assert a.get("k") == {"app_token": "A"}


def test_other_dynamo_errors_propagate():
    class Broken(FakeDynamo):
        def put_item(self, **kwargs):
            raise ClientError({"Error": {"Code": "AccessDeniedException"}}, "PutItem")

    with pytest.raises(ClientError):
        DynamoSessionStore("t", client=Broken()).put("k", {}, ttl_s=1)


def test_s3_store_returns_presigned_url():
    class FakeS3:
        def put_object(self, **kwargs):
            self.put = kwargs

        def generate_presigned_url(self, op, Params, ExpiresIn):
            return f"https://s3/{Params['Key']}?expires={ExpiresIn}"

    s3 = FakeS3()
    url = S3PdfStore("bucket", client=s3).put("orders/1.pdf", b"%PDF")
    assert url == "https://s3/orders/1.pdf?expires=900"
    assert s3.put["ContentType"] == "application/pdf"
