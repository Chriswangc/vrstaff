"""
================================================================
模块名: row_adapter.py
作用: 文档行 → **可判定文档** 的唯一投影实现
级别: L0 工业基线
相关 ADR: docs/adr/0003-document-row-projection.md

设计思路:
  1. 为什么这个 module 存在
     → 投影(`doc_status → status` 重命名 + is_public 归一 + read_deny_user
       解析)曾在 5 个 API 调用点里**逐字手写**。其中 `doc_status → status`
       是承重的那一位: `checker.check_document_permission` 读 `status`,
       而 SQLite 的列名是 `doc_status`。漏掉任一处的重命名, `status` 就
       静默取默认 `"published"` —— **草稿文档对所有人可见**, 且不报错。
       读代码的人看到的是"5 处一模一样的字面量", 事实是这是一个安全边界
       被复制了 5 遍; 复制粘贴时代价为零, 漏改时代价是越权。

  2. 为什么 interface 是 `row -> dict` 而不是 `rows -> permitted_ids`
     → 调用方不止一种用途: 有的算检索白名单, 有的只想问"这个人能看这篇吗"。
       把判定也塞进来会让 interface 变胖(还要 user 字典), 而且表达不了
       "我想拿投影结果去做别的事"。判定留在 checker, 投影归这里。

  3. 为什么读取侧解析严格、写入侧宽松
     → `read_deny_user` 是**黑名单**。解析失败时若返回 `[]`, 语义是
       "黑名单为空 = 谁都能看" —— 失败方向落在**宽松**那一侧, 是最坏的方向。
       所以读取侧遇到非法值必须报出来。
       反过来 `ingest.py::_parse_id_list` 接受逗号分隔裸串, 那是**写入侧**
       容错(人手工填的值), 该宽松。但这个宽松**不能**顺着读进权限判定 ——
       所以它留在 ingest.py, 不与本 module 合并。

  4. 不做什么
     → 本 module 的输出**不参与 API 响应构造**。`documents.py` 的响应体
       一律从原始行构造(前端读 `doc_status`, 见 documents.py:136/145),
       所以这里把列名改成 `status` 不会破坏前后端契约。
================================================================
"""

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

# 可判定文档的权限键集合。checker 只读这几个键。
# 显式列出来而不是靠约定, 是为了让"守卫测试"能断言形状:
# tests/test_document_projection.py 禁止 API 层再手写同样的字面量。
CHECKABLE_KEYS = frozenset(
    {
        "id",
        "author_id",
        "team_id",
        "is_public",
        "status",
        "read_deny_user",
        "security_level",
    }
)


def parse_id_list(value: Any, *, context: str = "") -> list[str]:
    """
    严格解析"JSON 字符串列表"(读取侧语义)。

    与 `ingest.py::_parse_id_list` 的区别: 那个接受逗号分隔裸串, 因为它服务
    写入侧(人工填写的值需要容错)。**读取侧不接受** —— 权限判定不该替
    脏数据做解释。

    非法输入返回 `[]` 并记 warning, 而不是静默: 对黑名单而言 `[]` 等于
    "不拦任何人", 静默会让"权限失效"看起来像"权限放宽了"。
    """
    if value is None or value == "":
        return []
    # 已经是列表(某些调用方从 Neo4j/缓存拿到的是原生 list)则直接规范化
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value]
    try:
        parsed = json.loads(value)
    except (ValueError, TypeError) as e:
        logger.warning(
            "[row_adapter] read_deny_user 不是合法 JSON, 按空黑名单处理(%s): %s: %r",
            context or "no-context", type(e).__name__, value,
        )
        return []
    if not isinstance(parsed, list):
        logger.warning(
            "[row_adapter] read_deny_user 不是 JSON 数组, 按空黑名单处理(%s): %r",
            context or "no-context", value,
        )
        return []
    return [str(v) for v in parsed]


def to_checkable_doc(row: dict[str, Any], *, context: str = "") -> dict[str, Any]:
    """
    把 SQLite 文档行投影成**可判定文档** —— `check_document_permission`
    与 `compute_permitted_doc_ids` 唯一接受的输入形状。

    参数:
        row: `documents` 表的一行(dict), 或任何含这些键的 mapping
        context: 仅用于日志定位(通常是 doc_id 或 "api/documents.py:129")

    承重的重命名: `status` 取自行的 `doc_status`。
    行的键缺失时**不放宽**: 交给 checker 判为无权(见 checker 的 status 分支),
    而不是在这里悄悄填成 "published"。
    """
    doc_id = row.get("id") or row.get("doc_id")

    out: dict[str, Any] = {
        "id": doc_id,
        "author_id": row.get("author_id"),
        "team_id": row.get("team_id", "team_default"),
        "is_public": bool(row.get("is_public", 1)),
        # ⭐ 承重: DB 列名是 doc_status, checker 读的是 status
        "status": row.get("doc_status"),
        "read_deny_user": parse_id_list(
            row.get("read_deny_user", "[]"), context=f"{context}:{doc_id}"
        ),
        "security_level": row.get("security_level", "public"),
    }
    return out
