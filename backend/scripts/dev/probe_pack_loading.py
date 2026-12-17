"""
================================================================
脚本名: scripts/dev/probe_pack_loading.py
作用: 核实领域包能不能被加载（切片 1 的第一个接缝）
================================================================
设计思路:
  切片 1 的第一步是"包能加载"。但"能加载"这句话本身没有内容 ——
  它至少要回答三件事：
    ① 清单能不能通过 schema + 语义校验？
    ② 脱敏规则编译得过吗？测试向量真的被脱敏了吗？
    ③ 报出来的错误是不是**字段级**的（能指出改哪一行）？

  本探针把三件事都打出来，并且**故意造一个坏包**看错误长什么样 ——
  因为"错误信息看不出该改哪一行"是最难在事后发现的缺陷。

用法:
  cd backend && python scripts/dev/probe_pack_loading.py
================================================================
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.packs.loader import available_packs, load_pack  # noqa: E402
from app.packs.models import Pack, PackErrors  # noqa: E402
from app.packs.redaction import compile_rules, verify_must_mask  # noqa: E402


def _show_pack(pack: Pack) -> None:
    print(f"  id={pack.id!r} name={pack.name!r}")
    print(f"  人设: {(pack.persona or '').splitlines()[0] if pack.persona else '(空)'}")
    print(f"  欢迎区: {pack.welcome_title!r}")
    print(f"  知识目录: {pack.knowledge.docs!r} 图谱={pack.graph_enabled}")
    print(f"  条款 {len(pack.safety.notices)} 条（常驻 {len(pack.always_notices)} / "
          f"条件 {len(pack.conditional_notices)}）")
    print(f"  脱敏规则 {len(pack.safety.redaction.rules)} 条，测试向量 "
          f"{len(pack.safety.redaction.must_mask)} 条")
    print(f"  转人工: 热线 {pack.safety.transfer.hotline!r}，"
          f"受理组 {len(pack.safety.transfer.groups)} 个")
    print(f"  智能体 {len(pack.agents)} 个: {', '.join(pack.agent_ids)}")


def _probe_domain_pack() -> bool:
    print("=" * 60)
    print("① 领域包加载（packs/equipment_ops）")
    print("=" * 60)
    result = load_pack(REPO_ROOT / "packs" / "equipment_ops")
    if isinstance(result, PackErrors):
        print("FAIL —— 字段级错误:")
        for e in result.field_errors:
            print(f"  - {e.field}: {e.message}")
        return False
    _show_pack(result)

    print()
    print("② 脱敏自检")
    rules = compile_rules(result.safety.redaction.rules)
    failed = verify_must_mask(rules, result.safety.redaction.must_mask)
    if failed:
        print(f"FAIL —— {len(failed)} 条向量没被脱敏: {failed}")
        for v in result.safety.redaction.must_mask:
            print(f"    {v!r} → {rules.apply(v)!r}")
        return False
    print("  OK —— 全部测试向量被脱敏")
    for v in result.safety.redaction.must_mask:
        print(f"    {v!r} → {rules.apply(v)!r}")

    print()
    print("③ 脱敏规则对任意文本生效")
    sample = "联系人 13812345678，证件 11010119900307331X，卡号 6222021234567890"
    print(f"    {sample!r}")
    print(f"  → {rules.apply(sample)!r}")
    return True


def _probe_bad_pack() -> bool:
    """故意造一个坏包，看错误是不是字段级的。"""
    print()
    print("=" * 60)
    print("④ 坏包的错误必须是字段级的")
    print("=" * 60)
    bad = {
        "id": "bad_pack",
        "name": "",
        "welcome": {"title": "x"},  # 缺 description
        "agents": [
            {"id": "a", "name": "A", "handoff_to": ["b"]},
            {"id": "b", "name": "B", "handoff_to": ["a"]},  # 长度 2 往返 = 合法
        ],
        "safety": {
            "notices": [
                {"id": "n1", "text": "x", "always": False},  # 条件条款缺 keywords
                {"id": "n1", "text": "y"},  # id 重复
            ],
            "transfer": {"handoff_text": "转"},
        },
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "bad_pack"
        root.mkdir()
        (root / "pack.yaml").write_text(
            json.dumps(bad, ensure_ascii=False), encoding="utf-8"
        )
        result = load_pack(root)

    if not isinstance(result, PackErrors):
        print("FAIL —— 坏包竟然加载成功了")
        return False

    print(f"  报了 {len(result.field_errors)} 条字段级错误:")
    for e in result.field_errors:
        print(f"  - {e.field}: {e.message}")

    # 必须能指出"哪个字段"—— 每条错误都要有非空 field
    no_field = [e for e in result.field_errors if not e.field]
    if no_field:
        print(f"FAIL —— {len(no_field)} 条错误没指出字段")
        return False

    # 必须报出我们埋进去的 schema 级问题
    # ⚠️ schema 不过时**不跑**语义校验（见 `load_pack`：语义校验假设字段类型正确），
    #   所以这里只断言 schema 级字段错误；语义级问题另用合法 schema 的夹具测。
    fields = {e.field for e in result.field_errors}
    expected = {
        "name",
        "welcome.description",
        "agents[0].handoff_to",
        "agents[1].handoff_to",
    }
    missing = expected - fields
    if missing:
        print(f"FAIL —— 该报但没报的字段: {sorted(missing)}")
        print(f"  实际报了: {sorted(fields)}")
        return False
    print("  OK —— 埋进去的问题都被逐条指出")
    return True


def main() -> int:
    print("已安装的包:", available_packs())
    ok = _probe_domain_pack()
    ok = _probe_bad_pack() and ok
    print()
    print("=" * 60)
    print("结论:", "包能加载，错误是字段级的" if ok else "有问题，见上")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
