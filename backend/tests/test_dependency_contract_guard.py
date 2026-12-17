"""
================================================================
守卫: 依赖契约 —— 声明的依赖 与 代码实际 import 的 必须对得上
================================================================

两条独立的"谎报型"缺陷, 都属于**装完才发现**那一族:

1. **退役的依赖不许复活 (切片 5.5)**
   `pymilvus` 随 Milvus 一起退役了（向量库并进 PostgreSQL/pgvector）。
   它若还留在 requirements.txt 里 ⇒ 新机照单全装，装的是**没人调用的客户端**；
   它若还被代码 import ⇒ 说明旧端口没退役干净。
   ⇒ 守卫方向是**"不在"**，而不是"钉位与镜像同版本"。

2. **未声明依赖 (E-4)**
   代码里 `import` 的第三方模块, 必须在 requirements.txt 里有对应声明。
   历史事实: `langchain_core`(app/agents/* 与 app/graph/state.py 到处直接 import)、
   `aiosqlite`(AsyncSqliteSaver 的异步驱动)、`numpy`(embedding_client)、
   `langchain_anthropic`(anthropic provider 适配器) 全部**只靠传递依赖侥幸可用**
   —— 父包哪天改了自己的 pin, import 就断, 而报错点离根因很远。

⭐ 为什么用 AST 而不是字符串扫描: requirements.txt 里有大量注释
(本文件就是例子), 字符串扫描会把注释里的包名也当成"已声明"或"未声明"。

⭐ 为什么要一张别名表: import 名与 PyPI 发行名**不一定同名**
(`jose` → `python-jose`, `dotenv` → `python-dotenv`, `docx` → `python-docx`)。
没有别名表, 这条守卫会一直误报, 而**一直误报的守卫等于没有守卫**。
================================================================
"""

import ast
import re
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = BACKEND_ROOT / "requirements.txt"

#: 要扫描 import 的源码目录(产品代码 + 脚本 + MCP server)
SCAN_DIRS = ("app", "scripts", "mcp_servers")

#: import 名 → PyPI 发行名 的别名(只列**本仓实际用到**的)
IMPORT_TO_DISTRIBUTION = {
    "jose": "python-jose",
    "dotenv": "python-dotenv",
    "docx": "python-docx",
    "pil": "pillow",
    "yaml": "pyyaml",
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "bs4": "beautifulsoup4",
    "serial": "pyserial",
    "pkg_resources": "setuptools",
    "Crypto": "pycryptodome",
    "google": "google-api-python-client",
    # ⭐ 切片 5.1：psycopg_pool **不是独立发行名** —— 它是 psycopg 主发行名的
    #   "pool" extra 一起装出来的（requirements 里写 `psycopg[binary,pool]`）。
    #   而本守卫的归一规则是"下划线→连字符" ⇒ `import psycopg_pool` 会被
    #   归一成 "psycopg-pool"，与声明里的 "psycopg" **不相等** ⇒ 误报。
    #   ⇒ 在这里登记别名，让它映射回真正的发行名。
    "psycopg_pool": "psycopg",
}

#: 本仓自有的顶层包(不是第三方)
LOCAL_MODULES = frozenset(
    {
        "app",
        "data",
        "scripts",
        "mcp_servers",
        "tests",
        "tests_e2e",
        "conftest",
    }
)


def _normalize(name: str) -> str:
    """发行名归一: 大小写不敏感, `_` 与 `-` 等价, 去掉 extras 与版本约束。"""
    name = name.split("[", 1)[0]
    name = re.split(r"[<>=!~\s;\[(]", name, maxsplit=1)[0]
    return name.strip().lower().replace("_", "-")


def _declared_distributions() -> set[str]:
    """requirements.txt 里声明的发行名(归一后)。"""
    out: set[str] = set()
    for raw in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # 去掉行尾注释
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        out.add(_normalize(line))
    return out


def _third_party_imports() -> dict[str, list[str]]:
    """扫源码, 返回 {顶层模块名: [出现的文件]}。"""
    found: dict[str, list[str]] = {}
    stdlib = set(sys.stdlib_module_names)
    for sub in SCAN_DIRS:
        root = BACKEND_ROOT / sub
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            except (OSError, SyntaxError):
                continue
            for node in ast.walk(tree):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module.split(".")[0]]
                for raw in names:
                    if not raw or raw.startswith("_"):
                        continue
                    if raw in LOCAL_MODULES or raw in stdlib:
                        continue
                    found.setdefault(raw, []).append(
                        path.relative_to(BACKEND_ROOT).as_posix()
                    )
    return found


#: ⭐ 切片 5.5：随 Milvus / SQLite 一起退役的发行名
#:   · pymilvus / chromadb —— 向量库已并入 PostgreSQL/pgvector；
#:   · langgraph-checkpoint-sqlite / aiosqlite —— checkpointer 已换 AsyncPostgresSaver，
#:     SQLite saver 客户端再没人调用（app/agent/kernel/checkpointer.py 是唯一真相源）。
RETIRED_DISTRIBUTIONS = (
    "pymilvus",
    "chromadb",
    "langgraph-checkpoint-sqlite",
    "aiosqlite",
)


