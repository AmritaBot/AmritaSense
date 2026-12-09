> **Now you at:** [English](README.md) | [简体中文](README.ZHCN.MD)

<center>
<img src="./docs/public/Amrita.png" alt="Logo" width="200" height="200">

<h1>AmritaSense</h1>

<p>
  <b>通用编排与控制流引擎</b><br>
  <i>让业务逻辑与控制流彻底解耦，践行组合优于继承。</i>
</p>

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

大多数编排库递给你一个图编辑器和一个共享状态袋。AmritaSense 递给你的是一套**指令集**：`IF`、`WHILE`、`TRY`、`CALL`、`JMP`——编译成地址，由程序计数器推进执行。业务逻辑留在普通的函数里，控制流不必再藏进你的处理函数。

## 一眼看懂区别

```python
# 图引擎：控制流活在字符串、连线和路由表里
flow.add_node("gate", check_ready)
flow.add_edge("gate", "ship", when="ready")
flow.add_edge("gate", "hold", when="not_ready")

# AmritaSense：控制流就是代码，引擎负责把它编译成地址
IF(check_ready, ship).ELSE(hold)
```

`render()` 会把那个 `IF` 展开成一个条件节点加两条条件跳转。运行时解释器不做任何遍历——它只移动程序计数器。

| | 常见的图引擎 | AmritaSense |
| --- | --- | --- |
| 控制流 | 连线加路由字符串 | `IF` / `WHILE` / `TRY` / `JMP` 编译成偏移 |
| 一次分支的代价 | 一次查表加一次分发 | 一次整数跳转 |
| 提前跳出循环 | 专用节点或解绕连线 | `BreakLoop`，或作为指令的 `BREAK_LOOP()` |
| 子流程 | 共享父级状态的嵌套节点 | `CALL` / `INVOKE`，带自己依赖的真正的调用帧 |
| 恢复执行 | 从节点输入重新跑 | 还原指针快照后继续 |

## 它到底是什么

在 AmritaSense 里，一个工作流不是图，而是一段被编译成线性指令流的程序，由一台小型虚拟机执行：指针向量充当程序计数器，另有显式的返回地址栈和显式的上下文栈。分支是整数偏移，循环是向后跳转，调用是 `CALL`/`RET`，结构化错误处理是跳转目标地址。这些全部在编译期算好，运行期没有任何查表。

正因为控制流是真的，过去那些别扭的场景就不再是特例：从循环中间跳出去、让流程停在原处之后再从同一位置继续、以真正的调用帧进入子工作流并带上自己的依赖作用域。**没有逐边调度，随时可中断，表达能力不设天花板。**

## 核心特性

