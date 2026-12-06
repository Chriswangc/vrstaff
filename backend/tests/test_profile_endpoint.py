"""
================================================================
test_profile_endpoint.py — GET /api/profile（空态展示文案下发）
================================================================
锁定的契约:
  1. 必须认证 —— 不开"无认证读领域配置"的例外
  2. 返回形状固定:
     {welcome:{title,description},
      suggestions:[{key,intent,label}],
      pack:{id,name,description,graph_enabled},
      transfer:{hotline,hours,groups:[{id,name,when}]}}
  3. ⭐ suggestions 的**长度**必须等于**当前领域包**声明的推荐问题数 ——
     前端直接渲染这个数组、不维护自己的列表长度 ——
     所以一旦这里少给, 界面上就是"推荐少了一条"而没有任何报错。
  4. 派生关系, 不是声明关系: 前端拿不到包之外的任何领域文案

切片 1 迁移说明 (2026-12-06):
  真相源从 DomainProfile（Python 画像）换成**领域包**（`app/packs/`）。
  · 旧契约 3「建议词条数 == 有 subagent 承接的意图数」随**意图分类**一起退役
    （内核没有意图节点）⇒ 新契约 3 = 建议词条数 == 包声明的
    `welcome.suggested_questions` 条数。
  · 旧契约「4 个意图互不相同」「短路意图不进推荐」随意图闭集退役
    （包不再声明意图，只声明推荐问题）。
  · 新增决策 79 的字段：包标识 / 名称 / 简介 / 是否启用图谱 /
    转人工受理组与热线工时 —— 这些是"这个包长什么样"的事实，
    不该由前端猜。
================================================================
"""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def auth_headers():
    """真实签发 admin token —— 走完整认证链, 不做依赖覆盖。

    ⚠️ 必须先建号: conftest 的 _isolate_sqlite 把库指向空的临时库,
       get_current_user 是"token 里的 username → 查库", 查不到就 401。
       （与 test_extensions_api 的 auth_client 夹具同一个坑。）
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


@pytest.fixture
def pack():
    from app.packs.runtime import get_active_pack

    return get_active_pack()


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
    assert set(data.keys()) == {"welcome", "suggestions", "pack", "transfer"}
    assert set(data["welcome"].keys()) == {"title", "description"}
    assert data["welcome"]["title"].strip()
    assert data["welcome"]["description"].strip()

    for item in data["suggestions"]:
        assert set(item.keys()) == {"key", "intent", "label"}
        assert item["key"].strip()
        assert item["label"].strip()


def test_pack_block_matches_the_active_pack(client, auth_headers, pack):
    """⭐ 决策 79：包的身份事实必须由后端下发，前端不许猜。"""
    data = client.get("/api/profile", headers=auth_headers).json()

    assert data["pack"] == {
        "id": pack.id,
        "name": pack.name,
        "description": pack.description,
        "graph_enabled": pack.graph_enabled,
    }
    assert data["pack"]["id"].strip()
    assert data["pack"]["name"].strip()


def test_transfer_block_matches_the_pack(client, auth_headers, pack):
    """⭐ 转人工的受理组与热线必须来自包 —— 前端写死就会与包漂移。"""
    data = client.get("/api/profile", headers=auth_headers).json()
    transfer = pack.safety.transfer

    assert data["transfer"]["hotline"] == transfer.hotline
    assert data["transfer"]["hours"] == transfer.hours
    assert [g["id"] for g in data["transfer"]["groups"]] == [
        g.id for g in transfer.groups
    ]
    for group, declared in zip(data["transfer"]["groups"], transfer.groups, strict=True):
        assert set(group.keys()) == {"id", "name", "when"}
        assert group["name"] == declared.name
        assert group["when"] == declared.when
    assert data["transfer"]["groups"], "包声明了受理组, 但端点没下发"


# ============================================================
# 3. suggestions 与包声明一致（前端不维护自己的列表长度）
# ============================================================


def test_suggestion_count_equals_pack_declared_questions(client, auth_headers, pack):
    """⭐ 契约 3: 建议词条数 == 包声明的推荐问题数。

    这条是本端点最重要的不变式。前端**不维护**列表长度, 完全相信后端给的
    数组 —— 所以"少给一条"在界面上只表现为推荐少了一个, 不会报错。
    """
    expected = list(pack.suggested_questions)

    data = client.get("/api/profile", headers=auth_headers).json()
    assert [i["label"] for i in data["suggestions"]] == expected
    assert len(data["suggestions"]) == len(expected)
    assert expected, "包没有声明任何推荐问题 —— 空态会是一片空白"


def test_suggestions_are_distinct(client, auth_headers):
    """⭐ 推荐问题必须互不相同 —— 重复的推荐等于只给了一条。"""
    data = client.get("/api/profile", headers=auth_headers).json()
    labels = [i["label"] for i in data["suggestions"]]
    assert len(set(labels)) == len(labels), f"推荐问题重复: {labels}"


def test_suggestion_key_matches_label(client, auth_headers):
    """key 是前端用来去重/定位的稳定标识 ⇒ 必须与展示文案一致。"""
    data = client.get("/api/profile", headers=auth_headers).json()
    for item in data["suggestions"]:
        assert item["key"] == item["label"]


# ============================================================
# 4. 派生关系, 不是声明关系
# ============================================================


def test_welcome_text_comes_from_the_pack(client, auth_headers, pack):
    """欢迎语必须**逐字**来自包 —— 前端不许自己拼。"""
    data = client.get("/api/profile", headers=auth_headers).json()
    assert data["welcome"]["title"] == pack.welcome_title
    assert data["welcome"]["description"] == pack.welcome_description


def test_response_contains_no_untranslated_placeholders(client, auth_headers):
    """返回内容不得是占位/空串 —— 空串会让前端渲染出一个空白方块"""
    data = client.get("/api/profile", headers=auth_headers).json()
    assert data["welcome"]["title"] != ""
    assert data["welcome"]["description"] != ""
    assert all(i["label"] != "" for i in data["suggestions"])
    assert data["pack"]["description"] != ""
