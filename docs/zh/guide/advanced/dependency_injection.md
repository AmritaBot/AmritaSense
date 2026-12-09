# 依赖注入

AmritaSense 工作流引擎集成了依赖注入（Dependency Injection, DI）系统，为工作流节点提供了强大的依赖解析和注入能力。这种集成使得节点函数可以声明其依赖项，而引擎会在执行时自动解析并注入这些依赖。

## 概述：节点与事件的 DI 机制

在 AmritaSense 中，每个工作流节点本质上都是一个可调用的函数。通过依赖注入机制，这些函数可以声明它们需要的各种依赖项，包括：

- **工作流解释器实例**：通过 `POINTER_DEPENDS` 获取当前 `WorkflowInterpreter`
- **地址计算工具**：通过 `ADDR`、`NEAR_OFFSET`、`FAR_OFFSET` 动态计算节点地址
- **自定义依赖提供者**：任何返回所需类型值的函数都可以作为依赖提供者

依赖注入系统在节点执行前进行依赖解析，确保所有声明的依赖都能被正确提供。如果依赖解析失败，工作流将抛出相应的异常并终止执行。

## 基本用法：Depends() 声明

别被“依赖注入”这个名字吓到，落到代码里其实很简单：给参数加一个默认值。`Depends()` 接收一个提供者函数，返回一个依赖工厂，节点执行时由引擎调用它，把真正的值取出来。

### 基本语法

```python
from amrita_sense.hook.matcher import Depends
from amrita_sense.runtime.deps import POINTER_DEPENDS, ADDR, NEAR_OFFSET


@Node()
def my_node(dependency_value: ReturnType = Depends(dependency_provider_function)):
    # 使用 dependency_value
    pass
```

