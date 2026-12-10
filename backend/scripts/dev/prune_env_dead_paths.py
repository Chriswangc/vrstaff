"""
================================================================
模块名: prune_env_dead_paths.py
作用: 清掉 backend/.env 里被数据根覆盖的**死配置**行 (方案 E5)
级别: 开发期一次性工具 (幂等, 可重复执行)

为什么需要它:
  backend/.env 显式设置了 VRSTAFF_DATA_DIR (=C:/vrstaff-data)。按
  app/config.py::_derive_runtime_paths 的规则 1 —— **根一旦显式设置就是整棵
  树的权威**, 4 个派生路径一律按根重算。于是 .env 里那几行
  MODELS_DIR / BM25_INDEX_PATH / UPLOAD_DIR / WORKSPACE_DIR 是**死配置**:
  它们写什么都不生效。

  ⭐ 切片 5.5：SQLite 整体退役 ⇒ 原清单里的 `SQLITE_PATH` /
    `CHECKPOINT_DB_PATH` 两个字段**已从配置里物理删除** ⇒ 它们不再是
    "死配置"，而是**根本不被读**的行 ⇒ 本脚本的清单跟着收窄到
    **现存的 4 个派生路径**（app/config.py::_derive_runtime_paths 的
    derived 字典一一对应）。

  为什么这是 bug 而不只是冗余:
    1. **误导**: 改 .env 里那几行以为改了路径, 实际不生效 ——
       而"以为改了"正是排障时最花时间的假设。
    2. **危险**: 它们的默认值是 D:/vrstaff-data/... —— 那是会复位的
       USB 外接盘。谁在另一台机器上照抄 .env, 运行时数据就落到了那块盘上,
       而本机的数据在 C: —— 两台机器行为不一致, 且没有报错。

  ⛔ 本脚本**只删死配置行**, 绝不碰任何凭据行 (API key / 密码 / JWT secret):
     它按"键名白名单"精确删除, 不做正则模糊匹配, 也不重排文件内容。

用法:
  python scripts/dev/prune_env_dead_paths.py [--dry-run]
================================================================
"""

import argparse
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = BACKEND_ROOT / ".env"

#: 被数据根覆盖的派生路径 (与 app/config.py::_derive_runtime_paths 的
#: derived 字典一一对应 —— 少一条 = 漏清; 多一条 = 删掉**活着的**配置)。
DEAD_KEYS = ("MODELS_DIR", "BM25_INDEX_PATH", "UPLOAD_DIR", "WORKSPACE_DIR")

#: 追加到 .env 末尾的说明 (让人一眼看出这些路径去哪了)
NOTE = (
    "# ── 数据根说明 ──────────────────────────────────────────────\n"
    "# 本文件显式设置了 VRSTAFF_DATA_DIR, 按 app/config.py::_derive_runtime_paths\n"
    "# 的规则 1「根是整棵树的权威」, 下面 4 条路径都由它派生, 写在 .env 里是\n"
    "# **死配置**(改了不起作用, 还会误导人以为改了):\n"
    "#   MODELS_DIR / BM25_INDEX_PATH / UPLOAD_DIR / WORKSPACE_DIR\n"
    "# 想单独钉某一条? 就**别设根**, 直接写那 4 个字段。\n"
    "# ⭐ 切片 5.5：数据库不再有「文件路径」(SQLITE_PATH / CHECKPOINT_DB_PATH\n"
    "#   已随 SQLite 退役删除) ⇒ 数据库位置只看 PG_DSN。\n"
)

#: 含这些字样的注释行是"路径专属"的, 路径没了注释也要跟着删
DEAD_COMMENT_MARKERS = ("D:/vrstaff-data", "D:\\vrstaff-data")


def _is_key(line: str) -> bool:
    s = line.strip()
    return bool(s) and not s.startswith("#") and "=" in s


def _key_name(line: str) -> str:
    return line.split("=", 1)[0].strip()


def prune(text: str) -> tuple[str, list[str]]:
    """返回 (新文本, 被删除的键名列表)。"""
    lines = text.splitlines()
    out: list[str] = []
    removed: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if _is_key(line) and _key_name(line) in DEAD_KEYS:
            removed.append(_key_name(line))
            i += 1
            # 顺带吃掉紧邻上方的**路径专属注释**(不是所有注释)
            while out and out[-1].strip().startswith("#"):
                if any(m in out[-1] for m in DEAD_COMMENT_MARKERS):
                    out.pop()
                    continue
                break
            continue
        out.append(line)
        i += 1

    if not removed:
        return text, []

    # 追加说明 (若还没有)
    body = "\n".join(out).rstrip("\n")
    if "数据根说明" not in body:
        body += "\n\n" + NOTE
    return body + "\n", removed


def main() -> int:
    parser = argparse.ArgumentParser(description="清理 .env 里的死配置路径")
    parser.add_argument("--dry-run", action="store_true", help="只报告, 不写文件")
    args = parser.parse_args()

    if not ENV_PATH.exists():
        print(f"[prune] .env 不存在: {ENV_PATH}")
        return 0

    raw = ENV_PATH.read_text(encoding="utf-8-sig")
    has_bom = raw.startswith("\ufeff")
    new_text, removed = prune(raw)

    if not removed:
        print("[prune] 没有需要清理的死配置 (已是最新)")
        return 0

    print(f"[prune] 将删除死配置键: {', '.join(removed)}")
    if args.dry_run:
        print("[prune] --dry-run: 未写文件")
        return 0

    # ⚠️ 保留原文件的 BOM 设置 —— 改编码会让 pydantic-settings 读第一个键时
    #   把 BOM 当成键名的一部分(键名变成 "\ufeffVRSTAFF_DATA_DIR"), 静默失效。
    encoding = "utf-8-sig" if has_bom else "utf-8"
    ENV_PATH.write_text(new_text, encoding=encoding, newline="\n")
    print(f"[prune] 已写回 {ENV_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
