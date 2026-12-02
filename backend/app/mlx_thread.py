"""Run all MLX work (MedGemma, the Kokoro voice) on one long-lived thread.

FastAPI runs sync endpoints on a pool of worker threads. A model loaded on one of them failed when used
from another ("There is no Stream(gpu, 1) in current thread", mlx 0.32.4 + mlx-vlm 0.7.11,
when MedGemma was preloaded by /api/warmup). Earlier it only worked because requests often reused the
same worker. Sending every MLX call to the same thread removes that luck.

    on_mlx(fn, *args, **kwargs)  -> fn's result, run on the MLX thread (directly if already on it)
"""
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, TypeVar

T = TypeVar("T")
_NAME = "mlx-worker"
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=_NAME)


def on_mlx(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    if threading.current_thread().name.startswith(_NAME):
        return fn(*args, **kwargs)  # already there (nested call): run directly, never wait on ourselves
    return _pool.submit(fn, *args, **kwargs).result()


if __name__ == "__main__":
    # what it guarantees: every call runs on the same thread, nested calls do not deadlock
    names = {on_mlx(lambda: threading.current_thread().name) for _ in range(5)}
    nested = on_mlx(lambda: on_mlx(lambda: "nested ok"))
    with ThreadPoolExecutor(4) as ex:
        names |= set(ex.map(lambda _: on_mlx(lambda: threading.current_thread().name), range(8)))
    assert len(names) == 1 and nested == "nested ok", names
    print("PASSED mlx_thread: 13 calls from 5 threads all ran on", names.pop())