`Depends` 也可以写在注解里（配合 `Annotated`），详见 [`Annotated` 声明](#annotated-声明)。

### 内置依赖工具

AmritaSense 提供了几个内置的依赖工具函数，位于 `amrita_sense.runtime.deps` 模块中：

- `POINTER_DEPENDS`：注入当前的 `WorkflowInterpreter` 实例
- `ADDR(alias)`：注入指定别名节点的绝对地址（`PointerVector`）
- `NEAR_OFFSET(alias)`：注入指定别名节点的近偏移量（`int`）
- `FAR_OFFSET(alias)`：注入指定别名节点的远偏移量（`PointerVector`）

### 使用示例

```python
from amrita_sense.runtime.deps import POINTER_DEPENDS, ADDR, NEAR_OFFSET
from amrita_sense.runtime.workflow import WorkflowInterpreter
from amrita_sense.types import PointerVector


@Node()
def navigation_node(
    pc: WorkflowInterpreter = Depends(POINTER_DEPENDS),
    target_addr: PointerVector = Depends(ADDR("my_target")),
    offset: int = Depends(NEAR_OFFSET("my_target")),
):
    # 使用解释器进行跳转操作
    pc.jump_to(target_addr)
    # 或者使用偏移量进行相对跳转
    pc.jump_offset(offset)
```

## 并发解析与运行时注入

AmritaSense 的依赖注入系统支持并发解析和运行时注入，这意味着：

1. **并发安全**：依赖解析过程是线程安全的，可以在并发环境中安全使用
2. **运行时动态性**：依赖值在节点执行时才被计算，而不是在工作流编译时
3. **上下文感知**：依赖提供者函数可以访问当前的工作流上下文

依赖注入系统会自动处理同步和异步依赖提供者函数。如果依赖提供者是异步函数，系统会自动等待其完成；如果是同步函数，则直接调用。

### 异步依赖示例

```python
async def async_dependency():
    # 模拟异步操作
    await asyncio.sleep(0.1)
    return "async_result"


@Node()
def async_node(result: str = Depends(async_dependency)):
    print(f"Received: {result}")
```

### 并发上限

`Depends(f, max_concurrency=N)` 限制同一个声明同一时间最多允许多少次调用在进行中。
额度属于 `Depends` 对象，而不是提供者函数：

```python
SessionDep = Depends(get_session, max_concurrency=5)  # 共用一份额度


@Node()
def first(session: Session = SessionDep): ...


@Node()
def second(session: Session = SessionDep): ...
```

在每个使用点各写一个 `Depends(get_session, max_concurrency=5)`，得到的是各自
独立的额度，即使它们调用的是同一个提供者。额度跟着声明本身走，跨事件循环共用
同一份，不会每个循环各算一份。

对普通提供者，许可只覆盖调用本身；对生成器提供者，许可会一直持有到资源清理
执行完毕，也就是说 `yield` 依赖在整个作用域内都占着它的名额。

这也带来一种要留神的情况：外层占着名额等内层解析，内层又在等这个名额，两边就卡住了。同一作用域内别嵌套解析同一个长生命周期声明；需要多个长生命周期资源时，拆成不同的声明。另外，同一个提供者、相同参数、同一个 scope 的多个生成器声明会复用同一个资源，只有真正创建它的那次占用额度。

## 事件与钩子集成

AmritaSense 对节点和事件处理器使用相同的依赖匹配机制。这意味着事件回调也可以声明 `Depends(...)` 依赖项，运行时在调用回调前会解析这些依赖。

```python
from amrita_sense.hook.matcher import Depends


async def on_event(event: Any, pc: WorkflowInterpreter = Depends(POINTER_DEPENDS)):
    # 事件处理器同样可以通过 Depends 获取运行时上下文
    pass
```

事件/钩子系统通过与节点执行相同的 `MatcherFactory` 机制解析依赖，因此整个引擎中的行为是一致的。

## 关键行为：返回 None 会直接结束工作流

依赖注入系统有一个重要的行为特性：**如果依赖提供者函数返回 `None`，整个工作流将被终止**，除非该声明使用 `Depends(f, optional=True)` 显式放宽。

这个设计决策基于以下考虑：

1. **明确的失败语义**：`None` 被视为依赖解析失败的明确信号
2. **避免空值传播**：防止 `None` 值在工作流中传播导致难以调试的问题
3. **快速失败原则**：在依赖无法满足时立即失败，而不是继续执行可能产生错误结果的逻辑

### 处理可选依赖

如果参数的合法取值就是 `None`，直接声明即可：

```python
def get_maybe_value() -> str | None:
    return None if some_condition else "value"


@Node()
def safe_node(value: str | None = Depends(get_maybe_value, optional=True)):
    ...
```

`optional=True` 放宽的是**返回值**，不是解析过程：提供者抛出的异常、或它自己
的参数无法补齐，依旧按原样失败。

当"缺失"必须与"解析结果是 `None`"区分开时，把值包一层，并保持 `optional=False`：

```python
def optional_dependency():
    # 可能返回 None，但这不是错误
    if some_condition:
        return "value"
    else:
        return OptionalValue(None)  # 使用包装类或其他非 None 值


class OptionalValue:
    def __init__(self, value):
        self.value = value
```

### 错误处理

当依赖提供者返回 `None`、且声明没有加 `optional=True` 时，该节点的依赖解析失败，工作流会抛出 `DependsResolveFailed`（属于 `DependsException`）。它是一个普通异常，因此可以用 `Try`/`CATCH` 捕获：

```python
def failing_dependency() -> str | None:
    return None


@Node()
def needs_dependency(value: str = Depends(failing_dependency)) -> None:
    print("不会执行到这里")


@Node()
def on_failure(exc_val: DependsInjectFailed) -> None:
    print(f"已捕获依赖失败：{exc_val}")


Try(needs_dependency).CATCH(DependsInjectFailed, on_failure)
```

`CATCH` 按异常类型匹配，因此没有任何处理者认领的异常会继续向上传播——`CATCH(ValueError, ...)` 不会吞掉 `KeyError`。处理节点还可以直接声明异常本身：`exc_type`、`exc_val`、`exc_tb` 与其他依赖一样可被注入。

这种设计确保了依赖注入系统的健壮性和可预测性，同时为开发者提供了清晰的错误处理机制。

## DI 结果缓存

先说结论：`WorkflowInterpreter` 内部维护了一份 DI 结果缓存（`_di_cache`），用来避免在参数类型相同的情况下，对同一个节点反复做依赖解析。

### 工作原理

缓存键由**节点函数标识** + 参数指纹组成（指针位置不参与——同一节点函数在不同调用点共享缓存条目）：

- **函数标识**：`id(node.func)` —— 节点底层的函数对象
- **参数指纹**：基于 `_ava_args` 和 `_ava_kwargs` 的类型指纹

工具函数 `_fingerprint_args()` 按以下方式生成参数指纹：

1. 对每个位置参数提取 `type(arg).__name__`
2. 对每个关键字参数提取 `(key, type(v).__name__)`（排序以保证稳定性）
3. 合并后取 hash

```python
# 缓存键的简化示意
code = _fingerprint_args(ava_args, ava_kwargs)  # 无额外参数时用缓存的 args_hash
cache_key = hash((id(node.func), code))
```

缓存载体是 `cachetools` 的 `LRUCache`，最大容量 2048 条。缓存满时按最近最少使用策略淘汰。每个条目存储 `(static_kwargs, non_cacheable_factories)`——见下方 `cacheable`。

### `cacheable` / `use_cache` 工厂

`DependsFactory(cacheable=True)`（推荐写法为 `Depends(f, use_cache=True)`）的提供者在**写入缓存时解析一次**，结果存入缓存。`cacheable=False`（默认）的提供者按原样存储，**每次调用**重新解析——适用于有副作用或取值随时间变化的提供者。该区分与缓存有效性（`hash_trustable`）正交。

对**生成器**提供者而言，共享与否由 `scope` 而非 `use_cache` 决定，参见[生成器依赖与生命周期](#生成器依赖与生命周期)。

### 缓存生命周期

- **初始化**：`WorkflowInterpreter.__init__()` 中创建，携带初始参数指纹。
- **查询**：解析节点依赖前，先检查 `_di_cache.payload` 是否有匹配键。命中则直接使用缓存的静态关键字参数，跳过静态依赖解析。
- **每次调用都重新解析的工厂**：缓存条目中 `cacheable=False` 的工厂每次调用都会重新解析。
- **失效**：修改 `_ava_args` 或 `_ava_kwargs` 会将 `hash_trustable` 设为 `False`（缓存是否仍然可信的标记），表示参数指纹可能过期。调用 `rehash_args()` 重新计算并恢复信任。若新指纹与旧值不同，整个缓存被清空。
- **禁用**：设置 `__flags__.WORKFLOW_DI_NO_CACHE = True` 完全关闭缓存。

### 代码示例

```python
from amrita_sense._unsafe import __flags__
from amrita_sense.runtime.workflow import WorkflowInterpreter

# 默认：DI 缓存开启
pc = WorkflowInterpreter(rendered, extra_args=(my_service,))
await pc.run()  # 循环体的第二次迭代将复用缓存的 DI 结果

# 为有副作用的提供者禁用缓存
__flags__.WORKFLOW_DI_NO_CACHE = True
pc2 = WorkflowInterpreter(rendered)
await pc2.run()  # 每个节点从头重新解析依赖
```

## DI 预加载缓存

启用 `__flags__.WORKFLOW_DI_PRELOAD_CACHE` 后，解释器在 `run()` 初始化阶段为**每个节点**预解析依赖注入——在第一个节点执行之前完成。

### 工作原理

1. `run()` 在解析完运行时参数后调用 `_refresh_di_cache_full()`
2. 方法使用临时 `PointerVector` + `advance_pointer()` 遍历整个工作流图
3. 为每个节点启动一个异步任务，解析 DI 并将结果存入 `_di_cache.payload`
4. 这些任务按 `WORKFLOW_DI_PRELOAD_BATCH`（默认 10）分批并发执行
5. 预加载器尊重缓存容量上限——若 `_di_cache.payload` 达到最大容量（2048），跳过剩余节点以避免缓存被反复淘汰
6. 预加载完成后主循环启动——每次 `_call()` 均为缓存命中

### 性能特征

| 方面           | 无预加载               | 有预加载                    |
| -------------- | ---------------------- | --------------------------- |
| **启动延迟**   | 极低                   | 与图大小 × 批量数成正比     |
| **逐节点延迟** | 首次访问：完整 DI 解析 | 始终：缓存命中（O(1) 查找） |
| **内存**       | 随节点访问惰性增长     | 启动时为所有节点预分配      |
| **最适合**     | 短工作流、一次性执行   | 长时间循环、节点重复访问    |

### 代码示例

```python
from amrita_sense._unsafe import __flags__

__flags__.WORKFLOW_DI_PRELOAD_CACHE = True
__flags__.WORKFLOW_DI_PRELOAD_BATCH = 20  # 提高并行度

pc = WorkflowInterpreter(rendered)
await pc.run()  # 第一个节点运行前，所有节点的 DI 已预解析完成
```

## 缓存限制与标志冲突

### `NO_DEPENDENCY_META_CACHE` 冲突

同时设置 `WORKFLOW_DI_PRELOAD_CACHE = True` 和 `NO_DEPENDENCY_META_CACHE = True` 会抛出 `RuntimeError`。预加载机制依赖缓存的 `DependencyMeta`（来自 `sign_func`）进行高效批量解析——禁用元数据缓存会使预加载不可靠。

### `WORKFLOW_DI_NO_CACHE` 冲突

同时设置 `WORKFLOW_DI_NO_CACHE = True` 和 `WORKFLOW_DI_PRELOAD_CACHE = True` 也会抛出 `RuntimeError`。这两个标志意图矛盾：一个禁用缓存，另一个预填充缓存。

### `hash_trustable` 守卫

调用 `_refresh_di_cache_full()` 时若 `hash_trustable` 为 `False`，将抛出 `DependsResolveFailed`。修改 DI 参数后务必调用 `rehash_args()` 以确保缓存完整性。

## `Annotated` 声明

`Depends` 既可以写在默认值里，也可以写在注解里。两种写法等价，但同一个参数不得同时使用：

```python
from typing import Annotated

from amrita_sense.hook.matcher import Depends


@Node()
def my_node(
    by_default: ReturnType = Depends(provider),
    by_annotation: Annotated[ReturnType, Depends(provider)] = ...,
): ...
```

参与类型匹配的只有 `Annotated` 里的那个类型，其余元数据一律忽略。若出现多个 `Depends` 标记，**最后一个**生效。该行为对齐 FastAPI 的 `analyze_param`。

| 声明                                       | 结果                               |
| ------------------------------------------ | ---------------------------------- |
| `x: T`                                     | 必需——先按关键字匹配，再按类型遍历 |
| `x: T = value`                             | 可选，关键字未命中时保留 `value`   |
| `x: T = Depends(f)`                        | 由 `f` 注入                        |
| `x: Annotated[T, Depends(f)]`              | 由 `f` 注入                        |
| `x: Annotated[T, Depends(f)] = value`      | 由 `f` 注入，`value` 被忽略        |
| `x: Annotated[T, Depends(f)] = Depends(g)` | `DependsDeclarationError`          |
| `x: Annotated[T, "其他元数据"]`            | 等价于 `x: T`                      |

声明有误时会在**构造**节点/处理器阶段就抛出 `DependsDeclarationError`，而不是等到运行时。

## 生成器依赖与生命周期

提供者也可以写成生成器，这类依赖会多一层生命周期：`yield` 之前的值被注入，之后的部分当作清理逻辑，等作用域结束时再执行：

```python
from collections.abc import AsyncIterator


async def get_session() -> AsyncIterator[Session]:
    session = Session()
    try:
        yield session
    finally:
        await session.close()


@Node()
async def handler(session: Session = Depends(get_session, scope="workflow")): ...
```

裸生成器函数（`def ... yield`、`async def ... yield`）与已经用 `@contextmanager` / `@asynccontextmanager` 装饰过的提供者都支持。

### 作用域

| 作用域       | 何时关闭                       |
| ------------ | ------------------------------ |
| `"call"`     | 请求该依赖的那次节点调用返回后 |
| `"dispatch"` | 当前事件派发的所有处理器跑完后 |
| `"workflow"` | 解释器停止时                   |

`"call"` 在节点内可用，`"dispatch"` 在事件处理器内可用，`"workflow"` 两者都可用。不写 `scope` 时取该解析点可用的最宽作用域——节点为 `"workflow"`，事件处理器为 `"dispatch"`。

给非生成器提供者声明 `scope` 会抛出 `DependsDeclarationError`；声明的 scope 在当前解析点不可用则抛出 `DependsInjectFailed`。

清理顺序与声明顺序相反，且即使节点抛异常也会执行。生成器 `yield None` 与普通提供者返回 `None` 一样视为解析失败（声明了 `optional=True` 时则当作正常值注入），清理逻辑仍会执行。

当一轮运行以 panic 或挂起结束时，`"workflow"` 作用域**不会**关闭：这两种情况都可以恢复，因此资源会保留到解释器被终止。`await interpreter.terminate()` 会释放它们，且可重复调用。

### 共享与去重

资源以「提供者 + 实参指纹 + 作用域」为键。两个节点依赖同一个 `"workflow"` 作用域的提供者时会拿到**同一个实例**；两个解析者同时争用同一个键时只会执行一次计算，而不会把资源开两次。

生成器提供者不进入 DI 结果缓存——LRU 淘汰会让它的清理逻辑变成孤儿——因此预加载也会跳过它们。

### 嵌套依赖

提供者自身也可以声明 `Depends` 参数。子依赖走同一条带生命周期的解析路径，因此嵌套的生成器会注册到调用方的作用域上，与它一起清理。

### 数据库会话

ORM 会话建议使用 `scope="call"`——会话在一次节点调用内开、关，这是最安全的默认。只有确实需要跨整个运行共享时才放宽到 `"workflow"`。
