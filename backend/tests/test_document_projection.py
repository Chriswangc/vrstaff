"""
================================================================
测试: 文档行 → 可判定文档 的投影只有一个实现
================================================================
背景 (ADR-0003):

`doc_status → status` 的重命名曾是 5 个 API 调用点里逐字手写的字面量。
checker 读 `status`, SQLite 列名是 `doc_status` —— 漏改任一处的后果是
`status` 静默取默认 `"published"`, 即**草稿文档对所有人可见**。
复制粘贴时代价为零, 漏改时代价是越权, 所以真正需要守卫的是"别再写第五遍"。

本文件守三件事:
  1. 投影只有一个实现(API 层不再手写权限字面量)
  2. 接线正确(checker 的入参确实来自 adapter)
  3. 缺 `status` 键 = 无权(不是 published)
================================================================
"""

import ast
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

APP_DIR = Path(__file__).resolve().parent.parent / "app"


# ============================================================
# 1. 形状守卫: API 层不得再手写权限字面量
# ============================================================

class TestNoHandWrittenPermissionLiterals:
    """禁的是**形状**(同时含 status 与 security_level 的 dict), 不是标识符。

    为什么不能简单禁 `doc_status` 标识符: `documents.py` 的
    `PermissionsUpdate.doc_status` 是权限更新接口的**请求字段**, 合法存在。
    按标识符拦会直接打断权限更新功能。
    """

    def _offending_literals(self):
        offenders = []
        api_files = sorted([
            *(APP_DIR / "api").rglob("*.py"),
            *(APP_DIR / "modules").rglob("*.py"),
        ])
        for path in api_files:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Dict):
                    continue
                keys = {
                    k.value
                    for k in node.keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)
                }
                # 7 键权限投影的判定特征: status + security_level 同时出现,
                # 且还带 author_id / is_public 之一(排除无关的普通 dict)
                if "status" in keys and "security_level" in keys and (
                    keys & {"author_id", "is_public", "read_deny_user", "team_id"}
                ):
                    offenders.append(
                        f"{path.relative_to(APP_DIR).as_posix()}:{node.lineno} "
                        f"keys={sorted(keys)}"
                    )
        return offenders

    def test_api_layer_has_no_hand_written_permission_literal(self):
        offenders = self._offending_literals()
        assert not offenders, (
            "API 层又手写了权限字面量 —— 投影应统一走 "
            "permissions.row_adapter.to_checkable_doc(ADR-0003):\n  "
            + "\n  ".join(offenders)
        )

    def test_the_shape_guard_detects_a_real_projection(self):
        """守卫本身必须能红 —— **调用真实的判定函数**, 而不是重写一遍谓词。

        ⚠️ 上一版把谓词内联重写(且比真守卫弱: 少了第三个键的条件),
        真守卫坏掉时它照样绿。现在往真实 app/api 投一个"金丝雀"文件,
        让 _offending_literals 去扫它。
        """
        import app.api as _api_pkg

        pkg_dir = Path(_api_pkg.__file__).parent
        canary = pkg_dir / "_shape_canary_zz.py"
        canary.write_text(
            "def f(d):\n"
            "    return {\n"
            '        "id": d["id"],\n'
            '        "author_id": d.get("author_id"),\n'
            '        "is_public": bool(d.get("is_public", 1)),\n'
            '        "status": d.get("doc_status", "published"),\n'
            '        "security_level": d.get("security_level", "public"),\n'
            "    }\n",
            encoding="utf-8",
        )
        try:
            offenders = self._offending_literals()
            assert any("_shape_canary_zz" in o for o in offenders), (
                "守卫没认出改造前的投影形状 —— 它守不住任何东西"
            )
        finally:
            canary.unlink(missing_ok=True)

    def test_the_shape_guard_passes_on_the_real_api_layer(self):
        """反向: 真实 app/api 改造后必须干净"""
        assert self._offending_literals() == []

    def test_permissions_update_request_field_is_not_flagged(self):
        """`PermissionsUpdate.doc_status` 是合法请求字段, 不应被守卫误伤"""
        src = (APP_DIR / "modules" / "documents" / "router.py").read_text(encoding="utf-8")
        assert "doc_status: str | None = None" in src, (
            "权限更新接口的 doc_status 请求字段应保留 —— "
            "它与行→可判定文档的投影是不同概念"
        )
        # 且它确实不在被禁的形状里
        assert self._offending_literals() == []


# ============================================================
# 2. 接线守卫: checker 的入参必须来自 adapter
# ============================================================

