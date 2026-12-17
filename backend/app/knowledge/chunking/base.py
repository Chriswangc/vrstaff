"""
================================================================
模块名: app/knowledge/chunking/base.py
作用: 分块策略契约 — ChunkStrategy Protocol + Chunk 数据结构 + 分隔符/单位常量
级别: L0 工业基线（领域中立的基础设施层）
================================================================
设计思路:
  1. 为什么要抽契约?
     此前分块是「99 行单函数 + 零测试 + 零配置」: 参数写死在模块常量,
     换策略必须改函数体并重跑全量导入。契约化之后, 新策略 = 新增一个
     满足 Protocol 的类 + 注册, 导入链路一行不改。
  2. 契约只声明"怎么切", **不碰 id 与 metadata**
     原因见 §4.3 契约 1: 分块 id 格式 "{doc_id}_chunk_{i}" 被权限校验 /
     引用溯源 / delete_by_where 四处依赖, 策略一旦能改 id, 这些全链路会
     **静默失效**。所以 id 的所有权明确留在 ingest.py。
  3. ⭐ CHUNK_SIZE_UNIT 必须显式声明
     现状是字符级。若将来切 token 而单位未声明, 同一个数字 500 会
     静默产出大 ~1.5 倍的块(中文 500 字 ≈ 500-800 token), 表现为
     "换了模型以后召回质量下降", 没有任何报错。

LangChain/LangGraph 抽象映射:
  - ChunkStrategy ≈ DocumentTransformer 接口(只取"文本进/分块出"这一个职责)
  - Chunk ≈ LangChain Document 的**最小子集**: 本项目只需要 text + index,
    metadata 由 ingest 统一附加, 不让策略层分散地拼装权限标签
================================================================
"""

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

# ---- 分块单位 ----
# ⭐ 显式单位: 同一个数字在 char / token 两种单位下产出的块大小差 ~1.5 倍,
#   单位不声明 = 换单位时静默改变分块粒度。见 CHUNK_SIZE_UNIT 配置项。
UNIT_CHAR = "char"
UNIT_TOKEN = "token"
VALID_UNITS = (UNIT_CHAR, UNIT_TOKEN)

# ---- 边界分隔符（优先级从高到低）----
# 三层结构对应人的语义单元: 段 > 行 > 句。顺序不可调换 —— 调换会让
# 优先切在句中, 把一个完整论述切成两半。
PARAGRAPH_SEPARATORS: tuple[str, ...] = ("\n\n", "\n")
SENTENCE_SEPARATORS: str = "。；;.!？?"

# ---- 边界搜索下界 ----
# 边界只能在窗口末端的 (1 - ratio) 之后找。没有这个约束, 文档开头
# 一个 \n\n 就会让第一块只有几十个字 —— 块太碎, 向量语义被稀释。
DEFAULT_BOUNDARY_RATIO = 0.7


@dataclass(frozen=True)
class Chunk:
    """一个分块。

    ⚠️ 刻意**不含** id / metadata: 那属于 ingest 的职责（见模块 docstring 设计思路 2）。
    策略层多给一个字段, 就多一处能让下游静默拿到错误 id 的机会。
    """
    text: str
    index: int


@runtime_checkable
class ChunkStrategy(Protocol):
    """分块策略契约。

    实现方必须保证（违反即静默损坏，由 tests/test_chunk_contract.py 守住）:
      1. 返回 list[Chunk], 且 Chunk.text 是**纯文本** ——
         下游 extract_from_chunks 只吃字符串, 返回对象会在 f-string 抛
         TypeError 并被吞成「零实体但 status=ok」。
      2. **不得**给所有块加统一前缀 ——
         RRF 去重 key 是 content[:100], N 块会塌成 1 块, 检索多样性归零。
      3. 纯空白输入返回 []（不是 [""]）—— 空块会被 embedding 成无语义向量,
         召回时"命中了但什么都没说"。
      4. overlap >= size 必须抛 ValueError, 而不是静默产出重复块。
    """

    name: str

    def split(self, text: str) -> list[Chunk]:
        """把原文切成有序分块。index 从 0 连续递增。"""
        ...
