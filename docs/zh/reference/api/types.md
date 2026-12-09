# 类型系统

AmritaSense 的类型系统提供了工作流执行所需的核心数据结构。

## Stack

```python
class Stack(Generic[T]):
    """A thread-safe, bounded stack implementation used for managing execution
    state in the workflow engine.

    This stack is used for both the execution pointer stack and the return
    address stack, providing LIFO operations with overflow protection.
    """
```

**核心特性**:

- **线程安全**: 使用内部锁确保并发安全
- **溢出保护**: 默认最大容量为 1024 个元素
- **类型安全**: 泛型实现，支持任意类型

**主要方法**:

- `push(item: T) -> None`: 压入元素
- `pop() -> T`: 弹出元素（栈为空时抛出异常）
- `peek() -> T`: 查看栈顶元素（不弹出）
- `clear() -> None`: 清空栈
- `is_empty() -> bool`: 检查栈是否为空

**使用场景**:

- 执行指针栈（`_pointer`）
- 返回地址栈（`_ret_addr_stack`）

## PointerVector

```python
class PointerVector:
    """This class represents a multi-dimensional address vector used to navigate
    through nested workflow structures.

    Each dimension in the vector represents a level in the nested hierarchy,
    allowing precise addressing of nodes within complex workflow graphs.
    """
```

**核心特性**:

- **多维地址**: 支持嵌套工作流的精确寻址
- **不可变性**: 地址向量一旦创建就不能修改
- **数学运算**: 支持地址向量的加减运算

**主要属性**:

- `vector`: 底层的整数列表，表示多维地址

**主要方法**:

- `__add__(other: PointerVector) -> PointerVector`: 地址向量加法
- `__sub__(other: PointerVector) -> PointerVector`: 地址向量减法
- `__eq__(other) -> bool`: 相等性比较
- `copy() -> PointerVector`: 创建副本

**地址示例**:

- `[0]`: 第0层的第0个元素
- `[0, 2, 1]`: 第0层第0个，第1层第2个，第2层第1个元素

**寻址模式**:

- **绝对寻址**: 使用完整的地址向量
- **相对寻址**: 在同一层级内进行偏移
- **近寻址**: 修改当前层级索引，保持其他层级不变

## InterpreterContext

`InterpreterContext` 是一个数据类，存储解释器执行状态的完整快照。由 `PUSH_CONTEXT`/`POP_CONTEXT` 和 `INT`/`IRET` 用于保存/恢复工作流。

```python
@dataclass
class InterpreterContext:
    ptr: PointerVector
    exception_ignored: tuple[type[BaseException], ...]
    s_args: tuple | None = None
    s_kwargs: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    stack: Stack[PointerVector] | None = None
    exception: Exception | None = None
    flags: Flags = Flags.NONE
```

字段说明：

- `ptr`：执行指针（`PointerVector`）的快照。
- `exception_ignored`：绕过 `Try`/`CATCH` 的异常类型快照。
- `s_args` / `s_kwargs`：依赖注入参数的快照。若在 `dump_interpreter()` 中排除则为 `None`。
- `extra`：扩展数据字典，供自定义使用。
- `stack`：返回地址栈的快照。若排除则为 `None`。
- `exception`：panic 异常的快照，无 panic 则为 `None`。
- `flags`：状态寄存器的快照。`dump_interpreter()` 在构建快照时会剥掉 `HLT`，因为快照记录的是「要回到的状态」，而「主循环正停在这个节点上」不属于其中。因此恢复快照永远不会让挂起复活。

`ptr` 和 `exception_ignored` 是必填的位置参数，其余字段都有默认值，因此也可以手动构造实例并直接压入 `pc.context_stack`。

标准的生产者是 `WorkflowInterpreter.dump_interpreter()`（由 `PUSH_CONTEXT` 与 `INT` 调用），标准的消费者是 `WorkflowInterpreter.rebase_context()`（由 `IRET` 调用）。`PUSH_CONTEXT` 与 `INT` 都先构建快照，再**覆盖** `ptr` 为解析出的返回地址，因此快照中的 `ptr` 是恢复后继续执行的地址——不一定等于拍摄快照时的指针。

## Flags

`Flags` 是一个 `IntFlag`，集中保存解释器的离散控制流状态。把各位放进同一个寄存器，使快照、恢复与清空都退化为一次赋值。

| 成员   | 含义                                       |
| ------ | ------------------------------------------ |
| `NONE` | 未置任何位                                 |
| `IF`   | 处于中断处理程序内部；置位时禁止嵌套 `INT` |
| `HLT`  | 停在某个节点上；下一次运行会先跳过它       |
| `JMP`  | 本轮已跳转；主循环不得再推进指针           |

`amrita_sense.runtime.types` 另外导出 `FLAG_IF`、`FLAG_HLT`、`FLAG_JMP`——上述三个位的纯 int 镜像，在导入时由枚举派生，因此不会与枚举脱节。热路径应当用 `int(flags) & FLAG_HLT` 而非 `flags & Flags.HLT`：后者会走 `Flag.__and__`，再经 `EnumType.__call__` / `__new__` 重新包装（实测 930ns，int 形式为 80ns），而解释器每一步都要测 `HLT` 与 `JMP`。

## DICache

`DICache` 是管理 `WorkflowInterpreter` 中依赖注入结果缓存的数据类。它将参数指纹与 LRU 缓存结合，避免重复 DI 解析。

```python
@dataclass
class DICache:
    args_hash: int
    hash_trustable: bool
    payload: LRUCache[int, tuple[dict[str, Any], dict[str, Any]]] = field(
        default_factory=lambda: LRUCache(2048)
    )
```

字段说明：

- `args_hash`：当前 DI 参数类型的整数指纹，由 `_fingerprint_args()` 计算。作为缓存键 `hash((id(node.func), args_hash))` 的一部分。
- `hash_trustable`：**缓存是否仍然可信的标记**（而非哈希正确性断言），指示 `args_hash` 是否保证与当前 `_ava_args` / `_ava_kwargs` 匹配。修改这些参数时置为 `False`；调用 `rehash_args()` 恢复。为 `False` 期间，LRU payload 既不被读取也不被写入。
- `payload`：来自 `cachetools` 的 `LRUCache`，将缓存键映射到 `(static_kwargs, non_cacheable_factories)` 元组。最大 2048 条，按最近最少使用策略淘汰。`cacheable=True` 工厂的结果合并进 `static_kwargs`；`cacheable=False` 工厂每次调用重新解析。

## 事件类型

### BaseEvent

`BaseEvent` 是 AmritaSense 事件系统中所有事件的抽象基类。它是一个泛型数据类，由字符串子类型（`stringSub_T`）参数化。子类必须实现 `event_type`（属性）和 `get_event_type()`（方法）来返回事件的类型标识。

### ConstructableEvent

`ConstructableEvent` 继承自 `BaseEvent`，额外定义了一个 `constructor()` 类方法，使事件能够在工作流执行期间按需构造。它与 `TRIGGER_EVENT` 指令配合使用。

```python
@dataclass
class ConstructableEvent(BaseEvent):
    @abstractmethod
    @classmethod
    def constructor(cls, *args, **kwargs) -> Self | Awaitable[Self]: ...
```

子类必须实现 `constructor()`，可返回同步或异步结果。运行时调用此方法构建事件实例，然后通过 `MatcherFactory.trigger_event()` 分发。
