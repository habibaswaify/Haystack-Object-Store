
import os
import json
import logging
import redis

logger = logging.getLogger(__name__)

REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))

r = redis.Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    db=0,
    decode_responses=True,
    socket_connect_timeout=2,
    socket_timeout=2
)

CACHE_TTL = 3600


def cache_set(photo_id: str, data: dict):
    """
    Save metadata in Redis for one hour.
    """

    try:
        r.set(
            f"photo:{photo_id}",
            json.dumps(data),
            ex=CACHE_TTL
        )
        return True

    except (redis.RedisError, TypeError, ValueError):
        logger.exception("Could not save metadata to Redis")
        return False


def cache_get(photo_id: str):
    """
    Retrieve metadata from Redis.
    """

    try:
        data = r.get(f"photo:{photo_id}")

        if data:
            return json.loads(data)

    except (redis.RedisError, json.JSONDecodeError):
        logger.exception("Could not retrieve metadata from Redis")

    return None


def cache_delete(photo_id: str):
    """
    Remove metadata from Redis.
    """

    try:
        r.delete(f"photo:{photo_id}")
        return True

    except redis.RedisError:
        logger.exception("Could not invalidate Redis metadata")
        return False


def cache_health():
    """
    Check whether Redis is available.
    """

    try:
        return bool(r.ping())

    except redis.RedisError:
        return False
