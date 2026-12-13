import asyncio
import concurrent.futures
import os
from functools import partial

DEFAULT_MAX_WORKERS = 4


def _detect_workers():
    raw = os.environ.get("SHAKALIZATOR_WORKERS", "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, min(os.cpu_count() or 1, DEFAULT_MAX_WORKERS))


WORKERS = _detect_workers()
_POOL = None


def pool():
    global _POOL
    if _POOL is None:
        _POOL = concurrent.futures.ThreadPoolExecutor(
            max_workers=WORKERS,
            thread_name_prefix="shakal-worker",
        )
    return _POOL


def map_sync(func, items):
    items = list(items)
    if not items:
        return []
    if WORKERS <= 1 or len(items) == 1:
        return [func(item) for item in items]
    return list(pool().map(func, items))


async def run(func, *args):
    if WORKERS <= 1:
        return func(*args)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(pool(), partial(func, *args))


async def map_async(func, items):
    items = list(items)
    if not items:
        return []
    if WORKERS <= 1 or len(items) == 1:
        return [func(item) for item in items]
    loop = asyncio.get_running_loop()
    futures = [loop.run_in_executor(pool(), func, item) for item in items]
    return list(await asyncio.gather(*futures))
