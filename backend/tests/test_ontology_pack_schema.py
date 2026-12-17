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
IT_PACK = REPO_ROOT / "packs" / "equipment_ops"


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
    """正式包（equipment_ops）通过 ontology.contract 声明 L2 契约。"""
    from app.packs.loader import load_pack
    from app.packs.models import Pack

    pack = load_pack(IT_PACK)
    assert isinstance(pack, Pack), f"包加载失败: {pack}"
    assert pack.ontology.contract == "ontology.yaml"
    assert (IT_PACK / pack.ontology.contract).is_file()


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
    assert "ontology_semantic" in ids, f"包里没有本体语义 server: {sorted(ids)}"
    assert "ontology" not in ids, (
        "server id 不能叫 `ontology` —— 它会成为领域字面量, "
        "让 app/api/ontology.py 里的 tags=['ontology'] 红"
    )
    server = next(s for s in pack.mcp_servers if s.id == "ontology_semantic")
    assert server.risk == "READ", "本体工具必须是 READ 档（只读语义层, 不执行 SQL）"
    assert any("ontology_semantic" in a.tools for a in pack.agents), (
        "本体工具没有绑给任何智能体 ⇒ 智能体问不到本体"
    )


def test_pack_without_ontology_section_has_no_contract(tmp_path: Path) -> None:
    """不声明 `ontology` 的包默认无契约（最小包不被本体拖住）。"""
    from app.packs.loader import load_pack
    from app.packs.models import Pack

    root = _write_pack(tmp_path, ontology_block="")
    pack = load_pack(root)
    assert isinstance(pack, Pack), f"夹具包加载失败: {pack}"
    assert pack.ontology.contract == ""


def test_contract_path_escaping_pack_root_is_rejected(tmp_path: Path) -> None:
    """契约路径必须是包根内相对路径（`..` / 绝对路径 ⇒ 拒绝加载）。"""
    from app.packs.loader import load_pack
    from app.packs.models import PackErrors

    for bad in ("../outside.yaml", "/etc/passwd"):
        root = _write_pack(
            tmp_path,
            ontology_block=f"ontology:\n  contract: {bad}\n",
            pack_id="fixture_bad",
        )
        result = load_pack(root)
        assert isinstance(result, PackErrors), f"非法契约路径被放行: {bad}"
        assert "ontology.contract" in {e.field for e in result.field_errors}, result


def test_unknown_ontology_field_is_rejected(tmp_path: Path) -> None:
    """`ontology` 段里的多余字段必须被拒（拼错的键不许被静默忽略）。"""
    from app.packs.loader import load_pack
    from app.packs.models import PackErrors

    root = _write_pack(
        tmp_path,
        ontology_block="ontology:\n  contract: ontology.yaml\n  typo_key: 1\n",
    )
    result = load_pack(root)
    assert isinstance(result, PackErrors), f"多余字段被静默忽略了: {result}"
    assert any("typo_key" in e.field for e in result.field_errors), result


def test_contract_field_is_parsed(tmp_path: Path) -> None:
    """`ontology.contract` 必须被 loader 读进模型（S2 起运行时真相源）。"""
    from app.packs.loader import load_pack
    from app.packs.models import Pack

    root = _write_pack(tmp_path, ontology_block="ontology:\n  contract: ontology.yaml\n")
    pack = load_pack(root)
    assert isinstance(pack, Pack), f"夹具包加载失败: {pack}"
    assert pack.ontology.contract == "ontology.yaml"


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
    """S2 起随包本体工具运行期只读本地契约：不含 AO 凭据，也不发网络请求。"""
    source = (IT_PACK / "tools" / "ontology_server.py").read_text(encoding="utf-8")
    assert "AO_API_TOKEN" not in source, "运行期工具不应持有 AO 凭据"
    assert "x-api-key" not in source, "运行期工具不应带 AO 鉴权头"
    assert "urllib" not in source and "httpx" not in source and "requests" not in source
    assert "print(token" not in source


@pytest.fixture(autouse=True)
def _no_side_effects() -> None:
    """本文件只读, 不写任何东西（`shutil` 只是备用, 留个显式声明）。"""
    assert shutil is not None
