"""
================================================================
脚本名: scripts/dev/probe_permission_leak.py — 定位 viewer 为何能看到 internal 文档
================================================================

E2E 实测: 把文档密级升到 internal 后, **viewer(只有 doc:read:public)
在对话 sources 里仍然看到了它**。

可能的病因有三个方向, 必须**分开验证**, 不能猜:
  A. 权限判定本身漏了 security_level → check_document_permission 的锅
  B. 判定对, 但 **BM25 路**不走 permitted_doc_ids → 融合阶段混进来的
  C. 判定对, Milvus 下推对, 但**业务层二次校验**没兜住

排查顺序按"越靠前越可能":
  1. 直接调 check_document_permission(viewer, internal_doc) → 验 A
  2. 看 hybrid_retrieve 的三路策略(RECALL_SCOPE_POLICY) → 验 B
  3. 看 graph_rag 里的二次校验覆盖了哪些路 → 验 C

⚠️ 关键: 三路里 **BM25 是从 SQLite 的 documents 表重建的**, 而它带不走
   Milvus 的过滤 —— 如果 BM25 路不按 permitted_doc_ids 过滤, 那么向量路
   过滤得再严也没用, 因为融合阶段会把 BM25 的命中又混回来。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_permission_leak.py
================================================================
"""

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1] if False else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    from app.permissions.checker import check_document_permission
    from app.rbac import get_user_permissions

    # ── A. 纯函数层: viewer 对 internal 文档的判定 ──────────────────
    # ⚠️ 角色键是 "viewer"/"editor"/"admin" —— **不带 role_ 前缀**
    #   (rbac.py::_SYSTEM_ROLE_PERMS 的键)。写成 "role_viewer" 会拿到空
    #   权限集, 于是连 public 文档都判无权 —— 探针自己错了, 看起来像
    #   "全员泄漏"。这类假象会把排查带偏整整一格。
    viewer_roles = ["viewer"]
    internal_doc = {
        "id": "doc_leak_probe",
        "doc_name": "secret.md",
        "status": "published",          # row_adapter 投影后的字段名
        "security_level": "internal",
        "is_public": True,
        "team_id": "team_default",
        "author_id": "user_admin",
        "read_deny_user": [],
    }
    allowed, reason = check_document_permission(internal_doc, {
        "id": "viewer_1", "roles": viewer_roles, "team_id": "team_default",
    })
    print(f"[probe] A1 viewer 权限集 = {sorted(get_user_permissions(viewer_roles))}")
    print(f"[probe] A2 viewer vs internal 文档 -> allowed={allowed}, reason={reason!r}")

    public_doc = dict(internal_doc, security_level="public")
    allowed_pub, reason_pub = check_document_permission(public_doc, {
        "id": "viewer_1", "roles": viewer_roles, "team_id": "team_default",
    })
    print(f"[probe] A3 viewer vs public  文档 -> allowed={allowed_pub}, reason={reason_pub!r}")

    # ── B. 三路权限策略 ───────────────────────────────────────────
    print("\n[probe] B) 各召回路的权限范围策略 (RECALL_SCOPE_POLICY):")
    try:
        from app.knowledge.retrieval.graph_rag import RECALL_SCOPE_POLICY

        for path, (mode, _desc) in RECALL_SCOPE_POLICY.items():
            print(f"[probe]    {path:10s} = {mode}")
    except Exception as e:  # noqa: BLE001
        print(f"[probe]    读取失败: {type(e).__name__}: {e}")

    print("\n[probe] ==== 结论 ====")
    if not allowed:
        print("[probe] 纯函数层判定**正确**(viewer 无权读 internal)")
        print("[probe] → 泄漏发生在下游: 优先查 BM25 路是否按 permitted_doc_ids 过滤,")
        print("[probe]    以及融合阶段有没有把未过滤路的命中混回来。")
        print("[probe]    这是本探针要回答的核心问题 —— 纯函数对了但结果泄漏,")
        print("[probe]    就说明**下推或二次校验**缺了一路。")
    else:
        print(f"[probe] ❌ 纯函数层就判错了: allowed={allowed}, reason={reason!r}")
        print("[probe]    → check_document_permission 有 bug, 上层怎么过滤都没用")

    # 附赠: 把 admin 对照跑一遍, 确认不是"全员都看不到"的另一种坏情况
    admin_allowed, admin_reason = check_document_permission(internal_doc, {
        "id": "admin_1", "roles": ["admin"], "team_id": "team_default",
    })
    print(f"\n[probe] C) admin vs internal -> allowed={admin_allowed}, reason={admin_reason!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
