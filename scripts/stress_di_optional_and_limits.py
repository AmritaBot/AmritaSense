"""Stress checks for Depends(optional=...) and Depends(max_concurrency=...) on PR #86."""

from __future__ import annotations

import asyncio
import gc
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from amrita_sense.di import DependencyStore, LifecycleScope, Scope
from amrita_sense.hook.matcher import Depends, MatcherFactory

RESULTS: list[tuple[str, str]] = []


def record(name: str, value: str) -> None:
    RESULTS.append((name, value))
    print(f"{name:<34} {value}")


async def limit_correctness() -> None:
    for limit, calls in ((8, 2000), (64, 2000), (None, 2000)):
        state = {"now": 0, "peak": 0}

        async def work() -> int:
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
            try:
                await asyncio.sleep(0.001)
                return 1
            finally:
                state["now"] -= 1

        dep = Depends(work, max_concurrency=limit) if limit else Depends(work)
        start = time.perf_counter()
        results = await asyncio.gather(*(dep.resolve() for _ in range(calls)))
        elapsed = time.perf_counter() - start
        assert all(r == 1 for r in results), "lost a result"
        record(
            f"peak in flight (limit={limit})",
            f"{state['peak']:>5}  {'OK' if limit is None or state['peak'] <= limit else 'BROKEN'}  "
            f"{calls / elapsed:,.0f} calls/s",
        )


async def throughput() -> None:
    async def noop() -> int:
        return 42

    for limit in (1, 4, 16, 64, None):
        dep = Depends(noop, max_concurrency=limit) if limit else Depends(noop)
        calls = 20000
        start = time.perf_counter()
        await asyncio.gather(*(dep.resolve() for _ in range(calls)))
        elapsed = time.perf_counter() - start
        record(
            f"plain provider (limit={limit})",
            f"{elapsed * 1e3:7.1f} ms  {calls / elapsed:>12,.0f} calls/s",
        )


async def optional_overhead() -> None:
    async def returns_none() -> None:
        return None

    calls = 20000
    for label, dep in (
        ("plain", Depends(returns_none)),
        ("optional", Depends(returns_none, optional=True)),
        ("limit=32", Depends(returns_none, max_concurrency=32)),
    ):
        start = time.perf_counter()
        for _ in range(calls):
            await MatcherFactory._do_runtime_resolve(
                runtime_args={},
                runtime_kwargs={"x": dep},
                args2update=[],
                kwargs2update={},
                session_args=[],
                session_kwargs={},
                exception_ignored=(),
            )
        elapsed = time.perf_counter() - start
        record(
            f"handler injection ({label})",
            f"{elapsed * 1e3:7.1f} ms  {calls / elapsed:>12,.0f} injections/s",
        )


async def lifecycle_limit() -> None:
    open_now = 0
    peak = 0
    opened = 0
    closed = 0

    @asynccontextmanager
    async def session(tag: int) -> AsyncGenerator[int, None]:
        nonlocal open_now, peak, opened, closed
        open_now += 1
        opened += 1
        peak = max(peak, open_now)
        try:
            await asyncio.sleep(0.002)
            yield tag
        finally:
            open_now -= 1
            closed += 1

    dep = Depends(session, max_concurrency=4, scope="call")
    calls = 300

    async def one(i: int) -> int:
        lifecycles = {Scope.CALL: LifecycleScope(Scope.CALL)}
        try:
            return await MatcherFactory._resolve_scoped(
                dep, [], {"tag": i}, DependencyStore(), lifecycles, None
            )
        finally:
            await lifecycles[Scope.CALL].aclose()

    start = time.perf_counter()
    values = await asyncio.gather(*(one(i) for i in range(calls)))
    elapsed = time.perf_counter() - start
    assert sorted(values) == list(range(calls)), "wrong values"
    assert opened == closed == calls, (opened, closed)
    record(
        "generator permit (limit=4)",
        f"peak {peak}  opened {opened}  closed {closed}  "
        f"{'OK' if peak <= 4 else 'BROKEN'}  {calls / elapsed:,.0f} sessions/s",
    )


def loop_retention() -> None:
    async def noop() -> int:
        return 1

    dep = Depends(noop, max_concurrency=4)
    gc.collect()
    before = len(gc.get_objects())
    for _ in range(500):
        asyncio.run(dep.resolve())
    gc.collect()
    after = len(gc.get_objects())
    record("objects after 500 loops", f"delta {after - before:+d}")


async def soak() -> None:
    async def work() -> int:
        await asyncio.sleep(0)
        return 1

    dep = Depends(work, max_concurrency=16, optional=True)
    start = time.perf_counter()
    for _ in range(20):
        await asyncio.gather(*(dep.resolve() for _ in range(1000)))
    elapsed = time.perf_counter() - start
    record(
        "soak 20k resolutions",
        f"{elapsed * 1e3:7.1f} ms  {20000 / elapsed:>12,.0f} calls/s",
    )


async def main() -> None:
    await limit_correctness()
    await throughput()
    await optional_overhead()
    await lifecycle_limit()
    await soak()
    print("\nall stress checks finished")


if __name__ == "__main__":
    asyncio.run(main())
    loop_retention()
