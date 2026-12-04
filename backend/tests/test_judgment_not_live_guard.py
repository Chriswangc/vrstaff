"""
================================================================
模块名: test_judgment_not_live_guard.py
作用: 判定层「未上线」状态的守卫 — 阈值没回填就不许开, 且每个接入点必须自报家门
级别: L0 守卫 (审计整改 A-6)
================================================================

背景 (为什么需要这条守卫):

  判定层 (System One) 的阈值**全部是官方 cookbook 的示例占位值**, 没有在本项目
  48 条中文金标上校准过 —— 基准结论是 No-Go (判定侧 -4.2pt)。于是判定层的现状是:
  6 个开关默认全关, 生产路径上的 4 个接入点一律不进入。

  问题不是"没开", 而是**看不出没开**: 代码铺在主链路上, 阈值模块里写着
  "待回填", 接入点里没有任何自述 —— 读代码的人会以为判定层在工作, 或者以为
  开个开关就能用。审计原结论: "判定层铺在主链路上但默认全关 —— 读者会误以为
  它在工作"。

  这条守卫把三件事钉死:

  1. **占位阈值下不许开** (构造期硬拒绝, 不是"默认关")
     "默认关"只挡默认值, 挡不住 .env 里的一行 JUDGMENT_ENABLED=true。
     而占位阈值一旦上线, 生产路由会被没校准的数字改写(意图判错/段落被误丢),
     且全程**没有任何报错** —— 这正是本项目反复吃亏的形态。
     闸门放在 Settings 构造期: 生产里只有一个实例化点 (config.py 末尾
     `settings = Settings()`), 所以它拦得住所有真实启动路径。

  2. **每个接入点必须自报「判定层未上线」**
     用 AST 定位"包含该接入点的那个函数", 要求该函数源码段里带横幅文案 ——
     不是"文件里有这句话就行"(那种写法下, 把标注写到文件角落也能过)。
     文案本身是单一真相源 (judgment_thresholds.JUDGMENT_NOT_LIVE_MARKER)。

  3. **阈值回填后守卫主动要求更新自己**
     THRESHOLDS_BACKFILLED 从 False 翻成 True 时, 期望状态**整体反转**:
     接入点里的「判定层未上线」标注必须撤掉(留着就是一句谎话: 面板上还写着
     "未上线", 实际已经上线)。于是"翻标志"这一个动作会立刻让本守卫变红,
     逼着维护者同时更新标注与本守卫 —— 而不是标志翻了、界面还在骗人。

⚠️ 为什么"阈值回填"这条流程不会被闸门堵死:
   采集数据走 evaluation/judgment_bench.py → 直接调 DecisionClient.ask(),
   而 ask() **不看总开关**(只看 offline / has_key / 熔断 / 限流)。
   守卫 test_bench_collection_path_ignores_master_switch 守着这条不变式 ——
   一旦有人给 ask() 加上总开关判断, "先采数据再回填"就变成死锁, 守卫会红。
"""

import ast
from pathlib import Path

import pytest
from pydantic import ValidationError

APP_DIR = Path(__file__).resolve().parents[1] / "app"
CONFIG_PATH = APP_DIR / "config.py"
THRESHOLDS_PATH = APP_DIR / "utils" / "judgment_thresholds.py"

#: 判定层的 6 个开关 (1 个总开关 + 5 个切入点)。
JUDGMENT_SWITCHES = (
    "JUDGMENT_ENABLED",
    "JUDGMENT_INTENT_ENABLED",
    "JUDGMENT_RAG_GATE_ENABLED",
    "JUDGMENT_GUARDRAIL_ENABLED",
    "JUDGMENT_JUDGE_ENABLED",
    "JUDGMENT_TOOL_DISPATCH_ENABLED",
)

