import asyncio
import logging

from metrics import PENDING

log = logging.getLogger("reconciler")
SIZES = ("full", "thumb")


class Reconciler:
    # background repair of replica writes/deletes that failed while a store was down
    def __init__(self, stores, directory, interval=5.0):
        self.stores, self.directory, self.interval = stores, directory, interval
        self.pending = set()

    def add_put(self, pid, store):
        self.pending.add(("put", pid, store))
        PENDING.set(len(self.pending))

    def add_delete(self, pid, store):
        self.pending.add(("delete", pid, store))
        PENDING.set(len(self.pending))

    async def run(self):
        while True:
            await asyncio.sleep(self.interval)
            await self.run_once()

    async def run_once(self):
        for item in list(self.pending):
            try:
                done = await self._try(item)
            except Exception as e:  # keep the loop alive no matter what
                log.warning("repair %s failed: %s", item, e)
                done = False
            if done:
                self.pending.discard(item)
        PENDING.set(len(self.pending))

    async def _try(self, item):
        # if the front end itself restarts, pending items are lost. 
        # correctness is unaffected because reads always validate against the Directory first and 
        # every read tries all replicas
        
        op, pid, store = item
        if op == "delete":
            return await self.stores.delete(store, pid)
        meta = await self.directory.get(pid)
        if meta is None or meta.get("deleted"):
            # photo is gone, nothing to repair
            return True                       
        others = [n for n in self.stores.names if n != store]
        for size in SIZES:
            # only redundancy/space is affected
            data = await self.stores.read_any(others, pid, size)
            if not await self.stores.put(store, pid, size, data):
                return False
        return True
