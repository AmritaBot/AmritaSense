# Composition & Execution

This chapter answers two questions: how nodes become a workflow, and how that workflow runs. If you just want to get two nodes wired up and running, the “Composition” and “Execution” sections are enough; where arguments come from can wait until the “Dependency declaration” section at the end.

## Nodes

In AmritaSense, the usual way to declare a node is the `@Node()` decorator. For example:

```python
@Node()
def my_fun(): ...
```

The `Node()` decorator takes three parameters:

```python
def Node(
    tag: str | None = None,
    wrap_to_async: bool = True,
    address_able: bool = True,
): ...
```

**Here is what each one does:**

- `tag`: the node label used to **identify** the node, handy for external breakpoints, debugging, and visualization. See [Execution & Interrupt](/guide/concepts/exec_and_interrupt). For now, just remember that tags can repeat.
- `wrap_to_async`: whether to wrap a **synchronous function** into an asynchronous one.
- `address_able`: whether the node may be referenced by other nodes (via `ALIAS`, covered later).

`@Node()` returns a `Node` object. It inherits from `BaseNode`, implements `__call__`, and carries the original function plus its metadata. That means it can take part in composition as a node, and it can also be called like a plain function; the call signature comes from the original function.

So how do we chain nodes together? That is what composition is for.

## Composition

A single node cannot run on its own. We compose it: composition links nodes together and defines their positional relationship. In AmritaSense the `>>` operator expresses that order:

```python
compose: NodeCompose = node1 >> node2
```

Once composed, the next step is **rendering** (think of it as compiling). `.render()` returns a new object, `NodeComposeRendered`, so this step needs its own variable:

```python
comp_rendered: NodeComposeRendered = compose.render()
```

With that, the preparation is done. Next, let it run.

## Execution

A rendered composition is still just a **data container holding nodes**; what actually executes it is the interpreter, `WorkflowInterpreter`. Before getting hands-on, take a look at its constructor:

```python
def __init__(
    self,
    node_compose: AbstractCompose[AddressCalculator] | SelfCompileInstruction,
    object_io: SuspendObjectStream[Any] | None = None,
    *,
    exception_ignored: tuple[type[BaseException], ...] = (),
    extra_args: tuple = (),
    extra_kwargs: dict[str, Any] | None = None,
    addr_stack: Stack[PointerVector] | None = None,
    context_stack: Stack[InterpreterContext] | None = None,
    middleware: Callable[["WorkflowInterpreter"], Awaitable[Any]] | None = None,
    parent_interpreter: WorkflowInterpreter | None = None,
): ...
```

### Parameters before `*`

- `node_compose`: the composition to run. It can be an `AbstractCompose` (such as `NodeComposeRendered`) or a `SelfCompileInstruction`. You do not need to know what self-compiled instructions are yet; the advanced chapters cover them. For now, just know that control-flow instructions such as `IF()` and `WHILE` are `SelfCompileInstruction`s and expand into node compositions automatically.
- `object_io`: the object input/output stream. It provides cooperative suspend/resume and streaming output to nodes.

### Keyword-only parameters after `*`

These must be passed as keywords, not positionally.

- `exception_ignored`: a tuple of exception types to ignore. They are not caught by the internal `Try`/`CATCH` chain and keep propagating upward. The signature default is `()`, but the interpreter always appends `InterruptNotice` and `BreakLoop` on top (turn that off with `__flags__.DISABLE_EXC_IGNORED`).
- `extra_args`: extra positional arguments, injected into internal functions by matching on **type**.
- `extra_kwargs`: extra keyword arguments, injected by matching on **parameter name**.
- `addr_stack`: a pre-filled return address stack, usually only needed when restoring a scene or building a child interpreter.
- `context_stack`: a pre-filled context stack, used for context save/restore.
- `middleware`: an optional async callable that receives the current `WorkflowInterpreter`, so you can run custom logic around every step.
- `parent_interpreter`: the parent interpreter, through which a child interpreter shares the outer state.

Dependency injection details live in [Dependency declaration](#dependency-declaration) below; skip it for now if you like.

### Running the workflow

There are two ways:

1. `run()` executes the whole workflow.
2. `run_step_by()` runs node by node. It is an async generator: every value it yields is one execution cycle.

Example:

```python
inter = WorkflowInterpreter(...)

if __name__ == "__main__":
    asyncio.run(inter.run())


# or:
async def main():
    inter = WorkflowInterpreter(...)
    async for resp in inter.run_step_by():
        # each cycle gives you the output produced in that step
        ...


if __name__ == "__main__":
    asyncio.run(main())
```

Note that `run()` is a coroutine: hand it to an event loop, do not call it directly.

## Dependency declaration

This concept feels abstract at first. If you have used `FastAPI` or `NoneBot2`, AmritaSense resolves dependencies in much the same way, so you can skim the buildup. If you have not, no problem — we will go through it step by step.

**In short**: a node function's parameters need values from outside. Those values can be constants, outputs of other nodes, or global dependencies provided by the `WorkflowInterpreter`. AmritaSense fills them in automatically by parameter type and name.

### What counts as a “dependency”?

Suppose you have a function `my_fun`:

```python
async def my_fun(a: int, b: int) -> int:
    return a + b
```

This function depends on `a` and `b` and returns an integer. We call those two formal parameters declarations of **dependencies**.

Dependency injection and matching, abstractly, is the process of **binding provided values to parameters at runtime**.

Next, let us look at how the values get in.

### Passing and binding arguments

Arguments come in through the `extra_args` and `extra_kwargs` parameters of the `WorkflowInterpreter` constructor. Here is the division of labour:

- `extra_args`: available positional arguments, matched against parameters by **type**.
- `extra_kwargs`: available keyword arguments, matched against parameters by **name**. A name hit is injected directly and **is not type-checked**.

Precedence: a name hit wins. If the parameter name is present in `extra_kwargs`, that value is used and type matching never runs.

::: tip
If any parameter fails to resolve, that step stops and the workflow halts. You can catch it with `Try`/`CATCH` on `DependsResolveFailed` (a subclass of `DependsException`); dependencies declared as `Depends(f, optional=True)` may resolve to `None` and are not affected by this rule.
:::

Rules alone stay abstract, so here is an example:

```python
# assume you have a positional tuple a and a keyword dict b
a = (MyType(), MyOtherType())
b = {"arg": MyOtherType()}


# define a node my_func
@Node()
def my_func(arg: MyType): ...


interpreter = WorkflowInterpreter(my_func.as_compose(), extra_args=a, extra_kwargs=b)

...
```

This runs, but what gets injected is `MyOtherType()` — the key in `b` happens to be named `arg`, so the name match succeeds. Name matching does not look at types, so a mismatch only surfaces later, when the function actually uses the value. If you want type matching to apply, avoid a same-named key, or pass only `extra_args`.

Now the second example:

```python
# assume you have a positional tuple a and a keyword dict b
a = (MyOtherType(),)
b = {"other_arg": MyType()}


# define a node my_func
@Node()
def my_func(arg: MyType): ...


interpreter = WorkflowInterpreter(my_func.as_compose(), extra_args=a, extra_kwargs=b)

...
```

This one raises: the key in `b` is `other_arg`, which does not match the parameter `arg`, so resolution falls back to `extra_args` and looks for a matching type — but `a` only holds a `MyOtherType`, which does not match either.

::: warning
Function signatures cannot use `*args` or `**kwargs`; those parameters cannot be matched. Also, anything injected via `extra_args` **must** declare a type on the parameter, otherwise resolution fails with an error.
:::