def _retired_import_hits() -> list[str]:
    """代码里还 import 着已退役发行名的地方（模块名 → 文件列表）。"""
    found = _third_party_imports()
    hits: list[str] = []
    for dist in RETIRED_DISTRIBUTIONS:
        for module, files in found.items():
            if _normalize(module) == _normalize(dist):
                hits.extend(files)
    return sorted(set(hits))


# ============================================================
# 守卫 1: requirements.txt 必须保持纯 ASCII
# ============================================================

def test_requirements_file_is_pure_ascii():
    """⚠️ 该文件自己的文件头就写着"keep this file pure ASCII"。

    原因: pip 在中文 Windows 上用 GBK 读 requirements.txt,
    UTF-8 中文注释会直接把安装搞崩(而且报错与"注释"毫无关系)。
    ⇒ 任何新增的说明文字必须用英文, 或者干脆不写。
    """
    raw = REQUIREMENTS.read_bytes()
    try:
        raw.decode("ascii")
    except UnicodeDecodeError as exc:
        bad = raw.decode("utf-8", errors="replace").splitlines()
        offenders = [
            f"{i}: {line}"
            for i, line in enumerate(bad, 1)
            if any(ord(ch) > 127 for ch in line)
        ]
        raise AssertionError(
            "backend/requirements.txt 含非 ASCII 字符(会让中文 Windows 上的 pip "
            f"用 GBK 解码失败): {offenders[:5]}"
        ) from exc


# ============================================================
# 守卫 2: 已退役的依赖不许复活 (切片 5.5)
# ============================================================

def test_retired_vector_store_dependencies_are_gone():
    """⭐ `pymilvus` / `chromadb` / `langgraph-checkpoint-sqlite` / `aiosqlite` 不得再出现。

    随 Milvus / SQLite 一起退役后，它们只剩一个作用: 让新机白装没人调用的客户端。
    ⇒ 守卫方向是"**不在**", 而不是过去的"钉位与服务端镜像同版本"。
    """
    declared = _declared_distributions()
    offenders = [d for d in RETIRED_DISTRIBUTIONS if _normalize(d) in declared]

    assert not offenders, (
        f"已退役的发行名又出现在 requirements.txt 里: {offenders} —— "
        "向量库已并入 PostgreSQL/pgvector、checkpointer 已换 AsyncPostgresSaver，"
        "这些客户端不再被任何代码调用。"
    )


def test_retired_vector_store_dependencies_are_not_imported():
    """⭐ 代码里也不许再 import 已退役的发行名。

    依赖清单干净了但代码还 import ⇒ 那是**退役做了一半**:
    装机的机器会在 import 期就炸（而不是优雅降级）。
    """
    hits = _retired_import_hits()

    assert not hits, (
        "代码还在 import 已退役的存储层客户端:\n  " + "\n  ".join(hits)
        + "\n\n修法: 向量路改成新端口 app/knowledge/retrieval/vector_store.py 的 get_vector_store()；"
        "checkpointer 改成 app/agent/kernel/checkpointer.py 的 AsyncPostgresSaver。"
    )


# ============================================================
# 守卫 3: 代码 import 的第三方模块都必须在 requirements 里声明 (E-4)
# ============================================================

def test_every_third_party_import_is_declared():
    """⭐ 本条守的是"靠传递依赖侥幸可用"这一族。

    只要代码直接 import 了某个第三方模块, 它就必须出现在 requirements.txt 里 ——
    哪怕当前版本是靠父包传递带进来的。那不是契约, 是运气:
    父包改 pin / 换实现 → import 断 → 报错点离根因很远。
    """
    declared = _declared_distributions()
    missing: dict[str, list[str]] = {}
    for module, files in _third_party_imports().items():
        dist = IMPORT_TO_DISTRIBUTION.get(module, module)
        if _normalize(dist) in declared:
            continue
        missing.setdefault(dist, []).extend(files)

    assert not missing, (
        "以下第三方模块被代码直接 import, 但 requirements.txt 里没有声明:\n  "
        + "\n  ".join(
            f"{dist}  <- {', '.join(sorted(set(files))[:3])}" for dist, files in missing.items()
        )
        + "\n\n修法: 在 backend/requirements.txt 补上该发行名(带版本下界)。"
        "\n若它确实只在该 import 外面包了 try/except 兜住导入失败(可降级), "
        "也**要声明** —— 否则用户第一次用到那个功能就直接崩。"
    )


# ============================================================
# 守卫 4(已放弃): 声明了但没 import 的发行名 = 拼错?
# ============================================================
#
# ⛔ **这条检查做不了, 已放弃** —— 试过, 假阳性太多, 而"一直误报的守卫
# 等于没有守卫"。三类无法机械判定的情形:
#   · `langchain` —— 代码不直接 import 它, 但它是 deepagents 的**版本地板**
#     (deepagents>=0.7 要求 langchain>=1.4), 删了会让 pip 解出一个坏的版本组合;
#   · `python-multipart` —— FastAPI 的 `Form()`/`UploadFile` 的**运行时**要求,
#     代码里永远不会 import 它。
# ⇒ "拼错发行名"这个失败模式由**守卫 3** 覆盖: 拼错 → 被 import 的模块
#   在声明表里找不到 → 守卫 3 直接红。不需要另一条噪声规则。