class TestCheckerCallSitesUseAdapter:
    def test_all_five_projection_sites_call_the_adapter(self):
        """改造过的 5 处必须真的在调 adapter —— 防止"删了但忘了换"或反之"""
        expected = {
            "modules/chat/router.py": 1,
            "modules/graph/legacy_router.py": 1,
            "modules/documents/router.py": 3,
        }
        for rel, count in expected.items():
            src = (APP_DIR / rel).read_text(encoding="utf-8")
            assert src.count("to_checkable_doc(") == count, (
                f"{rel} 预期 {count} 处 to_checkable_doc 调用, "
                f"实际 {src.count('to_checkable_doc(')}"
            )

    def test_duplicate_parsers_are_gone(self):
        """5 份逐字重复的 JSON list 解析器应收成 1 份。

        用 AST 找函数定义而不是搜字符串 —— 否则"解释为什么删掉它"的注释
        自己会把守卫弄红(这次就发生了)。
        """
        for rel in ("modules/chat/router.py", "modules/graph/legacy_router.py", "modules/documents/router.py"):
            tree = ast.parse((APP_DIR / rel).read_text(encoding="utf-8"))
            defined = {
                n.name
                for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            assert "_safe_json_list" not in defined, f"{rel} 仍定义着重复解析器 _safe_json_list"
            assert "json_loads" not in defined, f"{rel} 仍定义着重复解析器 json_loads"

    def test_lenient_parser_stays_on_the_write_side_only(self):
        """写入侧(ingest)保留宽松解析, 读取侧(row_adapter)必须严格。

        读取侧若接受逗号分隔裸串, 就把写入的容错带进了权限判定;
        反过来若让读取侧严格而写入侧也严格, 人工填写的黑名单会静默丢失。
        """
        ingest = (APP_DIR / "knowledge" / "ingestion" / "ingest.py").read_text(encoding="utf-8")
        assert "def _parse_id_list" in ingest, "写入侧的宽松解析应留在 ingest.py"

        adapter = (APP_DIR / "permissions" / "row_adapter.py").read_text(encoding="utf-8")
        assert "def parse_id_list" in adapter
        # 读取侧不得出现逗号分隔的兜底分支
        parse_body = adapter.split("def parse_id_list", 1)[1].split("def to_checkable_doc", 1)[0]
        assert 'split(",")' not in parse_body, "读取侧解析器出现了逗号分隔兜底 = 写入语义泄漏进权限判定"


# ============================================================
# 3. 缺 status = 无权 (Q5 决定 b)
# ============================================================

class TestMissingStatusIsDenied:
    """状态**未知**即无权 —— 包括"键在但值不是合法状态"。

    ⚠️ 只判"键是否存在"是不够的: row_adapter 在 doc_status 缺失时写的是
    status=None, 键**在**。第一版实现就栽在这里 —— 键检查通过, 随后
    `if status == "draft"` / `elif status == "archived"` 都不匹配,
    直接落到可见性检查被当成 published 放行(管理员也一样)。
    探针脚本实测到该行为后才改成白名单。
    """

    def _user(self, roles=("admin",)):
        return {"id": "u1", "roles": list(roles), "team_id": "team_default"}

    def _doc(self, **over):
        doc = {
            "id": "d1",
            "author_id": "u1",
            "team_id": "team_default",
            "is_public": True,
            "read_deny_user": [],
            "security_level": "public",
        }
        doc.update(over)
        return doc

    def test_missing_status_key_is_denied(self):
        from app.permissions.checker import check_document_permission

        allowed, reason = check_document_permission(self._doc(), self._user())
        assert allowed is False, "缺 status 竟然放行了 —— 缺省值又站到了宽松那侧"
        assert reason == "status"

    def test_none_status_is_denied(self):
        """⭐ 键在、值为 None —— 第一版漏掉的就是这一种"""
        from app.permissions.checker import check_document_permission

        allowed, reason = check_document_permission(self._doc(status=None), self._user())
        assert allowed is False, "status=None 被当成 published 放行了"

    @pytest.mark.parametrize("bogus", ["", "PUBLISHED", "pending", "deleted", 0, [], "draft "])
    def test_unknown_status_values_are_denied(self, bogus):
        from app.permissions.checker import check_document_permission

        allowed, _ = check_document_permission(
            self._doc(status=bogus), self._user(roles=["viewer"])
        )
        assert allowed is False, f"未知状态 {bogus!r} 被放行了"

    def test_admin_also_denied_on_unknown_status(self):
        from app.permissions.checker import check_document_permission

        allowed, _ = check_document_permission(self._doc(), {"id": "root", "roles": ["admin"]})
        assert allowed is False

    def test_published_passes_the_status_gate(self):
        """published 必须真的过关卡, 否则白名单把正常文档也拦了"""
        from app.permissions.checker import check_document_permission

        allowed, reason = check_document_permission(
            self._doc(status="published"), {"id": "nobody", "roles": ["viewer"], "team_id": "t"}
        )
        assert reason != "status", "published 被状态关卡拦下了"

    @pytest.mark.parametrize("gate_status", ["draft", "archived"])
    def test_draft_and_archived_are_blocked_for_non_authors(self, gate_status):
        """这两个状态**应该**由状态关卡拒(非作者) —— 这是正确行为, 不是 bug"""
        from app.permissions.checker import check_document_permission

        allowed, reason = check_document_permission(
            self._doc(status=gate_status, author_id="someone_else"),
            {"id": "nobody", "roles": ["viewer"], "team_id": "t"},
        )
        assert allowed is False
        assert reason == "status"


# ============================================================
# 4. adapter 行为
# ============================================================

class TestToCheckableDoc:
    def test_status_comes_from_doc_status_column(self):
        """⭐ 承重的那条重命名。忘了它, 草稿会静默变成 published"""
        from app.permissions.row_adapter import to_checkable_doc

        doc = to_checkable_doc({"id": "d1", "doc_status": "draft"})
        assert doc["status"] == "draft"

        archived = to_checkable_doc({"id": "d1", "doc_status": "archived"})
        assert archived["status"] == "archived"

    def test_absent_doc_status_stays_absent(self):
        """不放宽: 缺列时 status 是 None, 由 checker 判为无权"""
        from app.permissions.row_adapter import to_checkable_doc

        doc = to_checkable_doc({"id": "d1"})
        assert doc["status"] is None
        assert "status" in doc, "键必须存在(否则 checker 会当成缺字段, 语义混淆)"

    def test_row_without_status_is_denied_end_to_end(self):
        from app.permissions.checker import check_document_permission
        from app.permissions.row_adapter import to_checkable_doc

        doc = to_checkable_doc({"id": "d1", "is_public": 1, "security_level": "public"})
        allowed, _ = check_document_permission(
            doc, {"id": "u1", "roles": [], "team_id": "team_default"}
        )
        assert allowed is False

    def test_is_public_is_coerced_to_bool(self):
        from app.permissions.row_adapter import to_checkable_doc

        assert to_checkable_doc({"id": "d", "is_public": 1})["is_public"] is True
        assert to_checkable_doc({"id": "d", "is_public": 0})["is_public"] is False
        # 缺省沿用历史行为: 未标 is_public 视为公开
        assert to_checkable_doc({"id": "d"})["is_public"] is True

    def test_team_id_defaults(self):
        from app.permissions.row_adapter import to_checkable_doc

        assert to_checkable_doc({"id": "d"})["team_id"] == "team_default"
        assert to_checkable_doc({"id": "d", "team_id": "t9"})["team_id"] == "t9"

    def test_output_has_exactly_the_declared_keys(self):
        from app.permissions.row_adapter import CHECKABLE_KEYS, to_checkable_doc

        doc = to_checkable_doc({"id": "d1"})
        assert set(doc) == set(CHECKABLE_KEYS)

    def test_row_id_or_doc_id_both_work(self):
        from app.permissions.row_adapter import to_checkable_doc

        assert to_checkable_doc({"id": "a"})["id"] == "a"
        assert to_checkable_doc({"doc_id": "b"})["id"] == "b"


class TestParseIdList:
    def test_valid_json_list(self):
        from app.permissions.row_adapter import parse_id_list

        assert parse_id_list('["u1", "u2"]') == ["u1", "u2"]

    def test_none_and_empty(self):
        from app.permissions.row_adapter import parse_id_list

        assert parse_id_list(None) == []
        assert parse_id_list("") == []

    def test_native_list_is_accepted(self):
        from app.permissions.row_adapter import parse_id_list

        assert parse_id_list(["u1"]) == ["u1"]

    def test_invalid_json_returns_empty_and_warns(self, caplog):
        """黑名单解析失败 = 不拦任何人, 所以必须吵"""
        import logging

        from app.permissions.row_adapter import parse_id_list

        with caplog.at_level(logging.WARNING, logger="app.permissions.row_adapter"):
            assert parse_id_list("not json", context="test:d1") == []
        assert any("row_adapter" in r.message for r in caplog.records), (
            "非法 read_deny_user 静默变空 = 权限失效看起来像权限放宽, 必须留下日志"
        )

    def test_non_list_json_warns(self, caplog):
        import logging

        from app.permissions.row_adapter import parse_id_list

        with caplog.at_level(logging.WARNING, logger="app.permissions.row_adapter"):
            assert parse_id_list('{"x": 1}') == []
        assert any("row_adapter" in r.message for r in caplog.records)

    def test_comma_separated_is_rejected_on_read_side(self):
        """读取侧不接受裸串 —— 那是写入侧的容错语义"""
        from app.permissions.row_adapter import parse_id_list

        assert parse_id_list("u1,u2") == [], "读取侧不应把裸串解释成黑名单"


# ============================================================
# 5. 前端契约不受影响
# ============================================================

class TestApiResponseContractUnchanged:
    def test_projection_does_not_feed_the_response_body(self):
        """投影只喂权限判定; 响应体从原始行构造, 所以前端仍读 doc_status"""
        src = (APP_DIR / "modules" / "documents" / "router.py").read_text(encoding="utf-8")
        # get_documents: 用原始行过滤, 而不是用投影结果
        assert 'return {"documents": [d for d in all_docs if d["id"] in permitted_ids]}' in src, (
            "响应体应从原始行构造 —— 若改成返回投影结果, 前端的 doc_status 会消失"
        )
