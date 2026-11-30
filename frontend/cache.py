import time

import redis.asyncio as redis

from metrics import CACHE_ERRORS


class PhotoCache:
    def __init__(self, url=None, client=None, ttl=3600, skip_secs=2.0):
        # tiny timeouts: a dead/partitioned Redis must not slow reads down
        self.r = client or redis.from_url(url, socket_timeout=0.3, socket_connect_timeout=0.3)
        self.ttl = ttl
        self.skip_secs = skip_secs
        self._down_until = 0.0

    def _usable(self):
        return time.monotonic() >= self._down_until

    def _fail(self):
        CACHE_ERRORS.inc()
        # stop paying the timeout per request
        self._down_until = time.monotonic() + self.skip_secs  

    async def get(self, key):
        if not self._usable():
            return None
        try:
            return await self.r.get(key)
        except Exception:
            self._fail()
            return None

    async def set(self, key, value):
        if not self._usable():
            return
        try:
            await self.r.set(key, value, ex=self.ttl)
        except Exception:
            self._fail()

    async def delete(self, *keys):
        # deletion correctness does not depend on this -> reads check the Directory first.
        # only frees memory
        try:
            await self.r.delete(*keys)
        except Exception:
            self._fail()

    async def close(self):
        try:
            await self.r.aclose()
        except Exception:
            pass
