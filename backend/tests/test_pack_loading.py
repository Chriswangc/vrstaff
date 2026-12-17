"""
================================================================
守卫: 领域包加载与脱敏自检（切片 1 的第一个接缝）
================================================================
目标（规约决策 45 / ADR-0006 决定 2、4）：

  ① **包校验**：清单不合法 ⇒ 拒绝启动，并给出**字段级**原因
     （"哪个字段、期望什么、实际是什么"）。领域画像类配置**不参与静默降级**。
  ② **脱敏自检**：包声明的每条 `must_mask` 测试向量都必须真的被脱敏；
     有一条没被脱敏 ⇒ 拒绝启动。

⭐ 这条守卫把「声明会脱敏」与「实际脱敏了」在**启动期**绑定在一起 ——
  否则"隐私承诺"只是一句写在 YAML 里的话。

⚠️ 接缝纪律（规约「测试接缝」第 2 条）：
   包加载器是**纯函数**（输入目录 → 输出只读包或错误清单），
   所以这里用**临时目录里的夹具包**测它 ——
   不改任何产品文件，也不依赖 Milvus / Neo4j / LLM。

⚠️⚠️ **不在模块顶层 import app.packs.*** ——
   `tests/conftest.py` 的 `_reset_app_modules` fixture 在**每个测试前后**
   清掉 `sys.modules` 里的 `app.*` 并重新导入（为了让 SQLite 隔离生效）。
   ⇒ 顶层 import 拿到的是**旧类对象**；而产品代码在运行时 import 拿到的是
     **新类对象** ⇒ `isinstance(x, Pack)` 恒为 False、
     `pytest.raises(PackLoadError)` 抓不住 ——
     症状是"守卫整片红，单独看每条都像对的"。
   ⇒ 全部通过 `_api()` 在**函数内**取符号。
================================================================
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent


def _api() -> tuple[Any, Any, Any]:
    """取**当前**的 app.packs 符号（loader / models / redaction）。

    ⚠️ 必须在测试函数里调用 —— 见模块 docstring 的模块重载说明。
    """
    from app.packs import loader, models, redaction

    return loader, models, redaction


# ============================================================
# 夹具工具
# ============================================================


def _write_pack(tmp_path: Path, manifest: dict, dirname: str = "it_support") -> Path:
    """在临时目录里造一个包（**不改任何产品文件**）。"""
    root = tmp_path / dirname
    root.mkdir(parents=True, exist_ok=True)
    (root / "pack.yaml").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    return root


def _minimal_manifest(**overrides: Any) -> dict:
    """一个**最小合法**包清单（用于测"只有某处坏了"）。

    ⭐ 纪律：夹具默认合法，测试只改**一处** ——
    这样失败信息直接指向那处，不会出现"三个错误里哪个是我要的"。
    """
    manifest = {
        "id": "it_support",
        "name": "IT 运维助手",
        "welcome": {"title": "有 IT 问题，问我", "description": "系统知识 · 故障排查"},
        "safety": {
            "notices": [
                {"id": "disclaimer", "always": True, "text": "以上信息仅供参考。"},
            ],
            "transfer": {"handoff_text": "正在为您转接 IT 服务台。"},
        },
    }
    manifest.update(overrides)
    return manifest


# ============================================================
# ① 包校验：字段级错误
# ============================================================


def test_valid_pack_loads_without_errors(tmp_path: Path) -> None:
    """合法包必须加载成功（否则后面所有"坏包"测试都在测一个空壳）。"""
    loader, models, _ = _api()
    result = loader.load_pack(_write_pack(tmp_path, _minimal_manifest()))
    assert isinstance(result, models.Pack), f"合法包不该有错: {result}"
    assert result.id == "it_support"
    assert result.name == "IT 运维助手"


@pytest.mark.parametrize(
    ("mutation", "expect_field"),
    [
        # (改哪一处, 期望报出的字段路径)
        ({"name": ""}, "name"),
        ({"id": "Bad-ID"}, "id"),
        ({"welcome": {"title": "x"}}, "welcome.description"),
        ({"safety": {"notices": [{"id": "n", "text": "x", "always": False}]}},
         "safety.notices[0].keywords"),
        ({"safety": {"notices": [
            {"id": "dup", "text": "x"}, {"id": "dup", "text": "y"}]}},
         "safety.notices[1].id"),
        ({"agents": [{"id": "a", "name": "A", "role": "supervisor",
                      "can_dispatch": ["ghost"]}]},
         "agents[0].can_dispatch[0]"),
        ({"agents": [{"id": "a", "name": "A", "role": "supervisor",
                      "can_dispatch": ["a"]}]},
         "agents[0].can_dispatch[0]"),
        ({"agents": [{"id": "a", "name": "A", "role": "supervisor",
                      "tools": ["ghost"]}]},
         "agents[0].tools[0]"),
        ({"agents": [{"id": "a", "name": "A", "role": "supervisor"},
                     {"id": "b", "name": "B", "role": "supervisor"}]},
         "agents"),
    ],
)
def test_invalid_pack_is_rejected_with_field_level_reason(
    tmp_path: Path, mutation: dict, expect_field: str
) -> None:
    """不合法的包必须被拒绝，且错误落到**具体字段**。

    ⭐ 断言字段路径（不是"报错了"）—— 因为"报错了但不知道错在哪一行"
    与"没报错"对实施人员的价值是一样的：都得自己回去找。
    """
    loader, models, _ = _api()
    manifest = _minimal_manifest(**mutation)
    result = loader.load_pack(_write_pack(tmp_path, manifest))

    assert isinstance(result, models.PackErrors), f"不合法包竟然加载成功了: {result}"
    fields = {e.field for e in result.field_errors}
    assert expect_field in fields, (
        f"期望报出字段 {expect_field!r}，实际报了: {sorted(fields)}"
    )


def test_pack_errors_carry_no_empty_field(tmp_path: Path) -> None:
    """每条错误都必须有非空字段路径。

    ⚠️ 空字段 = "包有问题" —— 实施人员还得自己再找一层。
    """
    loader, models, _ = _api()
    result = loader.load_pack(_write_pack(tmp_path, _minimal_manifest(name="")))
    assert isinstance(result, models.PackErrors)
    for err in result.field_errors:
        assert err.field, f"错误没指出字段: {err}"
        assert err.message, f"错误没有说明: {err}"


def test_agents_specialist_cannot_dispatch_and_no_supervisor_is_rejected(
    tmp_path: Path,
) -> None:
    """S4 多智能体名册：只有 supervisor 能分派；有 agents 时必须恰好一个主管。"""
    loader, models, _ = _api()
    bad_dispatch = loader.load_pack(
        _write_pack(
            tmp_path,
            _minimal_manifest(
                agents=[
                    {"id": "a", "name": "A", "role": "specialist", "can_dispatch": ["b"]},
                    {"id": "b", "name": "B", "role": "specialist"},
                ]
            ),
        )
    )
    assert isinstance(bad_dispatch, models.PackErrors)
    assert any(
        e.field == "agents[0].can_dispatch" and "supervisor" in e.message
        for e in bad_dispatch.field_errors
    ), bad_dispatch

    no_supervisor = loader.load_pack(
        _write_pack(
            tmp_path,
            _minimal_manifest(
                agents=[{"id": "a", "name": "A", "role": "specialist"}]
            ),
            dirname="it_support",
        )
    )
    assert isinstance(no_supervisor, models.PackErrors)
    assert any(e.field == "agents" for e in no_supervisor.field_errors), no_supervisor


def test_pack_id_must_match_directory_name(tmp_path: Path) -> None:
    """包 id 必须与目录名一致。

    ⭐ 因为存储命名空间由 id 决定（向量集合名 / BM25 路径 / 库文件名）——
    两处不一致会让人以为切了包其实没切。
    """
    loader, models, _ = _api()
    result = loader.load_pack(
        _write_pack(tmp_path, _minimal_manifest(id="other_id"), dirname="it_support")
    )
    assert isinstance(result, models.PackErrors)
    assert any(e.field == "id" for e in result.field_errors)


# ============================================================
# ② 脱敏自检
# ============================================================


def test_redaction_must_mask_vectors_are_enforced() -> None:
    """包声明的每条 `must_mask` 测试向量都必须真的被脱敏。

    ⭐ 判定口径：命中段原文不得残留在输出里，**且**向量里的长数字串
    （≥4 位）不得原样残留 —— 后者才抓得住"掩码只盖住一部分"的泄露。
    """
    loader, models, redaction = _api()
    pack = loader.load_pack(REPO_ROOT / "packs" / "equipment_ops")
    assert isinstance(pack, models.Pack), f"设备运维包加载失败: {pack}"

    rules = redaction.compile_rules(pack.safety.redaction.rules)
    failed = redaction.verify_must_mask(rules, pack.safety.redaction.must_mask)
    assert not failed, (
        f"这些测试向量没有被脱敏: {failed} —— "
        "「声明会脱敏」与「实际脱敏了」必须在启动期绑定"
    )


def test_redaction_catches_partial_mask_leak() -> None:
    """⭐ 掩码只盖住一部分时，自检**必须**报出来。

    背景（实测踩出来的）：手机号模式 `1[3-9]\\d{9}` 不加边界时，
    会在身份证号 `11010119900307331X` 里匹配到 "19900307331" 这一段 ——
    命中段确实被替换掉了，但身份证号**照样泄露**。
    ⇒ 只判"命中段不见了"会放过这种泄露。
    """
    _, models, redaction = _api()
    leaky = redaction.compile_rules(
        (models.RedactionRule(name="手机号", pattern=r"1[3-9]\d{9}", mask="***"),)
    )
    failed = redaction.verify_must_mask(leaky, ("身份证号 11010119900307331X",))
    assert failed, "部分泄露必须被自检抓到 —— 身份证号还在结果里"


def test_redaction_mask_keeps_named_groups() -> None:
    """掩码模板的**命名分组**要生效（`{head}****{tail}`）。"""
    _, models, redaction = _api()
    rules = redaction.compile_rules(
        (
            models.RedactionRule(
                name="手机号",
                pattern=r"(?P<head>1[3-9]\d)\d{4}(?P<tail>\d{4})",
                mask="{head}****{tail}",
            ),
        )
    )
    assert rules.apply("13812345678") == "138****5678"


def test_invalid_regex_fails_at_compile_time_not_request_time() -> None:
    """正则写坏必须在**编译期**炸，而不是等第一条真实数据进来。

    ⚠️ 运行期编译失败 = "某个用户的问题一进来就 500"，
    而错误信息完全看不出是哪个包的正则写坏了。
    """
    _, models, redaction = _api()
    with pytest.raises(models.PackLoadError):
        redaction.compile_rules(
            (models.RedactionRule(name="坏正则", pattern="[unclosed", mask="***"),)
        )


# ============================================================
# ③ 仓库里真实的 IT 包
# ============================================================


def test_repo_it_pack_is_loadable_and_complete() -> None:
    """仓库里的 IT 包必须能加载，且声明齐全。

    ⭐ 这是「零产品代码接入」的最弱形态：一个包放在 packs/ 下就能用，
    不改任何产品文件。
    """
    loader, models, _ = _api()
    pack = loader.load_pack(REPO_ROOT / "packs" / "equipment_ops")
    assert isinstance(pack, models.Pack), f"设备运维包加载失败:\n{pack}"

    assert pack.persona.strip(), "人设不能为空"
    assert pack.welcome_title.strip(), "欢迎区标题不能为空"
    assert pack.welcome_description.strip(), "欢迎区说明不能为空"
    assert pack.safety.notices, "至少要有一条提示条款"
    assert pack.safety.always_notices, "至少要有一条常驻条款（每条答案都带）"
    assert pack.safety.transfer.handoff_text.strip(), "转人工文案不能为空"
    assert pack.safety.transfer.groups, "至少要有一个转人工受理组"
    assert pack.knowledge.docs, "知识目录不能为空"
    assert pack.agents, "至少要声明一个智能体"
    assert pack.supervisor_agent is not None, "必须声明主管智能体"
    assert pack.supervisor_agent.role == "supervisor"
