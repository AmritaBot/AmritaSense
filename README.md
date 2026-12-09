<center>
<img src="./docs/public/Amrita.png" alt="Logo" width="200" height="200">

<h1>AmritaSense</h1>

<p>
    <a href="https://img.shields.io/pypi/v/amrita-sense">
      <img src="https://img.shields.io/pypi/v/amrita-sense?color=blue&style=flat-square" alt="PyPI Version">
    </a>
    <a href="https://www.python.org/">
      <img src="https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13%20%7C%203.14%20%7C%203.15-blue?logo=python&style=flat-square" alt="Python Version">
    </a>
    <a href="LICENSE">
      <img src="https://img.shields.io/github/license/AmritaBot/AmritaSense?style=flat-square" alt="License">
    </a>
    <a href="https://discord.gg/byAD3sbjjj">
      <img src="https://img.shields.io/badge/Discord-Project.Amrita-blue?logo=discord&style=flat-square" alt="Discord">
    </a>
    <a href="https://qm.qq.com/q/9J23pPZN3a">
      <img src="https://img.shields.io/badge/QQ-1006893368-blue?style=flat-square" alt="QQ Group">
    </a>
  </p>

> ### _"Sense is all you need."_

</center>

AmritaSense is a **general-purpose workflow orchestration engine** that replaces the graph model with an **instruction set architecture**—a workflow is not a diagram of nodes and edges, but a program compiled into a linear instruction stream and executed by a small virtual machine.

## Why AmritaSense?

Graph engines make you think in nodes and edges: wire up handlers, thread a state object through them, and hope the router covers every branch. AmritaSense lets you write the same orchestration the way you write code—`if`, `while`, `try`, calls and jumps—and compiles it into address arithmetic. Nothing is simulated at runtime: the interpreter walks a program counter over the instruction array, and every branch is an offset that was already computed during `render()`.

Because the control flow is real, the awkward cases stop being special: breaking out of the middle of a loop, resuming a flow exactly where it stopped, entering a sub-workflow as a genuine call frame with its own dependency scope. **No per-edge scheduling, interrupt anywhere, no expressive ceiling.**

## Core Features

- **First-class control flow**—`IF(cond, do).ELIF(cond2, do2).ELSE(other)`, `WHILE(cond).ACTION(body)`, `DO(body).WHILE(cond)`, and `BreakLoop` for early exit. When a single-node body is too tight, the native variants `NATIVE_IF` / `NATIVE_WHILE` / `NATIVE_DO` accept whole compositions, with `BREAK_LOOP()` and `CONTINUE()` as instructions instead of exceptions.
- **Calls are instructions too**—`JMP`, `CALL(to, from_adr=...)` paired with `RET`, `INVOKE`, and `ALIAS` for readable addresses. Return addresses live on an explicit stack, so recursion and re-entrancy are plain stack discipline.
- **Structured error handling**—`Try(do).CATCH(Exc, handler).THEN(on_success).FINALLY(cleanup)`, compiled into jump targets rather than allowing an exception to leak across node boundaries.
- **Interrupt and suspend**—`INT` / `IRET` with `PUSH_CONTEXT` / `POP_CONTEXT`, plus `RESET` and `SUSPEND`. Externally, `SuspendObjectStream` exposes suspend/resume as futures, so a debugger or a human can stop a flow on a node boundary and continue it later.
- **Sub-workflows**—`CALL` / `INVOKE` into child interpreters with their own dependency cache, object stream and lifecycle; `fork_interpreter`, `wait_all` and `terminate_all` for fan-out; `BATCH_RUN` for bulk execution of many sub-workflows.
- **Debugger included**—`from amrita_sense.debugger import *` gives you breakpoints by tag or address, `dis` / `disassemble`, `where` / `backtrace`, `step`, `step_over`, `step_out` and `cont` (synchronous, for a REPL) plus the `*_async` forms for code that already has an event loop. Flipping `_unsafe.__flags__.RESCUE_ON_PANIC` drops an interactive `(sdb)` prompt when a flow panics; headless runs get a `PanicReport` attached and the original exception re-raised.
- **Dependency injection by declaration**—parameters are matched by name and type: `Depends(provider)`, `use_cache`, generator providers with a lifecycle `scope` (`call` / `dispatch` / `workflow`) and deterministic teardown, `optional=True` when `None` is a legitimate value, and `max_concurrency` to cap how many resolutions of one declaration may be in flight.
- **Events**—`on_event`, `Matcher`, `EventRegistry` and `TRIGGER_EVENT` route event-driven handlers through the same node and injection machinery.
- **Extensible instruction set**—subclass `SelfCompileInstruction` to add your own instruction; it expands into built-in instructions at compile time and costs nothing at runtime.
- **Small**—pure Python with seven runtime dependencies. `bench_compile_only` renders a 100,000-node chain in roughly 0.1 s on laptop-class hardware.

## Installation

```bash
pip install amrita-sense
```

Python 3.10 through 3.15 are supported and tested in CI.

## Quick Start

```python
import asyncio

from amrita_sense import Node, WorkflowInterpreter


@Node()
async def hello() -> None:
    print("Hello, AmritaSense!")


inter = WorkflowInterpreter(hello.as_compose().render())

if __name__ == "__main__":
    asyncio.run(inter.run())
```

Branches are nodes as well—the condition of an `IF` is an ordinary node returning `bool`, so it can be async, injected, or suspended like anything else:

```python
import asyncio

from amrita_sense import IF, Node, WorkflowInterpreter


@Node()
def ready() -> bool:
    return True


@Node()
def ship() -> None:
    print("shipping")


@Node()
def hold() -> None:
    print("holding")


# `extract()` returns the composed instruction block; render it like any other composition.
flow = IF(ready, ship).ELSE(hold)
inter = WorkflowInterpreter(flow.extract().render())

if __name__ == "__main__":
    asyncio.run(inter.run())
```

`demos/` holds 26 runnable scripts covering dependency injection, jumps and calls, native loops, sub-workflow isolation, batch runs, step-by-step execution and the debugger.

## Documentation

Full guides, concept explanations, and API reference at **[sense.amritabot.com](https://sense.amritabot.com)**.

## Benchmarks

`benchmark.py` is a self-contained suite of 36 scenarios covering control flow,
jump/call, interrupt, exception handling, event dispatch, dependency injection,
composition, concurrency, batch execution and memory.

```bash
uv run benchmark.py                  # 5 measured runs per scenario, prints a table
uv run benchmark.py --runs 20        # more samples, tighter error bars
uv run benchmark.py --list           # list registered scenarios
uv run benchmark.py --quiet          # table only, no per-run chatter
uv run benchmark.py --no-warmup      # skip the per-scenario warm-up pass
```

Each scenario is reported as mean ± 1 stdev. A run writes three artifacts—raw
samples plus host metadata to `benchmark-results.json`, a JUnit report to
`benchmark-results.xml`, and a Markdown table to `benchmark-summary.md`—so two
revisions can be diffed mechanically instead of eyeballed. `--no-json`,
`--no-junit` and `--no-summary` drop the respective output.

CI runs the suite on every supported Python version: the results are published
as a check report and in the job summary, and the artifacts are uploaded per
version.

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) and our [Code of Conduct](CODE_OF_CONDUCT.md).

## License

Apache V2. See [LICENSE](LICENSE).

## AIGC Content Licensing Policy

AACLP V1. See [POLICY_OF_AIGC](./POLICY_OF_AIGC) ([Official Link](https://github.com/AmritaBot/AACLP)) for details.
