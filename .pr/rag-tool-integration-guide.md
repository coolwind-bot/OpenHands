# 在 OpenHands 0.59.0 中添加 RAG 工具的完整改造方案

## 目标

本文档面向当前 `0.59.0` 版本的 OpenHands 代码库，说明如何为 OpenHands 增加一个原生 RAG 工具。

目标效果如下：

- 输入：用户任务、编译报错、测试失败信息，或其他需要检索知识的上下文
- Agent 能力：在推理过程中主动调用 RAG 工具，检索外部或本地知识库
- 输出：将检索结果以结构化 Observation 的形式返回给 Agent，供下一轮推理使用

本文档不只是说明“改哪里”，而是给出一条可以落地执行的完整修改路径。

## 结论先行

在 `0.59.0` 中，为 OpenHands 增加一个 RAG 工具，推荐走**原生工具接入**，而不是借道 MCP。

推荐方案是：

- 新增 `RAGAction`
- 新增 `RAGObservation`
- 新增一个 CodeAct 可调用工具，例如 `search_knowledge_base`
- 在 `Runtime` 中实现实际检索逻辑
- 在 `ConversationMemory` 中把检索结果重新编码回 LLM 可见的上下文消息中

这样做的优点是：

- 事件流中有明确的 RAG 轨迹，便于调试和回放
- 不需要把 RAG 逻辑伪装成通用 MCP 调用
- 你可以精确控制检索参数、返回格式、提示词语义和后续扩展方式

## OpenHands 0.59.0 中与工具接入相关的核心链路

在这个版本里，Agent 的执行主链路如下：

1. `CodeActAgent._get_tools()` 注册可供 LLM 调用的工具 schema
2. `CodeActAgent.step()` 把工具列表连同消息历史一起发给 LLM
3. `response_to_actions()` 把 LLM 的 tool call 解析成 OpenHands 内部 `Action`
4. `AgentController._step()` 把这个 `Action` 写入 `EventStream`
5. `Runtime.on_event()` 订阅到该 `Action`，执行实际逻辑
6. `Runtime` 产出 `Observation`
7. `Observation` 再写回 `EventStream`
8. `AgentController` 收到该 `Observation` 后，再触发下一轮推理
9. `ConversationMemory.process_events()` 会把这组动作-观察重新转成 LLM 看得懂的消息历史

所以，一个完整的 RAG 集成至少要覆盖下面五层：

- 工具定义层
- 动作解析层
- 运行时执行层
- 观察结果表示层
- Prompt 历史回灌层

如果漏掉其中任意一层，RAG 工具都无法真正闭环。

## 总体改造思路

建议的实现思路是：

1. 给 OpenHands 增加一个新的工具调用入口 `search_knowledge_base`
2. 让 LLM 能够通过 function calling 调用它
3. 将该调用解析成内部动作 `RAGAction`
4. 在 Runtime 中实现 `RAGAction -> RAGObservation`
5. 把 `RAGObservation` 序列化回消息历史，让 Agent 在下一轮真正“看见”检索结果

这条链路符合 OpenHands 当前架构，不会破坏既有的 AgentController / EventStream / Runtime 主循环。

## 需要修改的代码位置

下面按模块给出完整改造范围。

### 1. 新增 ActionType 和 ObservationType

先扩展动作和观察的枚举类型。

需要修改：

- `openhands/core/schema/action.py`
- `openhands/core/schema/observation.py`

建议新增：

- `ActionType.RAG = "rag"`
- `ObservationType.RAG = "rag"`

为什么必须先改这里：

- OpenHands 的动作和观察是严格类型化的
- 后续新增 dataclass、runtime dispatch、memory serialization 都依赖这个统一类型名

## 2. 新增 RAGAction 和 RAGObservation

新增两个数据结构文件：

- `openhands/events/action/rag.py`
- `openhands/events/observation/rag.py`

建议的 `RAGAction` 字段：

