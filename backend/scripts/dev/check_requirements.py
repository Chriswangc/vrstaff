"""
================================================================
模块名: check_requirements.py
作用: 判断 backend/.venv 里的依赖是否与 requirements.txt 同步
================================================================
为什么需要它 (E-5):

start.sh 此前用 `python -c "import fastapi, langgraph"` 判断"依赖装好了没"。
这个判据有两个致命问题:

  1. **只看两个包**: requirements.txt 里新增任何依赖, 判据依然为真 →
     永远不装 → 运行期 ImportError, 而报错点离根因(清单变了)很远。
     本仓正在新增依赖 (2026-10-22 那批就补了 langchain-core / aiosqlite /
     numpy / langchain-anthropic 四个声明), 这条判据正好会踩中。
  2. **只看"能不能 import"**: 即便某个包被卸了/坏了, 只要那两个能 import
     就放行。

本模块的做法: **给 requirements.txt 算指纹, 与安装时留下的戳比对**。
指纹变了 = 清单变了 = 需要重装。

⭐ 为什么用指纹而不是"逐个 import 检查":
  · 逐个检查要维护一张"分发名 → import 名"的映射表, 而那张表必然漂移
    (python-multipart / multipart, python-dotenv / dotenv, ...)
  · 指纹对"清单变了没有"这件事是**完备**的 —— 清单是唯一真相源
  · 代价: 清单没变但环境被破坏时发现不了 —— 所以额外保留一个廉价的
    import 冒烟检查, 两者都过才算就绪

运行方式:
  python scripts/dev/check_requirements.py                     # 检查(退出码 0=就绪)
  python scripts/dev/check_requirements.py --write-stamp       # 安装后写戳
================================================================
"""

import hashlib
import importlib.util
import sys
from pathlib import Path

#: 默认的清单与安装戳位置 (backend/requirements.txt / backend/.venv/.requirements.sha256)
DEFAULT_REQUIREMENTS = Path(__file__).resolve().parents[2] / "requirements.txt"
DEFAULT_STAMP = Path(__file__).resolve().parents[2] / ".venv" / ".requirements.sha256"

#: 廉价的 import 冒烟检查 —— 只查**顶层**包, 不 import 应用代码。
#:
#: ⚠️ 为什么只查这三个: 逐个查全部依赖需要一张"分发名 → import 名"的
#:   映射表, 而那张表会漂移 (而且我们已经有另一条守卫在做 import ↔ 声明
#:   的对账, 见 tests/test_dependency_contract_guard.py)。这里的职责是
#:   "环境是不是整个坏了", 不是"每一个包都在不在"。
SMOKE_IMPORTS: tuple[str, ...] = ("fastapi", "langgraph", "pydantic")


def fingerprint(requirements_path: str | Path) -> str:
    """requirements.txt 的内容指纹 (sha256)。

    ⚠️ 算的是**字节**, 不是解析后的依赖集 —— 因为 requirements.txt 里
      还有注释、选项行、空行, 而那些改动同样应该触发重装 (比如换源、
      加 --index-url)。
    """
    return hashlib.sha256(Path(requirements_path).read_bytes()).hexdigest()


def read_stamp(stamp_path: str | Path) -> str:
    """读安装戳; 读不到当空串 (空串 = 还没按当前清单装过)。"""
    try:
        return Path(stamp_path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def write_stamp(requirements_path: str | Path, stamp_path: str | Path) -> None:
    """安装成功后写戳。"""
    target = Path(stamp_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(fingerprint(requirements_path) + "\n", encoding="utf-8")


def smoke_check() -> list[str]:
    """返回**找不到**的顶层包名列表 (空 = 通过)。

    ⚠️ 用 find_spec 而不是 import: import 会真的执行模块代码(慢, 且可能
      有副作用), find_spec 只查"装没装"。
    """
    missing: list[str] = []
    for name in SMOKE_IMPORTS:
        try:
            if importlib.util.find_spec(name) is None:
                missing.append(name)
        except (ImportError, ValueError):
            missing.append(name)
    return missing


def is_up_to_date(
    requirements_path: str | Path, stamp_path: str | Path
) -> tuple[bool, str]:
    """依赖是否就绪。返回 (是否就绪, 原因)。

    原因要写得能直接当启动日志看 —— 排查时最缺的就是"为什么又装了一遍"。
    """
    req = Path(requirements_path)
    if not req.exists():
        return False, f"找不到 requirements 文件: {req}"

    stamp = read_stamp(stamp_path)
    if not stamp:
        return False, "没有安装戳(从未按当前清单装过, 或清单改过)"

    current = fingerprint(req)
    if stamp != current:
        return False, "requirements.txt 已变更(指纹不一致) —— 需要重装依赖"

    missing = smoke_check()
    if missing:
        return False, f"依赖冒烟检查失败: 找不到 {missing}"

    return True, "依赖与清单一致"


def _arg(argv: list[str], name: str, default: Path) -> Path:
    """取 `--name value` 形式的参数 (也接受 `--name=value`)。"""
    prefix = name + "="
    for i, item in enumerate(argv):
        if item == name and i + 1 < len(argv):
            return Path(argv[i + 1])
        if item.startswith(prefix):
            return Path(item[len(prefix):])
    return default


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    requirements = _arg(argv, "--requirements", DEFAULT_REQUIREMENTS)
    stamp = _arg(argv, "--stamp", DEFAULT_STAMP)

    if "--write-stamp" in argv:
        write_stamp(requirements, stamp)
        print(f"[requirements] 已写入安装戳: {stamp}")
        return 0

    ok, reason = is_up_to_date(requirements, stamp)
    print(f"[requirements] {reason}")
    return 0 if ok else 1


if __name__ == "__main__":  # pragma: no cover - 手工自检入口
    raise SystemExit(main())
