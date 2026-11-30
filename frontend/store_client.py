import random
import time

import httpx

from metrics import STORE_REQUESTS


class NotFound(Exception):
    pass


class StoreUnavailable(Exception):
    pass


class StoreClient:
    def __init__(self, urls: dict, transports: dict = None, down_secs: float = 10.0):
        self.names = list(urls)
        self.down_secs = down_secs
        self.down_until = {n: 0.0 for n in urls}
        self.clients = {
            n: httpx.AsyncClient(base_url=u.rstrip("/"),
                                 timeout=httpx.Timeout(3.0, connect=1.0),
                                 limits=httpx.Limits(max_keepalive_connections=0),
                                 transport=(transports or {}).get(n))
            for n, u in urls.items()
        }

    # breaker bookkeeping
    def _is_up(self, n):
        return time.monotonic() >= self.down_until[n]

    def _fail(self, n, op):
        self.down_until[n] = time.monotonic() + self.down_secs
        STORE_REQUESTS.labels(n, op, "error").inc()

    def _ok(self, n, op, result="ok"):
        self.down_until[n] = 0.0
        STORE_REQUESTS.labels(n, op, result).inc()

    # operations
    async def put(self, n, pid, size, data: bytes) -> bool:
        # PUT /objects/{id}/{size}  raw bytes -> 200/201/204
        try:
            r = await self.clients[n].put(f"/objects/{pid}/{size}", content=data,
                                          headers={"Content-Type": "application/octet-stream"},
                                          timeout=httpx.Timeout(10.0, connect=1.0))
        except Exception:
            self._fail(n, "put")
            return False
        if r.status_code in (200, 201, 204):
            self._ok(n, "put")
            return True
        self._fail(n, "put")
        return False

    async def delete(self, n, pid) -> bool:
        try:
            r = await self.clients[n].delete(f"/objects/{pid}")
        except Exception:
            self._fail(n, "delete")
            return False
        # DELETE /objects/{id} -> 200/204/404
        if r.status_code in (200, 204, 404):
            self._ok(n, "delete")
            return True
        self._fail(n, "delete")
        return False

    async def read_any(self, names, pid, size) -> bytes:
        # try replicas starting with healthy ones first
        up = [n for n in names if self._is_up(n)]
        random.shuffle(up)
        # suspected-down ones only as last resort
        order = up + [n for n in names if n not in up]   
        not_found, errors = 0, 0
        for n in order:
            try:
                r = await self.clients[n].get(f"/objects/{pid}/{size}")
            except Exception:
                self._fail(n, "get")
                errors += 1
                continue
            # GET /objects/{id}/{size}  -> 200 bytes | 404 not found
            if r.status_code == 200:
                self._ok(n, "get")
                return r.content
            if r.status_code == 404:
                self._ok(n, "get", "not_found")
                not_found += 1
                continue
            self._fail(n, "get")
            errors += 1
        if errors == 0 and not_found > 0:
            raise NotFound()
        raise StoreUnavailable()

    async def healthy(self, n) -> bool:
        try:
            # GET /healthz
            r = await self.clients[n].get("/healthz", timeout=1.0)
        except Exception:
            return False
        return r.status_code == 200

    async def close(self):
        for c in self.clients.values():
            await c.aclose()