- `query: str`
- `top_k: int = 5`
- `source_filter: list[str] | None = None`
- `thought: str = ""`
- `action: str = ActionType.RAG`
- `security_risk: ActionSecurityRisk = ActionSecurityRisk.UNKNOWN`

建议的 `RAGObservation` 字段：

- `content: str`
- `query: str`
- `hits: list[dict[str, Any]]`
- `observation: str = ObservationType.RAG`

然后更新导出：

- `openhands/events/action/__init__.py`
- `openhands/events/observation/__init__.py`

为什么这一步重要：

- OpenHands 在主循环中传递的是内部 `Action` / `Observation`
- 如果没有原生的动作和观察类型，后面的工具解析和 runtime 执行都无从谈起

## 3. 新增 RAG 工具 schema

在 CodeAct 工具目录中新增一个工具定义文件：

- `openhands/agenthub/codeact_agent/tools/rag.py`

工具定义应参考以下已有文件的风格：

- `tools/bash.py`
- `tools/browser.py`
- `tools/task_tracker.py`

建议新增一个工厂函数：

- `create_rag_tool(use_short_description: bool = False) -> ChatCompletionToolParam`

建议工具名为：

- `search_knowledge_base`

建议参数包括：

- `query: string`
- `top_k: integer`
- `source_filter: array[string]`

随后更新：

- `openhands/agenthub/codeact_agent/tools/__init__.py`

为什么这一步重要：

- LLM 只会看到 `CodeActAgent._get_tools()` 返回的工具列表
- 如果工具没有注册到 CodeActAgent 中，模型永远不可能调用它

## 4. 在 AgentConfig 中增加开关

为了避免把 RAG 工具硬编码成默认行为，建议在 Agent 配置中增加显式开关。

需要修改：

- `openhands/core/config/agent_config.py`

建议增加：

- `enable_rag: bool = False`

如果你还需要可配参数，也可以增加：

- `rag_top_k_default: int = 5`
- `rag_backend: str = "bm25"` 或 `"faiss"` 或 `"hybrid"`
- `rag_index_path: str | None = None`

为什么要加配置：

- 方便按 agent 或场景启用/关闭
- 方便在不同实验中切换索引后端和默认检索策略
- 避免污染默认 agent 行为

## 5. 在 CodeActAgent 中注册新工具

修改：

- `openhands/agenthub/codeact_agent/codeact_agent.py`

主要有两处：

1. 导入新工具
2. 在 `_get_tools()` 中按配置追加 `create_rag_tool(...)`

例如逻辑上应当类似：

- 如果 `self.config.enable_rag` 为真，则将 RAG 工具加入 `tools`

为什么这一步重要：

- `CodeActAgent.step()` 发给 LLM 的 `tools` 就来自 `_get_tools()`
- 只有这里注册了，function calling 才会真正生效

## 6. 在 function_calling.py 中把 tool call 解析成 RAGAction

修改：

- `openhands/agenthub/codeact_agent/function_calling.py`

在 `response_to_actions()` 中增加一个新的分支，匹配工具名 `search_knowledge_base`。

这里需要完成：

- 解析 `query`
- 解析可选的 `top_k`
- 解析可选的 `source_filter`
- 构造 `RAGAction`
- 挂上 `ToolCallMetadata`

这一层的作用是：

- 把 LLM 的 JSON 工具调用，翻译成 OpenHands 的内部动作

如果不做这一步，LLM 即使发出了正确工具名，也会被框架当成未知工具而拒绝。

## 7. 在 Runtime 中实现 RAGAction 的执行

修改：

- `openhands/runtime/base.py`

你需要做三件事：

1. 导入 `RAGAction` 和 `RAGObservation`
2. 在 `run_action(...)` 的分派逻辑中加入 `ActionType.RAG`
3. 新增一个方法，例如：
   - `def rag(self, action: RAGAction) -> Observation`

然后由 `rag()` 方法去调用实际检索逻辑。

### 推荐做法：不要把检索实现直接写死在 Runtime 里

更合理的结构是新增一个独立模块，例如：