#: 生产路径上的 4 个接入点。
#: 锚点写成 (承载者名, 属性名) —— 用 AST 找到**包含该属性访问的那个函数**,
#: 再要求横幅文案出现在该函数的源码段里。
#: ⚠️ 为什么不写行号: 行号会随任何一次编辑漂移, 守卫会变成"维护成本"
#:    而不是"护栏"。锚点是语义标识, 接入点搬家时守卫会主动报"结构变了"。
ACCESS_POINTS = (
    ("agents/intent.py", "settings", "JUDGMENT_INTENT_ENABLED"),
    ("agents/safety.py", "judgment_guardrail", "is_enabled"),
    ("graph/supervisor.py", "judgment_dispatch", "is_enabled"),
    ("retrieval/graph_rag.py", "settings", "JUDGMENT_RAG_GATE_ENABLED"),
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _enclosing_function_segment(path: Path, owner: str, attr: str) -> str:
    """返回"包含 `owner.attr` 访问"的那个函数/方法的源码段。

    找不到就报错 —— 那说明接入点被搬家或改名了, 守卫必须显式更新,
    而不是悄悄放宽断言(放宽 = 假绿)。
    """
    src = _read(path)
    tree = ast.parse(src)
    lines = src.splitlines()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for sub in ast.walk(node):
            if (
                isinstance(sub, ast.Attribute)
                and sub.attr == attr
                and isinstance(sub.value, ast.Name)
                and sub.value.id == owner
            ):
                return "\n".join(lines[node.lineno - 1: node.end_lineno])
    raise AssertionError(
        f"{path.relative_to(APP_DIR.parent)} 里找不到锚点 {owner}.{attr} —— "
        "接入点结构变了, 守卫必须显式更新(不许放宽断言)"
    )


class TestSwitchDefaults:
    """开关的类默认值必须是关的。"""

    @pytest.mark.parametrize("switch", JUDGMENT_SWITCHES)
    def test_class_default_is_off(self, switch):
        """
        ⚠️ 断言**类默认值**, 不是运行时实例的值。
        实例值会读到本机 .env —— 那样断言的是"本机配了什么",
        不是"代码的默认是什么"(与 tests/test_admin_seed_password.py 同款纪律)。
        """
        from app.config import Settings

        assert Settings.model_fields[switch].default is False, f"{switch} 应默认关闭"

    def test_placeholder_flag_is_false(self):
        """
        当前阈值是官方示例占位值 → 判定层未上线。

        ⚠️ 这条断言是"当前状态"的显式记录: 阈值回填后它必然变红,
        那正是设计意图 —— 回填阈值是产品决策, 必须有人显式承认,
        而不是悄悄翻一个布尔值。
        """
        from app.utils.judgment_thresholds import THRESHOLDS_BACKFILLED

        assert THRESHOLDS_BACKFILLED is False, (
            "阈值已回填? 请同步更新本守卫: 撤掉接入点的「判定层未上线」标注, "
            "并把这里的断言改成 True"
        )


class TestHardGate:
    """占位阈值下, 构造 Settings 必须拒绝打开任何判定开关。"""

    @pytest.mark.parametrize("switch", JUDGMENT_SWITCHES)
    def test_config_refuses_to_enable_switch(self, switch):
        from app.config import Settings

        with pytest.raises(ValidationError) as exc:
            Settings(_env_file=None, **{switch: True})

        message = str(exc.value)
        assert "判定层未上线" in message, "报错必须说清是「判定层未上线」, 而不是泛泛的校验失败"
        assert switch in message, f"报错必须点名是哪个开关: {switch}"

    def test_all_switches_off_is_accepted(self):
        """全关必须能正常构造 —— 闸门不能把默认配置也拦死。"""
        from app.config import Settings

        settings = Settings(_env_file=None)
        for switch in JUDGMENT_SWITCHES:
            assert getattr(settings, switch) is False

    def test_allowed_after_thresholds_backfilled(self, monkeypatch):
        """
        阈值回填后必须能开 —— 否则这道闸变成"永远打不开"的死锁。

        ⚠️ monkeypatch 的是 app.config 里的**模块级名字**: 校验器读的就是它。
           改 judgment_thresholds 的源模块不会影响已经 import 进来的 config。
        """
        import app.config as config_mod
        from app.config import Settings

        monkeypatch.setattr(config_mod, "THRESHOLDS_BACKFILLED", True)
        settings = Settings(_env_file=None, JUDGMENT_ENABLED=True)
        assert settings.JUDGMENT_ENABLED is True


class TestNotLiveBanner:
    """每个接入点必须自报「判定层未上线」。"""

    @pytest.mark.parametrize(
        "rel_path,owner,attr",
        ACCESS_POINTS,
        ids=[f"{p[0]}::{p[1]}.{p[2]}" for p in ACCESS_POINTS],
    )
    def test_access_point_carries_marker(self, rel_path, owner, attr):
        """
        横幅文案必须落在**包含该接入点的那个函数**里。

        ⚠️ 期望状态由 THRESHOLDS_BACKFILLED 决定:
           - 未回填 → 必须带「判定层未上线」;
           - 已回填 → 必须**不带**(留着就是谎话: 面板写着未上线, 实际已上线)。
           所以翻标志这一个动作会立刻让本守卫变红, 逼着维护者同时更新
           标注与守卫 —— 这就是"守卫主动要求更新自己"。
        """
        from app.utils.judgment_thresholds import (
            JUDGMENT_NOT_LIVE_MARKER,
            THRESHOLDS_BACKFILLED,
        )

        segment = _enclosing_function_segment(APP_DIR / rel_path, owner, attr)
        if THRESHOLDS_BACKFILLED:
            assert JUDGMENT_NOT_LIVE_MARKER not in segment, (
                f"{rel_path} 仍挂着「{JUDGMENT_NOT_LIVE_MARKER}」标注, "
                "但阈值已回填 —— 标注必须撤掉, 否则对外文案是假的"
            )
        else:
            assert JUDGMENT_NOT_LIVE_MARKER in segment, (
                f"{rel_path} 的接入点缺少「{JUDGMENT_NOT_LIVE_MARKER}」标注 —— "
                "读代码的人会误以为判定层在工作"
            )

    def test_config_declares_marker(self):
        """config.py 里的开关定义处也必须带标注(总开关 + 子开关组)。"""
        from app.utils.judgment_thresholds import JUDGMENT_NOT_LIVE_MARKER

        src = _read(CONFIG_PATH)
        assert src.count(JUDGMENT_NOT_LIVE_MARKER) >= 2, (
            "config.py 里判定层开关处的标注不足 —— "
            "总开关与 5 个子开关定义处都要标明当前是未上线状态"
        )

    def test_marker_has_single_source(self):
        """横幅文案只有一个出处 —— 守卫按同一个常量扫描源码。"""
        from app.utils.judgment_thresholds import JUDGMENT_NOT_LIVE_MARKER

        assert JUDGMENT_NOT_LIVE_MARKER == "判定层未上线"
        # 文案是常量而不是散落的字面量: 各接入点用的是同一个常量
        assert JUDGMENT_NOT_LIVE_MARKER in _read(THRESHOLDS_PATH)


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

        from app.utils.decision_client import DecisionClient

        source = inspect.getsource(DecisionClient.ask)
        assert "JUDGMENT_ENABLED" not in source, (
            "ask() 开始看总开关了 → 「先采数据再回填」的流程会死锁"
        )
