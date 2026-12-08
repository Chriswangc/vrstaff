"""
================================================================
模块名: test_judgment_not_live_guard.py
作用: 判定层「未上线」状态的守卫 — 生产路径不得有接入点, 且开关不可被偷开
级别: L0 守卫 (审计整改 A-6)
================================================================

背景 (为什么需要这条守卫):

  判定层 (System One) 的阈值**全部是官方 cookbook 的示例占位值**, 没有在本项目
  48 条中文金标上校准过 —— 基准结论是 No-Go (判定侧 -4.2pt)。

  切片 1 之后, 判定层**整体搬进教学包** (app/learn/l5_typed_judgment/_impl/),
  生产路径上的 4 个接入点 (agents/intent / agents/safety / graph/supervisor /
  retrieval/graph_rag) 随旧编排一起删除 ⇒ 现在**一个接入点都不剩**。

  问题从"没开"变成了"看不出没开"的反面: 如果哪天有人在生产路径里重新
  import 一次判定层, 读代码的人会以为判定层在工作, 或者以为开个开关就能用。

  这条守卫把三件事钉死:

  1. **占位阈值下判定层不会被偷开**
     教学副本的配置是 **frozen dataclass 且不从环境变量读取判定开关**
     ⇒ 环境变量 / 运行期赋值都开不了它。这比旧版的"构造期硬拒绝"更强:
     旧版还能被 `settings.JUDGMENT_ENABLED = True` 绕过 (pydantic 实例可变)。

  2. **生产路径不得有判定层接入点**
     扫 app/ (除教学包 app/learn/** 与评估 harness app/evaluation/**):
     不得 import 任何判定层模块, 也不得在产品配置里留 JUDGMENT_* 字段。
     ⭐ 这不是"断言旧模块不存在"的糊弄式守卫 —— 原守卫守的正是
        「生产路径上的接入点必须自报家门 (判定层未上线)」, 而新架构里
        **正确形态就是零接入点**: 读代码的人不可能误以为判定层在工作。
        旧接入点随旧编排删除, 这条不变量随之升级为"零接入点"。

  3. **阈值回填后守卫主动要求更新自己**
     THRESHOLDS_BACKFILLED 从 False 翻成 True 时, 期望状态整体反转:
     「判定层未上线」的标注必须撤掉, 且生产路径的零接入点断言必须改写成
     "接入点必须自报家门"。于是"翻标志"这一个动作会立刻让本守卫变红,
     逼着维护者同时更新标注与本守卫。
"""

import ast
import dataclasses
from pathlib import Path

import pytest

APP_DIR = Path(__file__).resolve().parents[1] / "app"
CONFIG_PATH = APP_DIR / "config.py"
THRESHOLDS_PATH = APP_DIR / "learn" / "l5_typed_judgment" / "_impl" / "thresholds.py"
IMPL_CONFIG_PATH = APP_DIR / "learn" / "l5_typed_judgment" / "_impl" / "config.py"

#: 判定层的 6 个开关 (1 个总开关 + 5 个切入点)。
JUDGMENT_SWITCHES = (
    "JUDGMENT_ENABLED",
    "JUDGMENT_INTENT_ENABLED",
    "JUDGMENT_RAG_GATE_ENABLED",
    "JUDGMENT_GUARDRAIL_ENABLED",
    "JUDGMENT_JUDGE_ENABLED",
    "JUDGMENT_TOOL_DISPATCH_ENABLED",
)

#: 判定层的模块前缀 —— 生产路径一旦 import 它们, 就是"接入点复活了"。
JUDGMENT_MODULE_MARKERS = (
    "app.learn.l5_typed_judgment",
    "app.agents.judgment",
    "app.utils.decision_client",
    "app.utils.judgment_thresholds",
)

#: 生产路径的扫描范围: app/ 下除教学包与评估 harness 之外的**全部**模块。
#: ⚠️ app/evaluation/** 是**被许可**的例外 —— 它是判定层的采集/基准 harness,
#:    "先采数据再回填"的流程要求它能直接调 DecisionClient.ask()。
EXCLUDED_PREFIXES = ("learn/", "evaluation/")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _production_modules() -> list[Path]:
    """返回生产路径下的全部 .py 模块(排除教学包与评估 harness)。"""
    out = []
    for path in sorted(APP_DIR.rglob("*.py")):
        rel = path.relative_to(APP_DIR).as_posix()
        if any(rel.startswith(prefix) for prefix in EXCLUDED_PREFIXES):
            continue
        out.append(path)
    return out


def _imported_module_names(tree: ast.AST) -> set[str]:
    """抽出该模块 import 到的所有模块名(相对导入记为相对名)。"""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # 相对导入: 本包内部, 判据用不到
                continue
            if node.module:
                names.add(node.module)
            for alias in node.names:
                names.add(f"{node.module}.{alias.name}")
    return names


