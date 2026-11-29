import os
import redis
import json

REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))

r = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0, decode_responses=True)

def cache_set(photo_id: str, data: dict):
    try:
        r.set(f"photo:{photo_id}", json.dumps(data), ex=3600)
    except Exception:
        pass

def cache_get(photo_id: str):
    try:
        data = r.get(f"photo:{photo_id}")
        if data:
            return json.loads(data)
    except Exception:
        pass
    return None

def cache_delete(photo_id: str):
    try:
        r.delete(f"photo:{photo_id}")
    except Exception:
        pass