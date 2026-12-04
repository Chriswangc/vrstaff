"""
================================================================
脚本名: scripts/dev/verify_ts_syntax_precheck.py
================================================================
验证 `verify_e2e_catches_regressions.py` 里**新加的 TS/TSX 落盘前语法预检**
本身有效。

⭐ 为什么需要这个脚本 (2026-10-30 批次 8-O 实测):
  变异替换串是**逐字插入**目标文件的(只手工回填 \1) ⇒ 想写字面引号必须
  **直接写** `"`; 写成 `\"`(正则式转义)落进 .tsx 就是"反斜杠+引号"
  ⇒ esbuild **收集期**就报错 ⇒ 守卫根本没跑 ⇒ 那不是"守卫能红", 是**假绿**。
  ⇒ 框架补了落盘前语法预检。但**预检自己**要是哪天被改坏(比如 loader 映射写错),
  坏变异又会静默溜过去 ⇒ 需要一个能自证的脚本。

用法:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/verify_ts_syntax_precheck.py

判据(全部必须成立):
  ① 原始文件能被 esbuild 解析 ⇒ 预检在这个文件上**在射程内**(否则自证无意义)
  ② 原文必须**放行**
  ③ 注入一个语法错(多一个右括号)必须被**拦下**
  ④ 注入"只错在引号上"(字面引号写成反斜杠+引号)必须被**拦下**  ← 8-O 实测踩的那类

本脚本**只读**目标文件 + 调框架里的函数, 不改任何产品文件。
================================================================
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

BACKEND_ROOT = pathlib.Path(__file__).resolve().parents[2]
FRAMEWORK = BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py"
TARGET = BACKEND_ROOT.parent / "frontend" / "src" / "components" / "NotificationDrawer.tsx"


def _load_framework():
    spec = importlib.util.spec_from_file_location("vrstaff_verify_e2e", FRAMEWORK)
    if spec is None or spec.loader is None:  # pragma: no cover - 兜底
        raise RuntimeError(f"加载不了框架脚本: {FRAMEWORK}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    mod = _load_framework()

    if not TARGET.exists():
        print(f"[verify] ❌ 目标文件不存在: {TARGET}")
        return 2
    with TARGET.open("r", encoding="utf-8", newline="") as fh:
        original = fh.read()

    ok = True

    def expect_raise(name: str, text: str) -> None:
        nonlocal ok
        try:
            mod._precheck_ts_syntax(TARGET, original, text)
        except AssertionError:
            print(f"  ✅ {name}: 预检拦住了")
            return
        except Exception as exc:  # noqa: BLE001 - 自证脚本要把异常类型报出来
            print(f"  ❌ {name}: 抛的不是 AssertionError 而是 {type(exc).__name__}: {exc}")
            ok = False
            return
        print(f"  ❌ {name}: 预检**放行**了 ⇒ 它没在守这条性质")
        ok = False

    loader = mod._ESBUILD_LOADERS.get(TARGET.suffix)
    print("[verify] ① 原始文件必须能被 esbuild 解析(否则预检不在射程内)")
    err = mod._esbuild_error(original, loader) if loader else "no loader"
    print(f"     loader={loader}  esbuild_error(original)={err!r}")
    if err is not None:
        print("  ❌ 原始文件 esbuild 就解析不了 ⇒ 本自证无意义")
        return 2

    print("[verify] ② 原文必须放行")
    try:
        mod._precheck_ts_syntax(TARGET, original, original)
        print("  ✅ 原文放行")
    except Exception as exc:  # noqa: BLE001
        print(f"  ❌ 原文被误拦: {exc}")
        ok = False

    print("[verify] ③ 注入语法错必须被拦下")
    expect_raise("多一个右括号", original.replace("</div>", "</div>)", 1))

    print("[verify] ④ 只错在引号上(8-O 实测踩到的那类)必须被拦下")
    expect_raise(
        "字面引号写成反斜杠+引号",
        original.replace(
            '<span className="notification-item-title">',
            '<span className=\\"notification-item-title\\">',
            1,
        ),
    )

    print("[verify] 结论:", "✅ 预检有效" if ok else "❌ 预检无效")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
