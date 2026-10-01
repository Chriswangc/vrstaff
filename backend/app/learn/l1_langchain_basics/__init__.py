"""
================================================================
模块名: l1_langchain_basics/__init__.py
作用: L1 LangChain 核心筑基 — Seams 索引(用户签字后开始 TDD 循环)
级别: L1 LangChain 核心筑基
对应 SPEC: 1.1 基础筑基 → LangChain 核心基础(RAG 工程底座)
对应面试题: Q2.1-Q2.4 LangChain 核心原理

================================================================
⭐ Seams 定义(TDD 测试目标 + 用户签字 gate)
================================================================

【Seam 1】 l1_01_chatmodel_and_prompt.py — ChatModel + ChatPromptTemplate
  Public API:
    def build_chat_prompt() -> ChatPromptTemplate:
        构造 ChatPromptTemplate.from_messages(["system", ..., "human"])
    def invoke_simple_chain(messages: list[str]) -> str:
        用 ChatModel 直接调用,返回字符串回答
  核心抽象: ChatOpenAI、ChatPromptTemplate.from_messages
  面试采分点: invoke/stream/batch 三种调用方式;模板变量 + partial 预填

【Seam 2】 l1_02_lcel_basics.py — LCEL 链式(prompt | model | parser)
  Public API:
    def build_lcel_chain() -> Runnable[dict, str]:
        构造 prompt | model | parser 链
    def run_chain(input_dict: dict, *, mode: Literal["sync","async","stream"]) -> str | AsyncIterator[str]:
        支持同步/异步/流式三种调用
  核心抽象: Runnable 通用接口、StrOutputParser
  面试采分点: 为何用 | 而不是 SequentialChain;异步/流式统一接口

【Seam 3】 l1_03_pydantic_parser.py — PydanticOutputParser 结构化输出
  Public API:
    class IntentResult(BaseModel):
        intent: str
        confidence: float
        reason: str
    def parse_intent(text: str) -> IntentResult:
        调用 LLM 输出 JSON → 解析为 Pydantic 模型
  核心抽象: PydanticOutputParser、with_retry
  面试采分点: pydantic v2 兼容;解析失败兜底;Partial 模型

【Seam 4】 l1_04_runnable_passthrough.py — 数据注入 RunnablePassthrough.assign
  Public API:
    def build_passthrough_chain() -> Runnable[dict, dict]:
        构造 chain = RunnablePassthrough.assign(context=...) | prompt | model | parser
    def run_with_injected_context(query: str, context: str) -> dict:
        注入 context 后调用链
  核心抽象: RunnablePassthrough.assign、RunnableParallel
  面试采分点: 与 RunnableParallel 区别;LCEL 表达式中"插入数据"模式

【Seam 5】 l1_05_runnable_branch.py — 条件分支 RunnableBranch
  Public API:
    def build_branch_chain() -> Runnable[dict, str]:
        根据 query 长度/关键词路由到不同 prompt
    def classify_and_route(query: str) -> str:
        返回路由结果: 'simple' | 'complex' | 'unknown'
  核心抽象: RunnableBranch
  面试采分点: 对应 LangGraph 条件边的"链内"版本;何时用 RunnableBranch vs LangGraph

【Seam 6】 l1_06_custom_document_loader.py — 自定义 BaseLoader + lazy_load
  Public API:
    class VRCompanyDocLoader(BaseLoader):
        def lazy_load(self) -> Iterator[Document]:
            逐文档 yield Document(page_content, metadata)
    def load_documents(file_path: str) -> list[Document]:
        一次性加载所有文档
  核心抽象: BaseLoader、Document schema
  面试采分点: Document schema 设计;metadata 元数据标准化(作者/时间/标签)

================================================================
TDD 工作流(每个 seam 一个 vertical slice)
================================================================

每个 demo 严格遵循:
  RED:   tests/learn_l1/test_<demo>.py 写一个失败测试 → 断言 public seam 行为
  GREEN: app/learn/l1_langchain_basics/<demo>.py 写最少实现 → 测试通过
  REFACTOR: 加中文 docstring(级别/SPEC/设计思路/抽象映射/运行方式)

测试 mock 准则:
  - mock_llm (conftest.py 共享) — MagicMock 返回固定 AIMessage
  - mock_embedder — MagicMock 返回固定向量
  - 不 mock LangChain 内部(信任框架,只测自己的代码)
  - 每个 demo 1-3 个测试,断言 public API 行为,不测私有方法

================================================================
"""
