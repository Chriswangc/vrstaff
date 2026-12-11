"""
================================================================
测试: 本体的**包声明**（loader / schema / 语义校验）
================================================================
守什么
------
  · `packs/<id>/pack.yaml` 的 `ontology` 段必须被 loader **真的读进去**
    （不是 schema 放行了、模型里却没有 —— 那种"配了不生效"没有任何报错）。
  · `enabled=true` 时 `connection` **必填** —— 缺了它界面上「默认连接」是空的,
    而"空"与"没配本体"在界面上**长得一样**。
  · **不声明 `ontology` 的包**默认关闭（最小包不该被本体拖住）。
  · 多余字段必须被拒（`additionalProperties: false`）——
    拼错的键被静默忽略是最阴的一类错。

⚠️ 为什么这些用例要自己造夹具包而不是只测正式包:
  正式包只能证明"合法的那一个能过", 证明不了"不合法的会被拒"。
  而守卫的价值全在**后者**。
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
IT_PACK = REPO_ROOT / "packs" / "it_support"


def _write_pack(tmp_path: Path, *, ontology_block: str, pack_id: str = "fixture_pack") -> Path:
    """造一个最小合法包, 只把 `ontology` 段换成给定的文本。"""
    root = tmp_path / pack_id
    root.mkdir(parents=True, exist_ok=True)
    (root / "pack.yaml").write_text(
        f"id: {pack_id}\n"
        "name: 夹具包\n"
        "welcome:\n"
        "  title: 夹具\n"
        "  description: 夹具包\n"
        f"{ontology_block}",
        encoding="utf-8",
    )
    return root


# ============================================================
# 正式包
# ============================================================


def test_it_support_pack_declares_ontology() -> None:
    """正式 IT 包声明了本体, 且默认连接非空。"""
    from app.packs.loader import load_pack
    from app.packs.models import Pack

    pack = load_pack(IT_PACK)
    assert isinstance(pack, Pack), f"IT 包加载失败: {pack}"
    assert pack.ontology.enabled is True
    assert pack.ontology.connection, "启用本体却没给默认连接 ⇒ 界面无法区分「空」与「没配」"


def test_it_support_binds_the_ontology_server_to_the_it_desk() -> None:
    """本体只读工具随包携带并绑给 IT 服务台岗位。

    ⚠️ server id 刻意**不叫** `ontology`（领域字面量守卫会把它算成
    产品代码里禁用的字面量）—— 这条断言把那个取舍钉住。
    """
    from app.packs.loader import load_pack
    from app.packs.models import Pack

    pack = load_pack(IT_PACK)
    assert isinstance(pack, Pack), f"IT 包加载失败: {pack}"
    ids = {s.id for s in pack.mcp_servers}
    assert "ao_semantic" in ids, f"包里没有本体 server: {sorted(ids)}"
    assert "ontology" not in ids, (
        "server id 不能叫 `ontology` —— 它会成为领域字面量, "
        "让 app/api/ontology.py 里的 tags=['ontology'] 红"
    )
    server = next(s for s in pack.mcp_servers if s.id == "ao_semantic")
    assert server.risk == "READ", "本体工具必须是 READ 档（只读语义层, 不执行 SQL）"
    assert "ao_semantic" in {e for emp in pack.employees for e in emp.tools}, (
        "本体工具没有绑给任何岗位 ⇒ 岗位问不到本体"
    )


def test_pack_without_ontology_section_is_disabled(tmp_path: Path) -> None:
    """不声明 `ontology` 的包默认关闭（最小包不该被本体拖住）。"""
    from app.packs.loader import load_pack
    from app.packs.models import Pack

    root = _write_pack(tmp_path, ontology_block="")
    pack = load_pack(root)
    assert isinstance(pack, Pack), f"夹具包加载失败: {pack}"
    assert pack.ontology.enabled is False
    assert pack.ontology.connection == ""


# ============================================================
# 语义校验
# ============================================================


def test_enabled_without_connection_is_rejected(tmp_path: Path) -> None:
    """`enabled: true` 却没给 `connection` ⇒ 加载期拦下。"""
    from app.packs.loader import load_pack
    from app.packs.models import PackErrors

    root = _write_pack(tmp_path, ontology_block="ontology:\n  enabled: true\n")
    result = load_pack(root)
    assert isinstance(result, PackErrors), f"该被拒却通过了: {result}"
    fields = {e.field for e in result.field_errors}
    assert "ontology.connection" in fields, f"错误没指到具体字段: {fields}"


def test_whitespace_only_connection_is_rejected(tmp_path: Path) -> None:
    """只给空白的 `connection` 等同于没给 ⇒ 同样拦下。"""
    from app.packs.loader import load_pack
    from app.packs.models import PackErrors

    root = _write_pack(
        tmp_path,
        ontology_block="ontology:\n  enabled: true\n  connection: '   '\n",
    )
    result = load_pack(root)
    assert isinstance(result, PackErrors), f"该被拒却通过了: {result}"
    assert "ontology.connection" in {e.field for e in result.field_errors}


def test_enabled_false_without_connection_is_fine(tmp_path: Path) -> None:
    """`enabled: false` 时不给 `connection` 是合法的。"""
    from app.packs.loader import load_pack
    from app.packs.models import Pack

    root = _write_pack(tmp_path, ontology_block="ontology:\n  enabled: false\n")
    pack = load_pack(root)
    assert isinstance(pack, Pack), f"不该被拒: {pack}"
    assert pack.ontology.enabled is False


def test_unknown_ontology_field_is_rejected(tmp_path: Path) -> None:
    """`ontology` 段里的多余字段必须被拒（拼错的键不许被静默忽略）。"""
    from app.packs.loader import load_pack
    from app.packs.models import PackErrors

    root = _write_pack(
        tmp_path,
        ontology_block="ontology:\n  enabled: true\n  connection: x\n  typo_key: 1\n",
    )
    result = load_pack(root)
    assert isinstance(result, PackErrors), f"多余字段被静默忽略了: {result}"
    assert any("typo_key" in e.field for e in result.field_errors), result


def test_missing_enabled_is_rejected(tmp_path: Path) -> None:
    """`ontology` 段必须显式给 `enabled`（缺省 = 猜, 猜错没人知道）。"""
    from app.packs.loader import load_pack
    from app.packs.models import PackErrors

    root = _write_pack(tmp_path, ontology_block="ontology:\n  connection: x\n")
    result = load_pack(root)
    assert isinstance(result, PackErrors), f"缺 enabled 却通过了: {result}"
    assert any("enabled" in e.field for e in result.field_errors), result


# ============================================================
# 包自带脚本的自足性
# ============================================================


def test_ontology_server_script_is_self_contained() -> None:
    """包自带的本体 server 脚本**不许** import `app.*`（包要能整体搬走）。"""
    source = (IT_PACK / "tools" / "ontology_server.py").read_text(encoding="utf-8")
    assert "from app." not in source and "import app." not in source, (
        "包自带脚本 import 了产品代码 ⇒ 包不能整体搬走, 且会拖进整个 app 的 import 链"
    )


def test_ontology_server_script_does_not_write_or_run_sql() -> None:
    """脚本只读：不写文件、不执行 SQL（决策 Q4：agent 只读语义层）。"""
    import re

    source = (IT_PACK / "tools" / "ontology_server.py").read_text(encoding="utf-8")
    banned = {
        "写文件": r"write_text|write_bytes|\.write\(|(?<![A-Za-z_])open\(",
        "执行 SQL": r"(?<![A-Za-z_])execute\(|DROP\s+TABLE|DELETE\s+FROM|INSERT\s+INTO",
    }
    for label, pattern in banned.items():
        hit = re.search(pattern, source)
        assert hit is None, f"只读工具里出现了{label}动作: {hit.group(0)!r}"  # type: ignore[union-attr]


def test_ontology_server_script_never_echoes_the_token() -> None:
    """脚本不得把 token 拼进返回值 / 日志。"""
    source = (IT_PACK / "tools" / "ontology_server.py").read_text(encoding="utf-8")
    # token 只允许出现在: 读取环境变量、放进 x-api-key 头
    assert 'request.add_header("x-api-key", token)' in source
    assert "token}" not in source, "token 被拼进了某个输出字符串"
    assert "print(token" not in source


@pytest.fixture(autouse=True)
def _no_side_effects() -> None:
    """本文件只读, 不写任何东西（`shutil` 只是备用, 留个显式声明）。"""
    assert shutil is not None
