"""
================================================================
test_profile_endpoint.py — GET /api/profile（空态展示文案下发）
================================================================
锁定的契约:
  1. 必须认证 —— 与 api/weknora.py 的读端点一致, 不开"无认证读领域配置"的例外
  2. 返回形状固定: {welcome:{title,description}, suggestions:[{key,intent,label}]}
  3. ⭐ suggestions 的**长度**必须等于 profile 里"有 subagent 承接的意图数"
     （node 非空）。前端直接渲染这个数组、不维护自己的列表长度 ——
     所以一旦这里少给, 界面上就是"推荐少了一条"而没有任何报错。
  4. 派生关系, 不是声明关系: 前端拿不到 intent 之外的任何领域文案
"""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def auth_headers():
    """真实签发 admin token —— 走完整认证链, 不做依赖覆盖。

    ⚠️ 必须先建号: conftest 的 _isolate_sqlite 把库指向空的临时库,
       get_current_user 是"token 里的 username → 查库", 查不到就 401。
       （与 test_weknora_search_endpoint._auth_headers 同一个坑。）
    """
    from app.auth.password import hash_password
    from app.auth.user_repo import create_user, get_user_by_username

    if get_user_by_username("admin") is None:
        create_user(
            username="admin",
            password_hash=hash_password("test-admin-pw"),
            role_ids=["role_admin"],
            team_id="team_default",
        )

    from app.auth.jwt_handler import issue_access_token

    return {"Authorization": f"Bearer {issue_access_token('admin', 'admin', ['admin'])}"}


@pytest.fixture
def client():
    from app.main import app

    return TestClient(app)


# ============================================================
# 1. 认证
# ============================================================

def test_requires_authentication(client):
    """无 token → 401（领域配置不是匿名可读的）"""
    assert client.get("/api/profile").status_code == 401


# ============================================================
# 2. 形状与内容
# ============================================================

def test_returns_welcome_and_suggestions(client, auth_headers):
    resp = client.get("/api/profile", headers=auth_headers)
    assert resp.status_code == 200, resp.text

    data = resp.json()
    assert set(data.keys()) == {"welcome", "suggestions"}
    assert set(data["welcome"].keys()) == {"title", "description"}
    assert data["welcome"]["title"].strip()
    assert data["welcome"]["description"].strip()

    for item in data["suggestions"]:
        assert set(item.keys()) == {"key", "intent", "label"}
        assert item["key"] and item["intent"] and item["label"].strip()


def test_suggestion_count_equals_subagent_backed_intents(client, auth_headers):
    """⭐ 契约 3: 建议词条数 == 有 node 的意图数

    这条是本端点最重要的不变式。前端**不维护**列表长度, 完全相信后端给的
    数组 —— 所以"少给一条"在界面上只表现为推荐少了一个, 不会报错。
    """
    from app.domain import get_profile

    p = get_profile()
    expected = [s.id for s in p.intents if s.node and s.sample_question]

    data = client.get("/api/profile", headers=auth_headers).json()
    assert [i["intent"] for i in data["suggestions"]] == expected
    assert len(data["suggestions"]) == 4, "IT 域应有 4 个 subagent 意图"


def test_suggestions_cover_distinct_intents(client, auth_headers):
    """4 条建议必须分属 4 个不同意图 —— 否则空态又变成"全在问同一件事"

    这是本次改造的起因: 旧文案 4 条里 3 条是故障排查。
    """
    data = client.get("/api/profile", headers=auth_headers).json()
    intents = [i["intent"] for i in data["suggestions"]]
    assert len(set(intents)) == len(intents), f"建议词意图重复: {intents}"
    assert set(intents) == {"knowledge", "business", "troubleshoot", "claim"}


def test_short_circuit_intents_are_not_suggested(client, auth_headers):
    """transfer / general 没有 subagent 承接, 不应出现在推荐里

    它们是短路节点（answer_fusion / general_conversation）, 推荐它们等于
    鼓励用户一上来就转人工或闲聊。
    """
    data = client.get("/api/profile", headers=auth_headers).json()
    intents = {i["intent"] for i in data["suggestions"]}
    assert "transfer" not in intents
    assert "general" not in intents


def test_welcome_description_lists_the_real_intents(client, auth_headers):
    """欢迎语里的能力清单必须与实际意图集合一致

    少列一个 → 用户在空态看不到那个能力; 多列一个 → 界面上出现一个根本
    路由不到的能力, 白白浪费一次会话。
    """
    data = client.get("/api/profile", headers=auth_headers).json()
    desc = data["welcome"]["description"]
    for label in ("知识", "业务", "故障", "工单"):
        assert label in desc, f"欢迎语缺少能力项: {label}"


def test_response_contains_no_untranslated_placeholders(client, auth_headers):
    """返回内容不得是占位/空串 —— 空串会让前端渲染出一个空白方块"""
    data = client.get("/api/profile", headers=auth_headers).json()
    assert data["welcome"]["title"] != ""
    assert data["welcome"]["description"] != ""
    assert all(i["label"] != "" for i in data["suggestions"])
