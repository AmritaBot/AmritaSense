# 编排与运行

这一章要解决两件事：节点怎么变成工作流，以及工作流怎么跑起来。如果你只想先把两个节点接起来跑通，读完「编排」和「运行」两节就够了；至于参数是从哪儿来的，可以留到最后的「依赖声明」再看。

## 节点

在 AmritaSense 中，声明节点的常用方式是使用 `@Node()` 装饰器。例如：

```python
@Node()
def my_fun(): ...
```

`Node()` 装饰器接受三个参数：

```python
def Node(
    tag: str | None = None,
    wrap_to_async: bool = True,
    address_able: bool = True,
): ...
```

**这里分别作出解释：**

- `tag`：节点的标签，用来**标识**这个节点，供外部断点调试与可视化使用，详情请见[执行与中断](/zh/guide/concepts/exec_and_interrupt)。现在你只需要记住一点：`tag` 可以重复。
- `wrap_to_async`：是否把**同步函数**包装成异步函数。
- `address_able`：是否允许这个节点被其他节点引用（通过 `ALIAS`，后面会讲到）。

`@Node()` 返回的是一个 `Node` 对象。它继承自 `BaseNode`，实现了 `__call__`，把原函数连同元信息一起包起来，所以它既能作为节点参与编排，也能像普通函数那样被直接调用；调用时的函数签名来自原函数本身。

那么，怎么把节点串起来？这就轮到编排了。

## 编排

单个节点不能直接执行，我们需要先编排。编排是把节点串起来，并定义它们之间的位置关系。在 AmritaSense 中，用 `>>` 运算符就能表达这个顺序，例如：

```python
compose: NodeCompose = node1 >> node2
```

拿到编排之后，下一步是**渲染**（也可以理解为“编译”）。`.render()` 会返回一个新的对象 `NodeComposeRendered`，所以这一步要单独分配一个变量接住它：

```python
comp_rendered: NodeComposeRendered = compose.render()
```

走到这里，前期准备就完成了。下一步，让它跑起来。

## 运行

渲染后的编排本身只是一个**装着节点的数据容器**，真正执行它的是解释器，也就是 `WorkflowInterpreter`。不过在动手之前，先看清楚它的构造函数：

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

### `*` 之前的参数

- `node_compose`：要执行的编排，可以是 `AbstractCompose`（比如 `NodeComposeRendered`）或 `SelfCompileInstruction`。自编译指令是什么你现在不用知道，后面的高级教程会讲；这里只需要记住，`IF()`、`WHILE` 这些控制流指令都是 `SelfCompileInstruction`，它们会自动展开成节点组合。
- `object_io`：对象输入输出流，负责对象 I/O，为节点提供协作式挂起/恢复和流式输出能力。

### `*` 之后的关键字参数

这些参数只能以关键字形式传入，不能按位置传。

- `exception_ignored`：一个元组，列出要忽略的异常类型。这些异常不会被内部的 `Try`/`CATCH` 捕获，而是继续向上抛出。签名上的默认值是 `()`，但引擎内部总会再追加 `InterruptNotice` 和 `BreakLoop`（可用 `__flags__.DISABLE_EXC_IGNORED` 关掉这个追加）。
- `extra_args`：额外的位置参数，按**类型**匹配后注入内部函数。
- `extra_kwargs`：额外的关键字参数，按**参数名**匹配后注入内部函数。
- `addr_stack`：预置的返回地址栈，一般只在恢复现场或构造子解释器时用到。
- `context_stack`：预置的上下文栈，用于上下文的保存与恢复。
- `middleware`：一个可选的异步可调用对象，接收当前 `WorkflowInterpreter`，可以在每一步前后插入自己的逻辑。
- `parent_interpreter`：父解释器，子解释器靠它共享外层状态。