- **一等公民的控制流**——`IF(cond, do).ELIF(cond2, do2).ELSE(other)`、`WHILE(cond).ACTION(body)`、`DO(body).WHILE(cond)`，提前退出用 `BreakLoop`。当单节点循环体太局促时，原生变体 `NATIVE_IF` / `NATIVE_WHILE` / `NATIVE_DO` 接受整块组合，`BREAK_LOOP()` 与 `CONTINUE()` 作为指令出现，而不是抛异常。
- **调用也是指令**——`JMP`、`CALL(to, from_adr=...)` 配合 `RET`、`INVOKE`，以及让地址更好读的 `ALIAS`。返回地址放在显式栈上，递归与重入只是栈的纪律问题。
- **结构化错误处理**——`Try(do).CATCH(Exc, handler).THEN(on_success).FINALLY(cleanup)`，编译成跳转目标，而不是让异常穿过节点边界继续上漂。
- **中断、挂起与上下文栈**——`INT` 把解释器状态（指针、异常忽略表、注入参数、返回地址栈）快照到上下文栈再跳转，`IRET` 弹出快照并还原；`PUSH_CONTEXT` / `POP_CONTEXT` 手动做同一件事；`RESET` 结束流程并丢弃状态，`SUSPEND` 结束流程但保留状态以便恢复。要从外部把运行中的流程停住，`SuspendObjectStream` 为挂起信号与恢复信号各持一个 Future：`await stream.wait_to_suspend()` 在检查点真正阻塞后返回，`stream.resume()`（同步调用）放行。
- **调用、分叉与批量**——`CALL` / `RET` 与 `INVOKE` 都在当前解释器内执行：同一份依赖缓存、同一个对象流，不会在你的注入外面多套一层帧。需要独立成家的流程时用 `fork_interpreter`，子解释器有自己的指针、依赖缓存与生命周期作用域，并挂在父级下供 `wait_all` / `terminate_all` 收敛——不想共用父级对象流就显式传 `object_io=`——一条响应流只服务一个消费者，因此各自要读响应流的并发分叉得各配一条。`BATCH_RUN` 负责批量扇出，不必手写 gather。
- **内置调试器**——`from amrita_sense.debugger import *`：按 tag 或地址下断点，`dis` / `disassemble` 反汇编，`where` / `backtrace` 看现场，`step`、`step_over`、`step_out`、`cont`（同步版，供 REPL 使用）以及给已有事件循环准备的 `*_async` 版本。打开 `_unsafe.__flags__.RESCUE_ON_PANIC` 后，流程 panic 时会落进交互式 `(sdb)`；无终端环境则附加 `PanicReport` 并把原异常继续抛出。
- **声明式依赖注入**——参数按名字与类型匹配：`Depends(provider)`、`use_cache`、生成器 provider 带生命周期 `scope`（`call` / `dispatch` / `workflow`）与确定的析构顺序，`None` 是合法值时用 `optional=True`，`max_concurrency` 用于限制同一声明同时在飞的解析数量。
- **事件**——`on_event`、`Matcher`、`EventRegistry` 与 `TRIGGER_EVENT`，让事件驱动的处理器走同一套节点与注入机制。
- **可扩展的指令集**——继承 `SelfCompileInstruction` 就能加自己的指令；它在编译期展开成内建指令，运行期零额外成本。
- **轻**——纯 Python，七个运行时依赖。`bench_compile_only` 在笔记本级硬件上渲染含十万节点的链条约需 0.1 秒。

## 安装

```bash
pip install amrita-sense
```

支持 Python 3.10 到 3.15，CI 全版本覆盖。

## 快速开始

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

分支的条件本身也是节点——`IF` 的条件是一个返回 `bool` 的普通节点，所以它可以异步、可以被注入、也可以被挂起：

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


# `extract()` 返回拼好的指令块，之后和其它组合一样 render 即可。
flow = IF(ready, ship).ELSE(hold)
inter = WorkflowInterpreter(flow.extract().render())

if __name__ == "__main__":
    asyncio.run(inter.run())
```

`demos/` 下有 26 个可直接运行的脚本，涵盖依赖注入、跳转与调用、原生循环、子工作流隔离、批量执行、单步执行与调试器。

## 文档

完整指南、概念解释与 API 参考见 **[sense.amritabot.com](https://sense.amritabot.com)**。

## 性能测试

`benchmark.py` 是一套自包含的基准，共 36 个场景，覆盖控制流、
跳转与调用、中断、异常处理、事件分发、依赖注入、组合、并发、
批量执行与内存。

```bash
uv run benchmark.py                  # 每个场景测 5 次，打印表格
uv run benchmark.py --runs 20        # 更多样本，误差棒更紧
uv run benchmark.py --list           # 列出已注册场景
uv run benchmark.py --quiet          # 只输出表格，不要逐次日志
uv run benchmark.py --no-warmup      # 跳过每个场景的预热
```

每个场景报告为均值 ± 1 个标准差。一次运行会写出三份产物：原始样本
与宿主信息写入 `benchmark-results.json`，JUnit 报告写入
`benchmark-results.xml`，Markdown 表格写入 `benchmark-summary.md`——两个
版本之间可以机械地 diff，而不是靠肉眼比。`--no-json`、`--no-junit`、
`--no-summary` 可分别关掉对应输出。

CI 会在每个受支持的 Python 版本上跑这套基准：结果发布为 check 报告并
写入 job summary，产物按版本分别上传。

## 参与贡献

欢迎贡献。请先读 [CONTRIBUTING.md](CONTRIBUTING.md) 与我们的[行为准则](CODE_OF_CONDUCT.md)。

## 许可证

Apache V2，见 [LICENSE](LICENSE)。

## AIGC 内容授权政策

AACLP V1，见 [POLICY_OF_AIGC](./POLICY_OF_AIGC)（[官方链接](https://github.com/AmritaBot/AACLP)）。