class TestSwitchDefaults:
    """开关的默认值必须是关的, 且判定层未上线。"""

    def test_placeholder_flag_is_false(self):
        """
        当前阈值是官方示例占位值 → 判定层未上线。

        ⚠️ 这条断言是"当前状态"的显式记录: 阈值回填后它必然变红,
        那正是设计意图 —— 回填阈值是产品决策, 必须有人显式承认,
        而不是悄悄翻一个布尔值。
        """
        from app.learn.l5_typed_judgment._impl.thresholds import THRESHOLDS_BACKFILLED

        assert THRESHOLDS_BACKFILLED is False, (
            "阈值已回填? 请同步更新本守卫: 撤掉「判定层未上线」标注, "
            "并把这里的断言改成 True"
        )

    @pytest.mark.parametrize("switch", JUDGMENT_SWITCHES)
    def test_config_default_is_off(self, switch):
        """
        ⚠️ 断言**字段默认值**, 不是运行时实例的值。
        教学副本的配置是从环境变量注入 key 的 (DASHSCOPE_API_KEY),
        但判定开关**不**读环境变量 ⇒ 默认值就是"这个开关永远开不了"。
        """
        from app.learn.l5_typed_judgment._impl.config import Settings

        defaults = {f.name: f.default for f in dataclasses.fields(Settings)}
        assert switch in defaults, f"判定开关 {switch} 在教学副本配置里缺失"
        assert defaults[switch] is False, f"{switch} 应默认关闭"


class TestHardGate:
    """占位阈值下, 判定开关**无法**被打开 —— 不是"默认关", 是"开不了"。"""

    @pytest.mark.parametrize("switch", JUDGMENT_SWITCHES)
    def test_environment_cannot_open_the_switch(self, switch, monkeypatch):
        """
        ⚠️ 教学副本的判定开关**不从环境变量读取**。

        "默认关"挡不住 .env 里的一行 JUDGMENT_ENABLED=true —— 占位阈值一旦
        上线, 生产路由会被没校准的数字改写, 且全程**没有任何报错**。
        ⇒ 这里断言的是"连环境变量这条后门都没有"。
        """
        from app.learn.l5_typed_judgment._impl.config import Settings

        monkeypatch.setenv(switch, "true")
        monkeypatch.setenv("JUDGMENT_ENABLED", "true")
        settings = Settings()
        for name in JUDGMENT_SWITCHES:
            assert getattr(settings, name) is False, (
                f"{name} 读了环境变量 —— 判定开关必须不能被环境变量偷开"
            )

    def test_config_is_frozen(self):
        """
        ⭐ 冻结 ⇒ 运行期改不了开关。

        旧版是 pydantic Settings(可变): `settings.JUDGMENT_ENABLED = True`
        就能在运行期打开占位阈值。新版是 frozen dataclass ⇒ 同样的攻击
        会直接抛 FrozenInstanceError。
        """
        from app.learn.l5_typed_judgment._impl.config import settings

        with pytest.raises(dataclasses.FrozenInstanceError):
            settings.JUDGMENT_ENABLED = True  # type: ignore[misc]

    def test_is_enabled_is_false_for_every_gate(self):
        """判定层的每个路由函数在默认配置下都必须报"未启用"。"""
        from app.learn.l5_typed_judgment._impl import guardrail, judge, tool_dispatch

        assert guardrail.is_enabled() is False
        assert judge.is_enabled() is False
        assert tool_dispatch.is_enabled() is False

    def test_allowed_after_thresholds_backfilled(self):
        """
        阈值回填后必须能开 —— 否则这道闸变成"永远打不开"的死锁。

        frozen dataclass 用 dataclasses.replace 造一个"回填后"的实例来表达。
        """
        from app.learn.l5_typed_judgment._impl.config import Settings

        backfilled = dataclasses.replace(Settings(), JUDGMENT_ENABLED=True)
        assert backfilled.JUDGMENT_ENABLED is True