依赖注入的细节放在[后文](#依赖声明)，这里先跳过。

### 执行工作流

有两种方式：

1. 用 `run()` 跑完整个工作流。
2. 用 `run_step_by()` 逐节点运行，它是个异步生成器，每产出一个值就是一个执行周期。

例如：

```python
inter = WorkflowInterpreter(...)

if __name__ == "__main__":
    asyncio.run(inter.run())


# 或者是：
async def main():
    inter = WorkflowInterpreter(...)
    async for resp in inter.run_step_by():
        # 每轮都能拿到这个周期里节点的输出
        ...


if __name__ == "__main__":
    asyncio.run(main())
```

注意 `run()` 是协程，得交给事件循环去跑，不能直接调用。

## 依赖声明

这个概念初看有点抽象。如果你用过 `FastAPI` 或者 `NoneBot2`，会发现 AmritaSense 的依赖工作方式几乎一样，可以直接跳过铺垫；没用过也没关系，我们一步一步来。

**简单来说**：节点函数的参数得从外面拿值。这些值可以是常数、其他节点的输出，或者 `WorkflowInterpreter` 提供的全局依赖。AmritaSense 会按参数的类型和名字，自动把它们填进去。

### 什么被视为“依赖”？

假设你有一个函数 `my_fun`，定义如下：

```python
async def my_fun(a: int, b: int) -> int:
    return a + b
```

这个函数依赖 `a` 与 `b` 两个参数，并返回一个整数。我们就把这两个**形式参数**的声明称为**依赖**。

依赖注入与匹配的过程，可以抽象地理解为**把外部给的参数动态绑定到形参上**。

接下来看这些参数是怎么传进来的。

### 传参与绑定

参数通过 `WorkflowInterpreter` 构造函数的 `extra_args` 与 `extra_kwargs` 传入。它们的分工是：

- `extra_args`：可用的位置实参，按**类型**与形参匹配。
- `extra_kwargs`：可用的关键字实参，按**参数名**与形参匹配；名字对上了就直接注入，**不做类型检查**。

两者的优先级是：名字命中优先。只要形参名出现在 `extra_kwargs` 里，就用那个值，不会再走类型匹配。

::: tip
执行时只要有任何一个参数解析失败，这一步就会中止，工作流随之停下。想接住它，可以用 `Try`/`CATCH` 捕获 `DependsResolveFailed`（它是 `DependsException` 的子类）；而声明成 `Depends(f, optional=True)` 的依赖允许取到 `None`，不受这条规则影响。
:::

光看规则还是抽象，举个例子：

```python
# 假设你手头有一个位置参数元组 a，和一个关键字参数字典 b
a = (MyType(), MyOtherType())
b = {"arg": MyOtherType()}


# 定义一个节点 my_func
@Node()
def my_func(arg: MyType): ...


interpreter = WorkflowInterpreter(my_func.as_compose(), extra_args=a, extra_kwargs=b)

...
```

这段代码能跑，但注入进去的是 `MyOtherType()`——因为 `b` 里的键名正好叫 `arg`，名字匹配成功了。名字匹配不看类型，类型对不上要等函数真正用这个值的时候才会暴露。想让类型匹配生效，就别用同名的键，或者干脆只用 `extra_args`。

再看第二个例子：

```python
# 假设你手头有一个位置参数元组 a，和一个关键字参数字典 b
a = (MyOtherType(),)
b = {"other_arg": MyType()}


# 定义一个节点 my_func
@Node()
def my_func(arg: MyType): ...


interpreter = WorkflowInterpreter(my_func.as_compose(), extra_args=a, extra_kwargs=b)

...
```

这一次会报错：`b` 里的键名是 `other_arg`，和形参 `arg` 对不上，只能退回到 `extra_args` 里按类型找，而 `a` 里只有一个 `MyOtherType`，同样不匹配。

::: warning
函数签名里不能使用 `*args` 和 `**kwargs`，这类形参没法参与匹配。另外，想通过 `extra_args` 注入的参数**必须**在形参上写出类型，否则会直接报错。
:::
