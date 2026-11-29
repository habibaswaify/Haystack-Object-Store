import httpx


class DirectoryUnavailable(Exception):
    pass

class DirectoryClient:
    def __init__(self, base_url, transport=None):
        self.client = httpx.AsyncClient(base_url=base_url.rstrip("/"),
                                        timeout=httpx.Timeout(3.0, connect=1.0),
                                        transport=transport)

    async def _call(self, method, path, **kw):
        try:
            return await self.client.request(method, path, **kw)
        except Exception as e:
            raise DirectoryUnavailable(str(e)) from e

    async def register(self, meta: dict) -> None:
        # POST/me tadata json {"id","replicas","sizes","format","deleted"} -> 200/201
        r = await self._call("POST", "/metadata", json=meta)
        if r.status_code not in (200, 201):
            raise DirectoryUnavailable(f"register returned {r.status_code}: {r.text[:100]}")

    async def get(self, pid: str):
        # Return metadata dict, or None if unknown
        # GET /metadata/{id}  -> 200 json (same shape) | 404 if unknown
        r = await self._call("GET", f"/metadata/{pid}")
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise DirectoryUnavailable(f"get returned {r.status_code}")
        return r.json()

    async def mark_deleted(self, pid: str) -> bool:
        # True if the photo existed and is now marked deleted, False if unknown
        # DELETE /metadata/{id}  -> 200/204 marks deleted | 404 if unknown
        r = await self._call("DELETE", f"/metadata/{pid}")
        if r.status_code == 404:
            return False
        if r.status_code not in (200, 204):
            raise DirectoryUnavailable(f"delete returned {r.status_code}")
        return True

    async def healthy(self) -> bool:
        try:
            # GET /healthz -> 200
            r = await self.client.get("/healthz", timeout=1.0)
            return r.status_code == 200
        except Exception:
            return False

    async def close(self):
        await self.client.aclose()