class TestProductionPathHasNoAccessPoint:
    """⭐ 生产路径**零接入点** —— 判定层只在教学包里。"""

    @pytest.mark.parametrize(
        "path", _production_modules(), ids=lambda p: p.relative_to(APP_DIR).as_posix()
    )
    def test_production_module_does_not_import_judgment_layer(self, path):
        tree = ast.parse(_read(path))
        imported = _imported_module_names(tree)
        offenders = sorted(
            name
            for name in imported
            if any(marker in name for marker in JUDGMENT_MODULE_MARKERS)
        )
        assert not offenders, (
            f"{path.relative_to(APP_DIR).as_posix()} import 了判定层 {offenders} —— "
            "判定层只在教学包 app/learn/l5_typed_judgment/ 里, "
            "生产路径出现它就意味着占位阈值被接回了主链路"
        )

    def test_product_config_declares_no_judgment_switches(self):
        """
        ⭐ 产品配置里不得再留 JUDGMENT_* 字段。

        判定层不在生产路径上, 产品配置里留着 6 个永远为假的开关只会让人
        误以为"配一下就能开" —— 而真配了还开不了, 因为没人实现接入。
        """
        tree = ast.parse(_read(CONFIG_PATH))
        offenders: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.target.id.startswith("JUDGMENT_"):
                    offenders.append(node.target.id)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id.startswith("JUDGMENT_"):
                        offenders.append(target.id)
        assert not offenders, (
            f"app/config.py 里仍有判定层开关字段 {offenders} —— "
            "判定层已搬进教学包, 产品配置面不该再留这些永远打不开的旋钮"
        )

    def test_no_judgment_switch_is_read_in_production(self):
        """生产路径不得读 `settings.JUDGMENT_*` —— 读它就是接回来的第一步。"""
        offenders: list[str] = []
        for path in _production_modules():
            tree = ast.parse(_read(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr.startswith("JUDGMENT_"):
                    offenders.append(f"{path.relative_to(APP_DIR).as_posix()}:{node.lineno}")
        assert not offenders, (
            f"生产路径读取了判定层开关 {offenders} —— "
            "判定层不在生产路径上, 任何一次读取都是接线的前奏"
        )


class TestNotLiveMarker:
    """「判定层未上线」这条横幅文案只有一个出处, 且写在阈值模块里。"""

    def test_marker_has_single_source(self):
        """横幅文案只有一个出处 —— 守卫按同一个常量扫描源码。"""
        from app.learn.l5_typed_judgment._impl.thresholds import JUDGMENT_NOT_LIVE_MARKER

        assert JUDGMENT_NOT_LIVE_MARKER == "判定层未上线"
        # 文案是常量而不是散落的字面量: 各接入点用的是同一个常量
        assert JUDGMENT_NOT_LIVE_MARKER in _read(THRESHOLDS_PATH)

    def test_thresholds_module_declares_the_not_live_state(self):
        """
        阈值模块必须**自报**当前是未上线状态。

        为什么这条仍然要守: 生产路径零接入点只保证"没人在主链路上用判定层",
        但阈值模块是判定层的**唯一真相源** —— 读它的人(未来的维护者)必须
        一眼看到"这还是占位值, 不能上线"。
        """
        from app.learn.l5_typed_judgment._impl.thresholds import (
            JUDGMENT_NOT_LIVE_MARKER,
            THRESHOLDS_BACKFILLED,
        )

        src = _read(THRESHOLDS_PATH)
        assert JUDGMENT_NOT_LIVE_MARKER in src, (
            "阈值模块里没有「判定层未上线」标注 —— "
            "读代码的人会误以为这组阈值是可直接上线的"
        )
        if not THRESHOLDS_BACKFILLED:
            assert "THRESHOLDS_BACKFILLED: bool = False" in src, (
                "未回填状态必须写死成 False —— 否则翻标志就等于偷偷上线"
            )

    def test_impl_config_documents_the_hard_gate(self):
        """
        教学副本的配置必须写明"判定开关不从环境变量读取"这条语义。

        ⚠️ 这条守的是**口径**: 教学文档与代码必须说同一件事。
        少了这句说明, 读者会以为把 .env 里的开关设成 true 就能在教学里跑通
        真实判定 —— 而实际上它恒为关闭。
        """
        src = _read(IMPL_CONFIG_PATH)
        assert "环境变量" in src, (
            "教学副本配置里没有交代判定开关与环境变量的关系 —— "
            "口径缺失会让人以为在 .env 里能打开它"
        )
        assert "JUDGMENT_ENABLED: bool = False" in src, (
            "教学副本的总开关默认值必须是 False"
        )


class TestBenchPathNotBlocked:
    """采集流程不能被新闸门堵死。"""

    def test_bench_collection_path_ignores_master_switch(self):
        """
        DecisionClient.ask() **不能**看总开关。

        为什么: 阈值回填的前置步骤是"用真实模型采一批数据"(
        evaluation/judgment_bench.py → client.ask(...))。若 ask() 开始看
        JUDGMENT_ENABLED, 而总开关又要求阈值先回填 → 死锁:
        要回填得先开, 要开得先回填。
        """
        import inspect

        from app.learn.l5_typed_judgment._impl.decision_client import DecisionClient

        source = inspect.getsource(DecisionClient.ask)
        assert "JUDGMENT_ENABLED" not in source, (
            "ask() 开始看总开关了 → 「先采数据再回填」的流程会死锁"
        )
