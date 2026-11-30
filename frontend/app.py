import asyncio
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST

from cache import PhotoCache
from directory_client import DirectoryClient, DirectoryUnavailable
from metrics import CACHE_HITS, CACHE_MISSES, observe_read, render
from processing import process_image
from reconciler import Reconciler
from store_client import NotFound, StoreClient, StoreUnavailable

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
SIZES = ("full", "thumb")
log = logging.getLogger("frontend")


def from_env():
    directory = DirectoryClient(os.getenv("DIRECTORY_URL", "http://directory:8000"))
    urls = dict(p.split("=", 1) for p in
                os.getenv("STORE_URLS", "store1=http://store1:8000,store2=http://store2:8000").split(","))
    stores = StoreClient(urls)
    cache = PhotoCache(url=os.getenv("CACHE_URL", "redis://cache1:6379/0"))
    return directory, stores, cache


def create_app(directory, stores, cache):
    reconciler = Reconciler(stores, directory)

    @asynccontextmanager
    async def lifespan(_app):
        task = asyncio.create_task(reconciler.run())
        yield
        task.cancel()
        await asyncio.gather(directory.close(), stores.close(), cache.close(), return_exceptions=True)

    app = FastAPI(lifespan=lifespan)
    app.state.reconciler = reconciler

    # health metrics
    @app.get("/livez")
    # container liveness only which is used by docker health check
    async def livez():                      
        return {"status": "alive"}

    @app.get("/healthz")
    async def healthz():   
        # check whether the system can serve reads                 
        d_ok, *s_ok = await asyncio.gather(directory.healthy(), *(stores.healthy(n) for n in stores.names))
        if d_ok and any(s_ok):
            return {"status": "ok", "stores_up": sum(s_ok)}
        return JSONResponse({"status": "unavailable", "directory": d_ok, "stores_up": sum(s_ok)}, status_code=503)

    @app.get("/metrics")
    async def metrics():
        return Response(render(), media_type=CONTENT_TYPE_LATEST)

    # Upload : validate PNG -> make full+thumb WebP -> write both sizes to BOTH stores 
    # -> register in Directory (only after the stores accepted the photo)
    async def put_replica(name, pid, blobs):
        res = await asyncio.gather(*(stores.put(name, pid, size, data) for size, data in blobs.items()))
        return all(res)

    @app.post("/photos")
    async def upload(request: Request):
        body = await request.body()
        if not body.startswith(PNG_MAGIC):
            raise HTTPException(400, "body must be a PNG")
        loop = asyncio.get_running_loop()
        try:   
            # keep pillow off the event loop so /healthz stays responsive
            full, thumb = await loop.run_in_executor(None, process_image, body)
        except Exception:
            raise HTTPException(400, "could not decode PNG")
        pid = uuid.uuid4().hex
        blobs = {"full": full, "thumb": thumb}

        results = await asyncio.gather(*(put_replica(n, pid, blobs) for n in stores.names))
        ok = [n for n, good in zip(stores.names, results) if good]
        if not ok: 
            # durability policy: at least one full replica                                  
            await asyncio.gather(*(stores.delete(n, pid) for n in stores.names))
            raise HTTPException(503, "no store accepted the photo")
        try:
            await directory.register({"id": pid, "replicas": list(stores.names),
                                      "sizes": list(SIZES), "format": "webp", "deleted": False})
        except DirectoryUnavailable:
            await asyncio.gather(*(stores.delete(n, pid) for n in ok))
            raise HTTPException(503, "directory unavailable")
        for n in stores.names:
            if n not in ok:
                # copy it over later, when the replica is back                          
                reconciler.add_put(pid, n)
        return JSONResponse({"id": pid}, status_code=201)

    # Read: Directory (404 if unknown/deleted) -> Redis photo cache -> store replicas
    async def _read(pid, size):
        try:
            meta = await directory.get(pid)
        except DirectoryUnavailable:
            raise HTTPException(503, "directory unavailable")
        if meta is None or meta.get("deleted"):
            raise HTTPException(404, "not found")
        media = f"image/{meta.get('format') or 'webp'}"
        key = f"photo:{pid}:{size}"

        data = await cache.get(key)
        if data is not None:
            CACHE_HITS.inc()
            return Response(data, media_type=media)
        CACHE_MISSES.inc()

        replicas = [r for r in (meta.get("replicas") or []) if r in stores.names] or stores.names
        try:
            data = await stores.read_any(replicas, pid, size)
        except NotFound:
            raise HTTPException(404, "not found")
        except StoreUnavailable:
            raise HTTPException(503, "no store replica reachable")
        await cache.set(key, data)
        return Response(data, media_type=media)

    @app.get("/photos/{pid}")
    async def read(pid: str, size: str = "full"):
        if size not in SIZES:
            raise HTTPException(400, "size must be full or thumb")
        t0 = time.perf_counter()
        try:
            return await _read(pid, size)
        finally:
            observe_read(time.perf_counter() - t0)

    # Delete : mark deleted in Directory first (reads 404 immediately even if cached)
    # drop cache keys -> delete on stores (failures retried by the reconciler)
    @app.delete("/photos/{pid}")
    async def delete(pid: str):
        try:
            # 1. source of truth first
            existed = await directory.mark_deleted(pid)    
        except DirectoryUnavailable:
            raise HTTPException(503, "directory unavailable")
        if not existed:
            raise HTTPException(404, "not found")
        # 2. free cache memory
        await cache.delete(*(f"photo:{pid}:{s}" for s in SIZES)) 
         # 3. stores  
        results = await asyncio.gather(*(stores.delete(n, pid) for n in stores.names))  
        for n, ok in zip(stores.names, results):
            if not ok:
                # retried until the replica is back
                reconciler.add_delete(pid, n)               
        return Response(status_code=204)

    return app


app = create_app(*from_env())