- `openhands/rag/retriever.py`
- `openhands/rag/index.py`
- `openhands/rag/types.py`

然后让 `Runtime.rag()` 只负责：

- 参数校验
- 调用 retriever
- 组装 `RAGObservation`

推荐这种拆法的原因：

- Runtime 负责“执行”
- Retriever 负责“检索”
- 两者职责更清晰，后续也更容易替换 BM25 / 向量检索 / 混合检索

## 8. 检索逻辑建议放在哪里

### 推荐：放到独立的 RAG 子模块

建议新增：

- `openhands/rag/`

例如：

- `openhands/rag/retriever.py`
- `openhands/rag/backends/bm25.py`
- `openhands/rag/backends/faiss.py`
- `openhands/rag/formatter.py`

如果只是做最小可行原型，也可以先只写：

- `openhands/rag/retriever.py`

接口建议保持简单，例如：

```python
class Retriever:
    def search(self, query: str, top_k: int = 5, source_filter: list[str] | None = None) -> list[dict]:
        ...
```

然后在 `Runtime.rag()` 中调用它。

## 9. 在 ConversationMemory 中回灌 RAG 结果

修改：

- `openhands/memory/conversation_memory.py`

这里至少要做两件事：

1. 导入 `RAGAction` 和 `RAGObservation`
2. 扩展：
   - `_process_action(...)`
   - `_process_observation(...)`

要求如下：

- `RAGAction` 要像其他工具调用动作一样，被编码成 assistant/tool-call message
- `RAGObservation` 要像工具结果一样，被编码成 tool response message

为什么这一步绝对不能漏：

- Runtime 检索成功并不等于 Agent 真正“知道”检索结果
- Agent 下一轮推理看到的不是 Python 对象，而是 `ConversationMemory` 重新组织后的消息历史

如果不在这里接入，RAG 结果就不会回到 LLM 上下文里，整个工具形同虚设。

## 10. 设计 RAGObservation 的内容格式

建议把 Observation 分成两层：

1. 给程序用的结构化字段：
   - `hits`
   - `query`
   - 分数、来源、片段等元数据

2. 给 LLM 用的压缩文本：
   - `content`

推荐 `content` 的形式如下：

```text
已检索到 3 条与查询 "scheduler panic in fork path" 相关的知识：

[1] source=kernel_docs/scheduler.md
score=0.91
snippet=...

[2] source=notes/process_model.md
score=0.88
snippet=...
```

注意事项：

- `content` 必须尽量紧凑，不能把整篇文档塞进去
- 只给关键片段，避免 prompt 爆炸
- 真正完整内容可以保存在 `hits` 里，但不建议全部无脑塞给模型

## 11. 推荐的实现顺序

建议严格按下面顺序实施，这样最容易调试：

1. 新增 `ActionType.RAG` / `ObservationType.RAG`
2. 新增 `RAGAction` / `RAGObservation`
3. 更新 `__init__.py` 导出
4. 新增 `tools/rag.py`
5. 在 `AgentConfig` 增加 `enable_rag`
6. 在 `CodeActAgent._get_tools()` 中注册该工具
7. 在 `function_calling.py` 中解析工具调用为 `RAGAction`
8. 在 `Runtime` 中加入 `RAGAction -> RAGObservation` 的最小 stub
9. 在 `ConversationMemory` 中接入 action/observation 的消息回灌
10. 最后再实现真实 retriever

这样做的好处是：

- 你可以先打通框架主链路
- 即使检索逻辑还没完成，也能先验证 action/observation/event stream 是否正常

## 12. 最小可行版本建议

如果你希望先尽快做出一个能运行的版本，建议第一阶段只做一个最小化 RAG：

1. 工具名：`search_knowledge_base`
2. 参数：`query`, `top_k`
3. Runtime 检索先用：
   - 本地文档目录上的 `rg`
   - 或一个简单 JSONL / SQLite FTS / BM25 检索器
4. 只返回简短片段，不做复杂 rerank

