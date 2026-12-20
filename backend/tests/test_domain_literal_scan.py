"""
================================================================
守卫: 领域字面量 —— 产品代码里**零**包字面量（切片 4 · 4-6）
================================================================
目标（ADR-0006 决策 45 / 规约决策 46）：换一个垂类不改产品代码。

⭐ 这条守卫在 4-6 换了**三样东西**，每一件都有原因：

  ① 清单**从包派生**（不再硬编码）
     旧版把「包声明的字面量」写成一份**硬编码清单**（`PACK_LITERALS`），
     注释里写着「切片 1 起改为从 pack.yaml 读取」—— 但**代码里没改**。
     ⇒ 后果：那 6 个角色名（知识管家 / 业务专家 / IT 工程师 / 工单专员 /
     接线员 / 小助手）随旧 Python 画像一起**删掉了**，却仍留在清单里；
     另有 4 个岗位 id（finance / sales / ops / front_desk / researcher）
     **从来没有**出现在任何包里 ⇒ 清单是**过期**的。
     ⇒ 4-6 起：清单 = **从 `packs/*/pack.yaml` 现算**（真相源 = 包本身）。

  ② 判据从「命中必须登记归属切片」改成**零容忍**
     旧版规则 B：命中只要登记在 `LITERAL_OWNERS` 里就算合法 ⇒
     那张台账登记的「切片 2 / 切片 3」**两片都做完了** ⇒ 登记已过期 ⇒
     台账本身成了「过期规则的合法化器」。
     ⇒ 4-6 起：产品代码里**一处**包字面量都不许有 ⇒ 台账退休。

  ③ 自检口径换了
     旧版的「扫描口径没坏」判据是「必须扫得到东西」⇒ 清零之后它会
     **因为环境干净而红**（假红）。⇒ 改成两条不依赖现场数据的自证：
     ① 对**合成样本**能报出命中；② 扫描面覆盖到**哨兵文件**。

⚠️ 口径（与切片 0 起点表可比）：
  · 只扫 **AST 字符串常量**（**精确等值**），不扫注释；
    docstring **算**（它也是字符串常量）—— 与旧口径一致 ⇒ 起点可比。
  · 精确等值而不是子串包含：`ops` 作为子串会命中 `operations`。

⚠️ **包路径不在口径里**：`VRSTAFF_DOMAIN_PACK` 的默认值 `packs/it_support`
  是**部署默认**（规约决策 42 / ADR-0006 明文写着「默认是 IT 运维包」），
  换垂类靠**环境变量**、不改产品代码 ⇒ 它不是「垂类耦合」，
  把它算进来会让这条守卫逼着产品代码放弃**合法的部署默认**。
  ⇒ 口径 = **包里声明的标识性字符串**（包 id / 岗位 id / 岗位名 /
  岗位 title / 包名 / server id / server 名）。

⚠️ 这些用例必须能**变红**才算有效守卫
  · 往产品代码里塞一处包字面量 ⇒ 零容忍那条红
  · 把清单换成硬编码/清空 ⇒ 「清单从包派生」那条红
  · 把扫描面缩到一个文件 ⇒ 「扫描面覆盖」那条红
（探针：`backend/scripts/dev/probe_domain_literal_scan_red.py`）
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
APP_DIR = BACKEND_ROOT / "app"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.packs.loader import Pack, available_packs, load_pack  # noqa: E402

#: 扫描面自检用的**哨兵文件**（相对 backend/）
#: ⚠️ 挑的是「一定存在、且一定是产品代码」的文件 ⇒ 扫错目录时它们不在列 ⇒ 红。
SENTINEL_FILES: tuple[str, ...] = (
    "app/config.py",
    "app/modules/chat/router.py",
    "app/agent/kernel/graph.py",
    "app/packs/loader.py",
)


# ============================================================
# 清单：从包派生（真相源 = 包本身）
# ============================================================


def _pack_dirs() -> list[Path]:
    """仓库里已安装的包目录（按 id 排序 ⇒ 顺序稳定）。"""
    packs_root = REPO_ROOT / "packs"
    return [packs_root / pack_id for pack_id in sorted(available_packs())]


def _pack_literals() -> frozenset[str]:
    """包里声明的**标识性字符串**（包 id / 岗位 / server / 名称）。

    ⚠️ **从包现算**，不在这里写死 —— 写死的那份在 4-6 之前已经过期
    （含已删除画像的 6 个角色名 + 从未存在的 4 个岗位 id）。

    ⚠️ **fail-closed**：包加载不出来 ⇒ 直接抛（而不是「扫不到 ⇒ 绿」）。
      「清单为空 ⇒ 零命中 ⇒ 绿」是最阴的一种假绿。
    """
    literals: set[str] = set()
    for pack_dir in _pack_dirs():
        pack = load_pack(pack_dir)
        if not isinstance(pack, Pack):
            raise AssertionError(
                f"包加载失败 ⇒ 清单算不出来（守卫 fail-closed）: {pack_dir}\n{pack}"
            )
        literals.add(pack.id)
        literals.add(pack.name)
        for agent in pack.agents:
            literals.update({agent.id, agent.name, agent.title})
        for server in pack.mcp_servers:
            literals.update({server.id, server.name})
    return frozenset(value for value in literals if value)


# ============================================================
# 扫描器
# ============================================================


def _literals_in_source(source: str, literals: frozenset[str]) -> list[str]:
    """一段源码里命中的包字面量（精确等值、去重、排序）。

    ⚠️ 用 **AST** 而不是文本搜索：`operations` 里含 `ops`、
    注释里写「包 id 是 hr_assistant」也不是耦合 ⇒ 文本搜索全都会误报。
    """
    tree = ast.parse(source)
    found: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value in literals
        ):
            found.add(node.value)
    return sorted(found)


def _scanned_files() -> list[Path]:
    """扫描面：`app/` 下（**教学层除外**）的全部模块。

    ⚠️ 教学层 `app/learn/` 是**教学包的自足副本**（判定层金标等），
      里面出现垂类字面量是**教学内容**，不是产品耦合 ⇒ 排除。
    """
    files: list[Path] = []
    for path in sorted(APP_DIR.rglob("*.py")):
        rel_parts = path.relative_to(APP_DIR).parts
        if "learn" in rel_parts or "__pycache__" in rel_parts:
            continue
        files.append(path)
    return files


def _hits_by_file() -> dict[str, list[str]]:
    """每个文件里命中的包字面量（精确等值、AST 字符串常量口径）。"""
    literals = _pack_literals()
    result: dict[str, list[str]] = {}
    for path in _scanned_files():
        try:
            source = path.read_text(encoding="utf-8")
        except OSError:  # pragma: no cover - 读不到就不算命中（不是耦合）
            continue
        found = _literals_in_source(source, literals)
        if found:
            result[path.relative_to(BACKEND_ROOT).as_posix()] = found
    return result


# ============================================================
# 判据
# ============================================================


def _offenders_text(hits: dict[str, list[str]]) -> str:
    """把命中清单渲染成一段可读的报错文字（**空清单 ⇒ 空串**）。

    ⭐ 为什么要抽成纯函数：
      判据本体是「有没有命中 ⇒ 报不报错」⇒ 如果它跟「怎么报错」写在一坨，
      那「把报错渲染改成什么都不报」这种**摘掉判据**的坏法，
      **只有这条守卫自己**能发现 ⇒ 用一条**反向自检**（喂已知命中进去）
      把判据钉住（与 4-5 终点表守卫的 R5 同款纪律）。
    """
    if not hits:
        return ""
    lines = [
        "产品代码里出现了领域包字面量 ⇒ 「换一个垂类不改产品代码」这条不变量破了:",
        *(f"  {rel} → {lits}" for rel, lits in sorted(hits.items())),
        "⇒ 要么改成读包声明，要么把那个包字面量挪出产品代码",
    ]
    return "\n".join(lines)


def test_product_code_has_no_pack_literals() -> None:
    """⭐ 产品代码里**一处**包字面量都不许有。

    ⚠️ 4-6 之前这条判据是「命中必须登记归属切片」（台账）⇒
      那张台账登记的切片 2 / 切片 3 **都做完了** ⇒ 规则已过期 ⇒
      「过期规则 + 过期登记」= 永远绿 ⇒ 换成**零容忍**。
    """
    offenders = _offenders_text(_hits_by_file())
    assert not offenders, offenders


def test_zero_tolerance_judgement_reports_a_planted_hit() -> None:
    """⭐ 反向自检：判据本身必须**能报出**命中（否则它就是个摆设）。

    ⚠️ 为什么必须单独一条：
      判据是「产品代码零命中」⇒ 现场干净时它**恒绿** ⇒
      「把报错渲染摘掉」这种坏法**不会被自己发现** ⇒
      这里喂一份**已知的命中**进去 ⇒ 判据必须报警。
    """
    planted = {"app/_probe_example.py": ["hr_assistant"]}
    text = _offenders_text(planted)
    assert text, "判据对已知命中都不报错 ⇒ 判据被摘掉了（守卫是装饰）"
    assert "hr_assistant" in text, f"报错没指出命中的字面量: {text!r}"


def test_literal_list_is_derived_from_the_packs() -> None:
    """清单必须**真的来自包**（不是写死的一份）。

    ⭐ 为什么必须单独一条：
      判据是「产品代码零命中」⇒ **清单为空时它恒绿**
      ⇒ 清单本身必须被钉住（否则「清单算不出来」= 假绿）。

    ⭐⭐ 判据**独立重算**（直接读 YAML，不走 `app.packs.loader`）：
      守卫自己的判据**不许调用被测对象自己的函数** ⇒ 这里要是也用
      `load_pack`，那「loader 少读了一个字段」这类坏法就**查不出来**
      （共因失效）⇒ 一条**另一条路**的重算（原始 YAML）才是对照。
    """
    import yaml

    literals = _pack_literals()
    assert literals, "从包算出来的清单是空的 ⇒ 扫描口径坏了 ⇒ 这条守卫会永远绿"

    expected: set[str] = set()
    for pack_dir in _pack_dirs():
        data = yaml.safe_load(pack_dir.joinpath("pack.yaml").read_text(encoding="utf-8"))
        expected.add(str(data["id"]))
        expected.add(str(data["name"]))
        # ⭐ S4：名册字段从 `employees` 升级为 `agents`（id/name/title）
        for agent in data.get("agents") or []:
            expected.add(str(agent["id"]))
            expected.add(str(agent["name"]))
            expected.add(str(agent.get("title") or ""))
        for server in (data.get("tools") or {}).get("mcp_servers") or []:
            expected.add(str(server["id"]))
            expected.add(str(server.get("name") or ""))

    expected = {value for value in expected if value}
    assert literals == expected, (
        "从包算出来的清单与包文件里声明的对不上 ⇒ 派生口径坏了:\n  "
        f"少了: {sorted(expected - literals)}\n"
        f"多了: {sorted(literals - expected)}"
    )


def test_scanner_detects_a_planted_literal() -> None:
    """⭐ 扫描器自证：对**合成样本**必须报得出命中。

    ⚠️ 为什么不是「扫得到东西」（旧口径）：
      4-6 之后产品代码**本来就该是干净的** ⇒ 「必须扫到东西」会
      **因为环境干净而红**（假红）⇒ 判据必须与现场数据无关。
    """
    literals = _pack_literals()
    assert literals, "从包算出来的清单为空 ⇒ 下面的合成样本注定扫不到"
    probe_literal = sorted(literals)[0]
    sample = f'EXAMPLE = "{probe_literal}"\n'
    found = _literals_in_source(sample, literals)
    assert found, "扫描器对合成样本都扫不出东西 ⇒ 扫描口径坏了 ⇒ 守卫会永远绿"
    assert probe_literal in found, f"合成样本里的包字面量没被报出来: {found}"


def test_scanner_ignores_comments() -> None:
    """⭐ 口径自证：注释里的字面量**不算**命中（否则改个注释就红）。"""
    literals = _pack_literals()
    sample = '# 这里的 hr_assistant 只是注释\nX = 1\n'
    assert _literals_in_source(sample, literals) == [], (
        "注释里的字面量被算成命中 ⇒ 口径错了（文本搜索式的误报）"
    )


def test_scan_covers_the_whole_product_tree() -> None:
    """⭐ 扫描面自检：扫到的范围必须是**整个产品代码**，不是一两个文件。

    ⚠️ 「扫错目录 = 永远绿」：扫描面缩到只剩干净的文件 ⇒ 零容忍恒绿。
      ⇒ 判据落在**哨兵文件**上（不是「模块数 > N」那种会随重构漂的数）。
    """
    scanned = {
        path.relative_to(BACKEND_ROOT).as_posix() for path in _scanned_files()
    }
    missing = [rel for rel in SENTINEL_FILES if rel not in scanned]
    assert not missing, (
        f"扫描面里少了这些哨兵文件 ⇒ 扫描范围不对（会永远绿）: {missing}"
    )
    assert len(scanned) > 50, (
        f"只扫到 {len(scanned)} 个模块 ⇒ 扫描面小得可疑 ⇒ 扫描范围不对"
    )
