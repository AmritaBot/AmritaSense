"""Tests for `Depends(optional=...)` and `Depends(max_concurrency=...)`.

`optional` relaxes the injected *value* (None becomes acceptable) but must not
relax resolution: a provider whose own parameters cannot be filled, or one that
raises, still fails exactly as before.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from amrita_sense.di import DependencyStore, LifecycleScope, Scope
from amrita_sense.exceptions import DependsDeclarationError
from amrita_sense.hook.matcher import (
    MISSING,
    Depends,
    DependsFactory,
    MatcherFactory,
)


async def _inject(
    factories: dict[str, DependsFactory],
    session_kwargs: dict[str, Any] | None = None,
    session_args: list[Any] | None = None,
    store: DependencyStore | None = None,
    lifecycles: dict[Scope, LifecycleScope] | None = None,
) -> tuple[bool, dict[str, Any]]:
    kwargs: dict[str, Any] = {}
    ok = await MatcherFactory._do_runtime_resolve(
        runtime_args={},
        runtime_kwargs=factories,
        args2update=[],
        kwargs2update=kwargs,
        session_args=list(session_args or []),
        session_kwargs=session_kwargs or {},
        exception_ignored=(),
        store=store,
        lifecycles=lifecycles,
    )
    return ok, kwargs


class TestOptionalValue:
    @pytest.mark.asyncio
    async def test_optional_provider_returning_none_is_injected(self):
        async def nothing() -> None:
            return None

        ok, kwargs = await _inject({"x": Depends(nothing, optional=True)})
        assert ok is True
        assert kwargs == {"x": None}

    @pytest.mark.asyncio
    async def test_plain_provider_returning_none_still_skips(self):
        async def nothing() -> None:
            return None

        ok, kwargs = await _inject({"x": Depends(nothing)})
        assert ok is False
        assert kwargs == {}

    @pytest.mark.asyncio
    async def test_optional_does_not_swallow_a_missing_sub_dependency(self):
        async def needs(a: int) -> int:
            return a

        ok, kwargs = await _inject({"x": Depends(needs, optional=True)})
        assert ok is False
        assert kwargs == {}

    @pytest.mark.asyncio
    async def test_optional_does_not_swallow_provider_exceptions(self):
        async def boom() -> None:
            raise ValueError("provider exploded")

        with pytest.raises(Exception, match="Some exceptions") as info:
            await _inject({"x": Depends(boom, optional=True)})
        inner = getattr(info.value, "exceptions", [info.value])[0]
        assert "provider exploded" in str(inner)

    @pytest.mark.asyncio
    async def test_optional_value_reaches_the_other_parameters(self):
        async def nothing() -> None:
            return None

        async def seven() -> int:
            return 7

        ok, kwargs = await _inject(
            {
                "x": Depends(nothing, optional=True),
                "y": Depends(seven),
            },
            session_kwargs={"z": 3},
        )
        assert ok is True
        assert kwargs == {"x": None, "y": 7}

    @pytest.mark.asyncio
    async def test_factory_reports_missing_instead_of_none(self):
        async def needs(a: int) -> int:
            return a

        factory = Depends(needs)
        assert await factory.resolve() is MISSING

    @pytest.mark.asyncio
    async def test_optional_generator_yielding_none_is_injected(self):
        async def resource() -> AsyncGenerator[None, None]:
            yield None

        lifecycles = {Scope.CALL: LifecycleScope(Scope.CALL)}
        ok, kwargs = await _inject(
            {"x": Depends(resource, optional=True, scope="call")},
            lifecycles=lifecycles,
        )
        assert ok is True
        assert kwargs == {"x": None}
        await lifecycles[Scope.CALL].aclose()


class TestConcurrencyLimit:
    @pytest.mark.asyncio
    async def test_limit_caps_in_flight_calls(self):
        running = 0
        peak = 0

        async def slow() -> int:
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            try:
                await asyncio.sleep(0.01)
                return 1
            finally:
                running -= 1

        dep = Depends(slow, max_concurrency=2)
        assert await asyncio.gather(*(dep.resolve() for _ in range(8)))
        assert peak == 2

    @pytest.mark.asyncio
    async def test_one_declaration_is_one_budget(self):
        running = 0
        peak = 0

        async def slow() -> int:
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            try:
                await asyncio.sleep(0.01)
                return 1
            finally:
                running -= 1

        dep = Depends(slow, max_concurrency=1)
        await asyncio.gather(*(dep.resolve() for _ in range(4)))
        assert peak == 1

    @pytest.mark.asyncio
    async def test_separate_declarations_do_not_share_the_budget(self):
        running = 0
        peak = 0

        async def slow() -> int:
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            try:
                await asyncio.sleep(0.01)
                return 1
            finally:
                running -= 1

        first = Depends(slow, max_concurrency=1)
        second = Depends(slow, max_concurrency=1)
        await asyncio.gather(first.resolve(), second.resolve())
        assert peak == 2

    @pytest.mark.asyncio
    async def test_no_limit_means_no_cap(self):
        running = 0
        peak = 0

        async def slow() -> int:
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            try:
                await asyncio.sleep(0.01)
                return 1
            finally:
                running -= 1

        dep = Depends(slow)
        await asyncio.gather(*(dep.resolve() for _ in range(5)))
        assert peak == 5

    @pytest.mark.asyncio
    async def test_generator_holds_the_permit_until_teardown(self):
        events: list[str] = []

        @asynccontextmanager
        async def resource() -> AsyncGenerator[str, None]:
            events.append("open")
            try:
                yield "v"
            finally:
                events.append("close")

        dep = Depends(resource, max_concurrency=1, scope="call")
        lifecycles = {Scope.CALL: LifecycleScope(Scope.CALL)}
        store = DependencyStore()
        await MatcherFactory._resolve_scoped(dep, [], {}, store, lifecycles, None)
        assert events == ["open"]
        sem = dep._semaphore()
        assert sem is not None
        assert sem.value == 0

        await lifecycles[Scope.CALL].aclose()
        assert events == ["open", "close"]
        assert sem.value == 1

    @pytest.mark.asyncio
    async def test_reused_value_does_not_take_a_second_permit(self):
        @asynccontextmanager
        async def resource() -> AsyncGenerator[str, None]:
            yield "v"

        dep = Depends(resource, max_concurrency=1, scope="dispatch")
        lifecycles = {Scope.DISPATCH: LifecycleScope(Scope.DISPATCH)}
        store = DependencyStore()
        for _ in range(3):
            await MatcherFactory._resolve_scoped(dep, [], {}, store, lifecycles, None)
        sem = dep._semaphore()
        assert sem is not None
        await lifecycles[Scope.DISPATCH].aclose()
        assert sem.value == 1


class TestLimitDeclaration:
    @pytest.mark.parametrize("bad", [0, -1, 1.5, "2", True])
    def test_invalid_limit_is_rejected(self, bad: Any):
        async def provider() -> int:
            return 1

        with pytest.raises(DependsDeclarationError):
            Depends(provider, max_concurrency=bad)

    @pytest.mark.parametrize("bad", ["false", 1, 0, None])
    def test_non_bool_optional_is_rejected(self, bad: Any):
        async def provider() -> int:
            return 1

        with pytest.raises(DependsDeclarationError):
            Depends(provider, optional=bad)

    def test_limit_defaults_to_none(self):
        async def provider() -> int:
            return 1

        assert Depends(provider).max_concurrency is None
        assert Depends(provider).optional is False
