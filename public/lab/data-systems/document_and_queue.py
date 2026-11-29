"""Use a local MongoDB and Redis to verify versioned writes and repeated delivery."""
import os
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from uuid import uuid4

from celery import Celery
from celery.contrib.testing.worker import start_worker
from pymongo import MongoClient
from redis import Redis


def document_example(documents):
    documents.create_index("payment_reference", unique=True)
    order_id = documents.insert_one({
        "payment_reference": "sample-001", "version": 0, "asset": "original.png",
        "items": [{"product_id": 42, "qty": 2}],
    }).inserted_id
    assert documents.find_one({"_id": order_id})["items"][0]["qty"] == 2

    def update(asset):
        return documents.update_one(
            {"_id": order_id, "version": 0},
            {"$set": {"asset": asset}, "$inc": {"version": 1}},
        ).modified_count

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(update, ["one.png", "two.png"])) == [0, 1]
    result = documents.find_one({"_id": order_id})
    assert result["version"] == 1
    assert update("stale.png") == 0
    assert documents.find_one({"_id": order_id}) == result
    print("MongoDB: one of two writers succeeded; a stale update preserved the valid asset")


def redis_example(cache, prefix):
    key = f"{prefix}:cached"
    cache.set(key, "old", px=150)
    assert cache.get(key) == "old"
    deadline = monotonic() + 2
    while cache.get(key) is not None and monotonic() < deadline:
        sleep(0.02)
    assert cache.get(key) is None

    channel = f"{prefix}:notifications"
    with cache.pubsub() as listener:
        listener.subscribe(channel)
        assert listener.get_message(timeout=2)["type"] == "subscribe"
        assert cache.publish(channel, "visible") == 1
        assert listener.get_message(timeout=2)["data"] == "visible"
    assert cache.publish(channel, "disconnected") == 0
    with cache.pubsub() as listener:
        listener.subscribe(channel)
        assert listener.get_message(timeout=2)["type"] == "subscribe"
        assert listener.get_message(timeout=0.2) is None

    stream = f"{prefix}:stream"
    message_id = cache.xadd(stream, {"job": "42"})
    cache.expire(stream, 90)
    cache.xgroup_create(stream, "jobs", id="0")
    pending = cache.xreadgroup("jobs", "worker-a", {stream: ">"}, count=1)
    assert pending[0][1][0][0] == message_id
    _, claimed, _ = cache.xautoclaim(stream, "jobs", "worker-b", min_idle_time=0, count=1)
    assert claimed[0][0] == message_id
    assert cache.xack(stream, "jobs", message_id) == 1
    print("Redis: TTL expired; Pub/Sub missed offline message; Stream redelivered the same entry ID")


def celery_example(redis_url, jobs, prefix):
    app = Celery("lab", broker=redis_url, backend=redis_url)
    app.conf.update(task_default_queue=prefix, result_expires=90, task_ignore_result=False)

    @app.task(name="lab.complete_job", acks_late=True)
    def complete_job(job_id):
        result = jobs.update_one({"_id": job_id}, {"$setOnInsert": {"state": "done"}}, upsert=True)
        return result.upserted_id is not None

    with start_worker(app, perform_ping_check=False, pool="solo"):
        first = complete_job.delay("job-42").get(timeout=15)
        duplicate = complete_job.delay("job-42").get(timeout=15)
    assert first is True and duplicate is False
    assert jobs.count_documents({"_id": "job-42", "state": "done"}) == 1
    print("Celery: two deliveries completed exactly one durable insert")


if __name__ == "__main__":
    prefix = f"lab_data_systems_{uuid4().hex[:12]}"
    redis_url = os.environ["LAB_REDIS_URL"]
    with MongoClient(os.environ["LAB_MONGO_URI"], serverSelectionTimeoutMS=3000) as mongo:
        db = mongo[prefix]
        try:
            document_example(db.orders)
            with Redis.from_url(redis_url, decode_responses=True) as redis:
                redis_example(redis, prefix)
            celery_example(redis_url, db.jobs, prefix)
        finally:
            mongo.drop_database(prefix)