这个阶段的目标不是“检索效果最佳”，而是：

- 确认 OpenHands 主循环中可以自然插入一个 RAG 工具

## 13. 可选方案：用 MCP 承载 RAG

如果你已有一个成熟的 MCP Server，也可以不新增 `RAGAction`，而是把 RAG 能力作为 MCP 工具暴露。

这条路可以复用：

- `MCPAction`
- `MCPObservation`
- runtime 的 MCP 调用链

适用场景：

- 检索系统已经封装成 MCP
- 你希望更快接入，而不是改动 agent core

但缺点也明显：

- 事件流里看不到原生 RAG 语义
- 不方便为 RAG 单独定制格式
- 未来要把检索逻辑做深时，仍然容易回到原生实现

因此，如果你的目标是长期维护的 OpenHands 原生 RAG，仍然建议走原生 `RAGAction` 路径。

## 14. 测试建议

至少补以下几类测试：

### 1. Tool parsing 测试

验证：

- LLM 返回 `search_knowledge_base`
- `response_to_actions()` 能正确生成 `RAGAction`

### 2. Runtime 执行测试

验证：

- `RAGAction` 被 Runtime 正常执行
- 输出 `RAGObservation`

### 3. Memory 序列化测试

验证：

- `RAGAction` 和 `RAGObservation` 能被正确转成 LLM 可见消息

### 4. Agent loop 测试

验证：

- 用户提问
- 模型触发 `RAGAction`
- Runtime 返回 `RAGObservation`
- Agent 能继续下一轮推理

如果要做一个高价值集成测试，建议覆盖如下链路：

1. 用户发出需要知识检索的问题
2. 模型调用 `search_knowledge_base`
3. runtime 返回检索结果
4. 模型基于检索结果继续输出下一步动作，例如文件修改或最终回答

## 15. 代码评审时的检查清单

提交前建议逐项确认：

- 工具 schema 已被注册到 `CodeActAgent._get_tools()`
- `function_calling.py` 已能解析成 `RAGAction`
- `Runtime` 已能执行 `RAGAction`
- 能返回 `RAGObservation`
- `ConversationMemory` 已能把检索结果回灌进 prompt
- Agent 能在检索后继续下一步
- 检索结果文本足够短，不会严重挤占 prompt 空间
- 检索后端和索引路径是可配置的
- 单元测试覆盖 parser、runtime、memory 三层

## 16. 最容易出问题的地方

这类改造最常见的问题有三个：

### 问题 1：工具已经定义，但模型永远不会调用

原因通常是：

- 只写了 `tools/rag.py`
- 但没有把它加入 `CodeActAgent._get_tools()`

### 问题 2：Runtime 已返回结果，但模型下一轮完全没用上

原因通常是：

- 忘了修改 `ConversationMemory`
- 导致 `RAGObservation` 没有进入 LLM 消息历史

### 问题 3：工具能调用，但后续难以维护

原因通常是：

- 把检索逻辑直接硬塞进 Runtime
- 没有拆出独立 retriever 模块

因此建议一开始就把“框架接线”和“检索实现”分离。

## 17. 环境说明

当前本地环境中，仓库要求的前置命令：

- `make install-pre-commit-hooks`

执行失败，原因是本机缺少 `python3.12`。因此在真正落地 RAG 工具代码前，建议先补齐 Python 3.12 环境，否则标准的 lint / hook / 测试流程无法完整运行。

## 18. 推荐的下一步动作

如果你现在就要开始改代码，建议按下面顺序进入实施：

1. 先新增 `RAGAction` / `RAGObservation`
2. 再把 `search_knowledge_base` 注册进 `CodeActAgent`
3. 在 `function_calling.py` 里解析出 `RAGAction`
4. 在 `Runtime` 中先返回一个 stub 版 `RAGObservation`
5. 把 `ConversationMemory` 的接线补上
6. 先写一条最小集成测试
7. 最后再补真实检索后端

这一顺序最稳，也最容易快速定位问题。
