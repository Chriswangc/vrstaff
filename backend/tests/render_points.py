"""
================================================================
8-Q 共享层: 「渲染点」的推导 + 族定义 + 性质检查
================================================================
批次 8-Q (2026-10-31) 的主题 —— **渲染点口径统一 + 守卫改推导式**。

⭐ 本模块存在的理由 (三条, 每条都对应一次真实踩坑):

① **核心逻辑必须住独立模块, 不能住在测试文件里**
   变异注册表里有**直接改测试文件**的变异 ⇒ 判据若与测试文件同生共死,
   变异"顺手"把判据删掉/改弱, 变异就变成 no-op (7-X 实测踩过)。
   ⇒ 与 tests/_mcp_guard.py 同款理由: 探针住独立模块, 测试文件只做接线。

② **族定义只有一份**
   8-O 的 APPROVAL_CONSUMERS 漂移过一次: 8-P 把 MessageDock 改成读纯函数
   `pendingApprovalCount` 之后, 旧正则再也扫不到它 ⇒ 清单判成「已不消费」。
   ⇒ 清单若在两个文件里各写一遍, 漂移是必然事件, 不是意外。

③ **清单必须能被推导核对**
   8-O 的 T6 不变量判据是「该组件**被某个测试 import 过**」——
   ⭐ 而 8-Q 查出的活缺陷(编排页摊裸英文状态)恰恰在一个**既在清单里、
   又被 import 过**的组件上 ⇒ 那条判据**结构上就抓不到它**。
   ⇒ 所以: 清单必须与「从源码推导出来的结果」**双向对账**,
     且每条性质要打在**效果**上(该渲染点有没有走标签表), 不是打在
     「有人碰过这个文件」上。

⭐ 扫描范围 (8-Q Q4): `components/` + `shell/` + 顶层 `App.tsx`
   —— 旧实现硬过滤 `components/` 前缀 ⇒ shell/ 下 4 个渲染点与 App.tsx
   **永远进不了任何清单** (结构性盲区)。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
FRONTEND_SRC = REPO_DIR / "frontend" / "src"
FRONTEND_TESTS = REPO_DIR / "frontend" / "tests"

#: 后端守卫目录 (pytest 用例文件) —— 2026-10-31 批次 8-R 新增。
#:   用途: 「登记的门控点有没有真的被守卫盯着」的**覆盖度推导**需要扫它。
BACKEND_TESTS = REPO_DIR / "backend" / "tests"

#: 扫描根目录 (相对 FRONTEND_SRC)。8-Q Q4: 纳入 shell/。
SCAN_ROOTS: tuple[str, ...] = ("components", "shell")

#: 顶层文件也算渲染点 (App.tsx 直接读多个 store 的槽位)。
SCAN_TOP_FILES: tuple[str, ...] = ("App.tsx",)


# ============================================================
# 读源码 + 剥注释
# ============================================================

#: JS/TS 注释。
#:
#: ⚠️⚠️ **必须用正则, 不能用 Python 的 tokenize**:
#:   Python 的 tokenizer 只认 `#` 注释 —— `//` 在它是**整除运算符**,
#:   于是 JS 行注释会被当成"运算符 + 后面一串 token" ⇒ **一行都没剥掉**。
#:   (实测: tokenize 版的剥法在 EmployeesRoster.tsx 上把注释
#:   「此前这里写死「7 日」」原样留在结果里。)
#:
#: ⚠️ **必须位置保持** (用等长空白替换, 而不是删掉):
#:   删掉会把 `STATUS_LABELS[ev.to_status]` 变成 `STATUS_LABELS[ ev . to_status ]`
#:   ⇒ 后续「查表表达式」与「字段相邻性」的判断全部失效。
_JS_COMMENT_RE = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)


def strip_js_comments(src: str) -> str:
    """剥掉 JS/TS 注释, **保持长度与位置不变**。

    ⭐ 为什么必须剥: 每一处**修好的地方**都在注释里写着「此前这里写死了 7 日」
    / 「8-O 修了 actor」这类说明 ⇒ 不剥就全部假红 (8-P 实测踩过)。
    ⭐ 为什么必须位置保持: 见上面 _JS_COMMENT_RE 的说明。
    """
    return _JS_COMMENT_RE.sub(lambda m: " " * len(m.group(0)), src)


def strip_py_comments(src: str) -> str:
    """剥掉 Python 注释 —— 同上, 否则注释里的字面量会造成假红。"""
    import io
    import tokenize

    out: list[str] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.COMMENT:
                continue
            out.append(tok.string)
    except tokenize.TokenError:  # pragma: no cover - 源码不完整时的兜底
        return src
    return " ".join(out)


def frontend_source(rel: str) -> str:
    """读前端源文件并剥掉注释。"""
    path = FRONTEND_SRC / rel
    assert path.exists(), f"前端源文件不存在: {path}"
    return strip_js_comments(path.read_text(encoding="utf-8"))


def frontend_source_files() -> list[str]:
    """扫描范围内的全部前端源文件 (相对 FRONTEND_SRC, 用 / 分隔)。

    ⭐ 范围 = SCAN_ROOTS 下的 .ts/.tsx + SCAN_TOP_FILES。
    """
    out: list[str] = []
    for root in SCAN_ROOTS:
        base = FRONTEND_SRC / root
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if path.suffix in (".ts", ".tsx"):
                out.append(path.relative_to(FRONTEND_SRC).as_posix())
    for rel in SCAN_TOP_FILES:
        if (FRONTEND_SRC / rel).exists():
            out.append(rel)
    return out


# ============================================================
# 查表表达式: 「有没有走标签表」
# ============================================================

def lookup_spans(src: str, labels: str) -> list[str]:
    """抽出所有 ``LABELS[<表达式>]`` 的**表达式内容**。

    ⚠️ 不能用正则 ``LABELS\\[[^\\]]*\\]``: 属性值里可能有 ``]``
    (如 ``as TaskStatus`` 之外的嵌套索引) ⇒ 朴素匹配会在中间截断。
    ⇒ 做法: 从 ``LABELS[`` 起跟踪方括号深度, 深度回到 0 时才收口。
    """
    out: list[str] = []
    marker = labels + "["
    i = 0
    while True:
        j = src.find(marker, i)
        if j < 0:
            break
        k = j + len(marker)
        depth = 1
        start = k
        while k < len(src) and depth:
            c = src[k]
            if c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        out.append(src[start:k])
        i = k + 1
    return out


def strip_lookups(src: str, labels: str) -> str:
    """把 ``LABELS[...]`` 的**整个查表表达式**去掉。

    ⇒ 剩下的就是「没走标签表」的用法。8-P 的「剥注释后扫」同款思路:
    先把**正确的那部分**拿掉, 再看剩下的还有没有违规。
    """
    out: list[str] = []
    i = 0
    marker = labels + "["
    while True:
        j = src.find(marker, i)
        if j < 0:
            out.append(src[i:])
            break
        out.append(src[i:j])
        k = j + len(marker)
        depth = 1
        while k < len(src) and depth:
            c = src[k]
            if c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        out.append(" " * (k - j))
        i = k + 1
    return "".join(out)


# ============================================================
# 族
# ============================================================

@dataclass(frozen=True)
class Property:
    """一条**族性质**。

    check 收到「剥掉注释后的该渲染点源码」, 返回**违规描述列表** (空 = 通过)。
    ⭐ 判据一律打在**效果**上: 「这个渲染点有没有走该族的真相源」。

    ⭐ scope —— 本性质**只对命中它的渲染点生效**。
       用途: 区分**宿主**与**内容渲染者**。
       例: 转人工这条数据的宿主是 ChatWindow(它只决定"要不要显示这张卡片",
       把整个对象当 prop 传下去), 内容渲染者是 TransferHandoff。
       ⇒ 「不许有死按钮」「必须用 slaText」这类**内容级**性质只对后者成立;
       对宿主要求它们 ⇒ 假红。
    """

    name: str
    check: Callable[[str], list[str]]
    scope: re.Pattern[str] | None = None

    def applies_to(self, src: str) -> bool:
        if self.scope is None:
            return True
        return bool(self.scope.search(src))


@dataclass(frozen=True)
class Family:
    """一个「同一份数据」族。

    · anchor  —— 推导渲染点用的**超集**匹配 (宁可多, 不可少)
    · exclude —— 从超集里剔掉的**别的族** (同名不同源)
    · declared —— **手写**的渲染点清单 (用于与推导结果双向对账)
    · properties —— 该族每个渲染点都必须满足的性质
    """

    name: str
    anchor: re.Pattern[str]
    declared: tuple[str, ...]
    properties: tuple[Property, ...] = ()
    exclude: tuple[re.Pattern[str], ...] = ()
    note: str = ""
    #: 推导结果**至少**要有几个渲染点 —— 用来防「推导规则失效 ⇒ 清单变空」。
    #: ⭐ 单渲染点的族(比如只有观测页用那个快照常量)填 1;
    #:   概念上就是多渲染点的族填 2 ⇒ 推导结果掉到 1 个时立刻红。
    min_render_points: int = 1


def inline_lookup_property(
    field_name: str,
    labels: str,
    *,
    also: tuple[str, ...] = (),
) -> Property:
    """性质: 渲染了 ``field_name`` 的地方必须**内联查** ``labels`` 标签表。

    ⭐ 判据形态 (为什么这么判):
      1. 该文件里必须出现 ``field_name`` —— 否则它不消费这个字段, 不适用;
      2. 必须存在**一处** ``labels[...]`` 查表, 且**查表内容里含该字段**
         —— 只"import 了标签表"不算(那正是 8-O 判据太弱的老毛病);
      3. 查表内容含该字段 ⇒ 说明**这一处查的就是这个字段**, 而不是
         查了别的字段顺带 import 了表。

    ⚠️ 为什么不判「不得出现裸字段」: 项目公认的写法是
       ``STATUS_LABELS[ev.to_status as TaskStatus] ?? ev.to_status``
       —— 回落成原始值是**允许**的(那至少是真的), 所以裸字段本身不是违规,
       「没查表就插值进渲染文本」才是。
    """
    field_re = re.compile(rf"\b{re.escape(field_name)}\b")
    label_re = re.compile(rf"\b{re.escape(labels)}\b")
    also_res = tuple(re.compile(rf"\b{re.escape(a)}\b") for a in also)

    def check(src: str) -> list[str]:
        if not field_re.search(src):
            return []
        if not label_re.search(src):
            return [f"渲染了 {field_name} 但完全没用 {labels} 标签表"]
        spans = lookup_spans(src, labels)
        covered = any(field_re.search(expr) for expr in spans)
        if not covered and also_res:
            covered = any(any(r.search(expr) for r in also_res) for expr in spans)
        if covered:
            return []
        return [
            f"{labels}[...] 的查表内容里没有 {field_name} —— "
            f"渲染这一处时没有走标签表(现有查表: {spans[:2]})"
        ]

    return Property(name=f"{field_name} 必须经 {labels} 内联查表", check=check)


def hardcoded_property(pattern: re.Pattern[str], what: str) -> Property:
    """性质: 源码里不许出现某类**写死的值**。"""

    def check(src: str) -> list[str]:
        hits = sorted({m.group(0) for m in pattern.finditer(src)})
        if not hits:
            return []
        return [f"出现了写死的{what}: {hits[:4]}"]

    return Property(name=f"不许写死{what}", check=check)


def requires_field(
    field: str, *, why: str = "", scope: re.Pattern[str] | None = None
) -> Property:
    """性质: 该渲染点**必须用到** ``field`` 这个真相源。

    ⭐ 与 inline_lookup_property 的区别: 这里只要求"提到它",
      适合那种**没有查表形式**的真相源 (例如 stats.window_days 直接是个数值字段)。

    ⚠️⚠️ **只能用在"字段名"上, 不能用在"标签表名"上** (2026-10-31 批次 8-Q 自查):
      本判据只问"这个标识符在文件里出现过吗" ⇒ 而**import 行**就足以满足它
      ⇒ 拿它去要求"必须用 RISK_LABELS 查表"是**恒真**的(空判据):
      把那一列的查表整个删掉, import 还在 ⇒ 判据照样通过。
      ⇒ 「必须查表」要用 requires_lookup_property (它要求存在**真的** `LABELS[...]` 表达式)。
    """

    def check(src: str) -> list[str]:
        if re.search(rf"\b{re.escape(field)}\b", src):
            return []
        return [f"没有用 {field} 这个真相源字段{why}"]

    return Property(name=f"必须用 {field}", check=check, scope=scope)


def requires_lookup_property(labels: str, *, why: str = "") -> Property:
    """性质: 该渲染点必须存在**真的** ``labels[...]`` 查表表达式。

    ⭐⭐ 为什么不能只要求"标识符出现过"(requires_field 的老毛病):
      ``import { RISK_LABELS } from '...'`` 这一行就足以满足"出现过"
      ⇒ 判据恒真 ⇒ 把 ``RISK_LABELS[v]?.text ?? v`` 整个删掉也照样通过。
      ⇒ 这里要求存在 `labels[` 开头的**表达式**(用 lookup_spans 抽),
      import 行不满足 ⇒ 判据咬得住。
    """

    def check(src: str) -> list[str]:
        spans = lookup_spans(src, labels)
        if spans:
            return []
        return [f"没有 {labels}[...] 查表表达式{why}"]

    return Property(name=f"必须用 {labels} 查表", check=check)


def paired_field_property(raw: str, better: str) -> Property:
    """性质: 提到了 ``raw`` 就必须用 ``better`` 这个更好的版本。

    ⭐ 条件式: 不碰 ``raw`` 的渲染点(例如只显示个数的徽标)不适用本条。
    ⭐ 为什么只是"提到": 界面上允许**回落**成 ``raw``
      (那至少是真的) ⇒ 违规的是"**根本不用更好的那个**", 不是"回落"。
    """

    def check(src: str) -> list[str]:
        if not re.search(rf"\b{re.escape(raw)}\b", src):
            return []
        if re.search(rf"\b{re.escape(better)}\b", src):
            return []
        return [f"提到了 {raw} 却没有用 {better} —— 界面上会把原始标识当人话展示"]

    return Property(name=f"{raw} 必须配 {better}", check=check)


def interpolated_raw_property(field: str, better: str) -> Property:
    """性质: 把 ``field`` **插值进渲染文本**的地方, 必须同时用到 ``better``。

    ⭐ 只认**模板字符串插值** (``${...}``) —— 那是"真的会显示出来"的形式;
      JSX 表达式里作为 ``key``/``data-*`` 用的字段不是给人看的, 不算。
    """

    def check(src: str) -> list[str]:
        hits: set[str] = set()
        for m in re.finditer(r"\$\{([^{}]*)\}", src):
            if re.search(rf"\b{re.escape(field)}\b", m.group(1)):
                hits.add(" ".join(m.group(1).split()))
        if not hits:
            return []
        if re.search(rf"\b{re.escape(better)}\b", src):
            return []
        return [
            f"把 {field} 插值进了渲染文本 {sorted(hits)[:3]}, 却没有用 {better} —— "
            f"界面上会显示内部标识"
        ]

    return Property(name=f"{field} 不得插值进渲染文本", check=check)


# ============================================================
# JS 结构扫描 (从 8-P 的 test_promise_honesty.py 搬来 —— 规则只写一处)
# ============================================================

def jsx_opening_tags(src: str, tag: str) -> list[str]:
    """抽出 JSX 里所有 ``<tag ...>`` 开标签的**标签体**。

    ⚠️ 为什么不能用 ``<tag[^>]*>``: 属性值里可能带 ``>``
    (如 ``icon={<PhoneOutlined />}``) ⇒ 朴素正则会在属性中间截断,
    于是"按钮有没有 onClick"判成"半个标签里有没有" ⇒ 假红/假绿都可能出现。

    ⇒ 做法: 从 ``<tag`` 起扫描, 跟踪花括号深度, 在深度回到 0 时遇到的
    第一个 ``>`` 才是开标签的结束。
    """
    out: list[str] = []
    needle = "<" + tag
    i = 0
    while True:
        j = src.find(needle, i)
        if j < 0:
            break
        after = j + len(needle)
        if after < len(src) and (src[after].isalnum() or src[after] == "_"):
            i = after
            continue
        depth = 0
        k = after
        end = -1
        while k < len(src):
            ch = src[k]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            elif ch == ">" and depth == 0:
                end = k
                break
            k += 1
        if end < 0:
            break
        out.append(src[after:end])
        i = end
    return out


def extract_js_block(src: str, start_marker: str) -> str:
    """从 ``start_marker`` 起抽出到**配对的收尾**为止的源码块。

    配对按花括号/方括号深度算 ⇒ 不依赖"下一行是什么"。

    ⭐⭐ 2026-10-31 批次 8-S 修: **同时认 `{` 与 `[`**。
      旧实现只找 `{` ⇒ 抽到的是**数组常量**(`const GUARD_SNAPSHOT = [`)时,
      配对起点会落到**后面某个对象字面量**的 `{` 上 ⇒ 抽出来的"块"
      越过了整个数组, 一路吃到后面某个函数的体 ⇒
      **守卫实际守的范围比它自己以为的大**(实测: `observability_snapshot`
      那条"快照里不许有会腐化的实测数"曾把面板渲染函数一起扫进去)。
      ⇒ 现在取**最早出现**的 `{` 或 `[`, 按它自己的配对符收尾。
    """
    i = src.find(start_marker)
    if i < 0:
        return ""
    cands = [x for x in (src.find("{", i), src.find("[", i)) if x >= 0]
    if not cands:
        return ""
    j = min(cands)
    opener = src[j]
    closer = "}" if opener == "{" else "]"
    depth = 0
    k = j
    while k < len(src):
        if src[k] == opener:
            depth += 1
        elif src[k] == closer:
            depth -= 1
            if depth == 0:
                return src[i : k + 1]
        k += 1
    return src[i:]


# ============================================================
# 更多性质构造器
# ============================================================

def no_dead_button_property(
    tag: str = "Button", *, scope: re.Pattern[str] | None = None
) -> Property:
    """性质: 不许有**死按钮**(既无 ``onClick`` 也无 ``href``)。

    死按钮是"界面许诺了做不到的事"的最小单位: 用户点了, 什么都不会发生。
    """

    def check(src: str) -> list[str]:
        dead = []
        for body in jsx_opening_tags(src, tag):
            if not re.search(r"\b(onClick|href)\s*=", body):
                dead.append(" ".join(body.split())[:120])
        if not dead:
            return []
        return [f"有死按钮(既无 onClick 也无 href): {dead}"]

    return Property(name=f"不许有死按钮(<{tag}>)", check=check, scope=scope)


def no_token_property(tokens: tuple[str, ...], what: str) -> Property:
    """性质: 源码里不许再出现某些 token(如已删掉的实现痕迹)。"""

    def check(src: str) -> list[str]:
        hits = [t for t in tokens if t in src]
        if not hits:
            return []
        return [f"还留着{what}的实现痕迹: {hits}"]

    return Property(name=f"不许留 {what} 的实现痕迹", check=check)


def requires_text_property(text: str, why: str) -> Property:
    """性质: 必须出现某段**如实说明**的文字。

    ⭐ 正向断言: 只保证"没有假话"不保证"说了实话" ——
      一个什么都不写的界面同样满足负向断言。
    """

    def check(src: str) -> list[str]:
        if text in src:
            return []
        return [f"没有如实说明「{text}」{why}"]

    return Property(name=f"必须如实说明「{text}」", check=check)


def snapshot_no_rotting_score_property(markers: tuple[str, ...]) -> Property:
    """性质: 快照常量里不许有**会腐化的实测数**。

    "会腐化" = 数字本身不随代码变 ⇒ 面板会拿过期成绩当现状展示。
    允许的只有两类: **真值**(如用例总数)与**门槛**(写成 ≥95%)。
    """
    words_score = ("passed", "skipped")
    words_metric = ("准确率", "覆盖率", "脱敏率")

    def check(src: str) -> list[str]:
        blocks = [extract_js_block(src, m) for m in markers]
        snapshot = "\n".join(b for b in blocks if b)
        if not snapshot:
            return [f"没抽出快照常量 {list(markers)} ⇒ 守卫锚点漂移(快照改名/搬走了)"]
        out: list[str] = []
        for word in words_score:
            if word in snapshot:
                out.append(f"快照里出现了 {word!r} ⇒ 那是某一次 pytest 的**实测数**")
        for word in words_metric:
            if word in snapshot:
                out.append(f"快照里出现了 {word!r} ⇒ 那是某一轮的评测**成绩**")
        # ⭐ 裸百分比 = 成绩; 带 ≥ 的 = 门槛。必须区分。
        #   ⚠️ 不能用负向回顾查 (?<!≥): 那个写法在 "≥95%" 上会从 "5" 起步匹配
        #   ⇒ 门槛被误判成成绩(实测踩到)。改成"看匹配前面是不是 ≥"。
        for m in re.finditer(r"\d+(?:\.\d+)?\s*%", snapshot):
            if snapshot[: m.start()].rstrip().endswith("≥"):
                continue
            out.append(f"快照里出现了裸百分比 {m.group(0)} ⇒ 那是某一轮的成绩(门槛要写成 ≥95%)")
        return out

    return Property(name="快照里不许有会腐化的实测数", check=check)


# ============================================================
# 8-S: 快照「声明侧」⇄「推导侧」对账
# ============================================================
#
# ⭐⭐⭐ 2026-10-31 批次 8-S 的主题: **面板宣称的东西必须是真的**。
#   实测坐实三条活缺陷:
#     · 守卫报表点名了一个**根本不存在的守卫文件**
#       (`demoBadgeGuard.test.ts` —— 真身是 `.tsx`);
#     · 另一条 PASS 转述的是那个守卫**早已不守**的性质
#       (「右下角浮动消息面板存在性」vs 现在的「FAB / 通知抽屉 / 点通知不跳页」);
#     · 「用例总数」这个数字**没有任何守卫覆盖** ——
#       注释里那句「有 docs 守卫钉着」是**假的**
#       (那条 docs 守卫只钉 AGENTS.md / 架构文档 / 术语表, 不覆盖这一份)。
#
# ⇒ 这里的对账器只做一件事: **面板说的 vs 文件里真有的**。
#   判据打在**效果**上(那个文件在不在? 那句话是不是它真实的用例标题?),
#   而不是打在"面板长得像不像"上。
#
# ⚠️ 与 `snapshot_no_rotting_score_property` 的分工:
#   那条守的是「快照里不许有**会腐化的实测数**」(负向, 只看字面)。
#   本节守的是「快照里写的**东西是真的**」(正向, 跨文件对账)。
#   ⇒ 两条**互补**, 不能互相顶替: 前者不保证数字对, 后者不保证没有旧成绩。


@dataclass(frozen=True)
class SnapshotClaims:
    """观测面板的**声明侧**: 面板里写了什么。"""

    #: 「用例总数」这个指标**宣称**的值 (字符串, 原样)。
    golden_total: str | None
    #: 每条 PASS 守卫的 (守卫文件名, 描述)。
    guards: tuple[tuple[str, str], ...]


def _normalize_claim(text: str) -> str:
    """归一化一段声明文本: 只留**字母数字与汉字**。

    ⭐ 为什么归一化: 面板里的描述是**摘录**, 允许改标点/加空格/去 Markdown
      强调标记 (`**`)。但"它到底是不是那条用例标题"不能靠肉眼 ⇒
      两侧都归一化再判子串。
    ⭐ Python 3 的 str 模式下 `\\w` 是 **Unicode 感知**的 ⇒ 汉字算 `\\w`
      (category Lo), 不会被误删。
    """
    return re.sub(r"[^\w]", "", text, flags=re.UNICODE)


#: `it(...)` / `test(...)` 的**字面量**标题。
#:
#: ⚠ 只收**字面量** (单/双引号), 不收:
#:   · `it.each(DEMO_PAGES)('%s 使用 DemoBadge', ...)` —— 参数化模板,
#:     `%s` 不是任何一条真实用例的标题;
#:   · `` it(`--${t} 在 --${s.name}(${s.hex}) 上 ≥ 4.5:1`) `` —— 模板字符串,
#:     同样不是字面标题。
#: ⇒ 「描述落在某条真实用例标题里」只在**字面量**上成立。
#:
#: ⚠⚠️ 单/双引号必须**分两条**写, 不能合成一个 `(['\"])` + 公共字符类:
#:   字符类里若同时排除两种引号, 则**单引号字符串里含 `"`** 就永远匹配不上
#:   (实测踩到: `it('tokens.css **没有** [data-theme="dark"] 覆盖块', ...)`
#:   —— 那条真实标题被漏掉 ⇒ 判据把一条**真实**描述判成腐化)。
_GUARD_TITLE_RE = re.compile(
    r"""\b(?:it|test)(?:\.(?:only|skip|todo))?\s*\(\s*"""
    r"""(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")"""
)


def frontend_guard_titles(src: str) -> list[str]:
    """这个守卫文件里**真实存在**的用例标题 (``it`` / ``test`` 的第一个参数)。"""
    out: list[str] = []
    for m in _GUARD_TITLE_RE.finditer(strip_js_comments(src)):
        out.append(m.group(1) if m.group(1) is not None else m.group(2))
    return out


def js_string_literals(block: str) -> list[str]:
    """块里所有**单/双引号字面量** (不含反引号模板)。"""
    out: list[str] = []
    for m in re.finditer(r"'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"", block):
        out.append(m.group(1) if m.group(1) is not None else m.group(2))
    return out


def observability_snapshot_claims(src: str) -> SnapshotClaims:
    """抽出观测面板的**声明侧**。

    ⚠ 抽不出来 (常量改名/搬走) ⇒ 返回空 ⇒ 判据会报「锚点漂移」,
      而不是**静默通过** —— 这是 8-Q「锚点漂移是静默失效」那条的直接对策。
    """
    golden_block = extract_js_block(src, "const GOLDEN_SNAPSHOT")
    guard_block = extract_js_block(src, "const GUARD_SNAPSHOT")

    golden_total: str | None = None
    if golden_block:
        m = re.search(
            r"label:\s*['\"]用例总数['\"][^}]*?value:\s*['\"]([^'\"]*)['\"]",
            golden_block,
        )
        if m:
            golden_total = m.group(1)

    guards: list[tuple[str, str]] = []
    for raw in js_string_literals(guard_block):
        m = re.match(r"^PASS\s+(\S+\.test\.tsx?)\s+(.+)$", raw)
        if m:
            guards.append((m.group(1), m.group(2)))

    return SnapshotClaims(golden_total=golden_total, guards=tuple(guards))


def resolve_guard_titles(files: Iterable[str]) -> dict[str, list[str]]:
    """守卫文件名 → 该文件里的真实用例标题。

    ⚠ **文件不存在 ⇒ 该文件不在结果里** (而不是"标题列表为空") ——
      这两种是**不同的缺陷**, 判据必须能分开说。
    """
    out: dict[str, list[str]] = {}
    for name in files:
        path = FRONTEND_TESTS / name
        if path.is_file():
            out[name] = frontend_guard_titles(path.read_text(encoding="utf-8"))
    return out


#: 描述归一化后的**最短长度** —— 低于它就不算"对得上"。
#:
#: ⭐ 为什么要有这个下限: 判据是「描述 ⊆ 某条真实用例标题」。
#:   一句短到极点的描述 (比如「渲染」) 能落进**任何**标题 ⇒ 判据静默失明。
#:   ⇒ 太短 ⇒ 报违规, 要求写得更具体。
#:   (本批 9 条真实描述归一化后最短 17 字, 下限 8 留足余量。)
MIN_CLAIM_LEN = 8

#: 违规的**种类** —— 让用例能按"红因"分流, 而不是只拿到一坨字符串。
#:
#: ⭐ 为什么要有 kind: 一条"总"断言红了, 你不知道是**数字**错了还是
#:   **文件名**错了还是**描述**腐化了 ⇒ 那条断言本身就没有诊断力。
#:   (8-O 那条纪律: 红了先分诊。分诊的前提是判据给得出红因。)
CLAIM_KINDS = (
    "golden_total",  # 「用例总数」与金标集真值不一致
    "guard_missing",  # 点名的守卫文件不存在
    "guard_desc",  # 描述对不上该文件里任何一条真实用例标题
    "anchor_drift",  # 快照常量改名/搬走 ⇒ 抽不出来 (静默失效的前兆)
    "claim_too_short",  # 描述太短 ⇒ 落进任何标题都不算"对得上"
)


@dataclass(frozen=True)
class ClaimViolation:
    """一条违规: **种类** + **人话**。"""

    kind: str
    message: str


def snapshot_claim_violations(
    claims: SnapshotClaims,
    *,
    golden_total: int | None = None,
    guard_titles: dict[str, list[str]] | None = None,
) -> list[ClaimViolation]:
    """对账: 面板**宣称**的 vs 文件里**真有**的。返回违规列表 (空 = 全部属实)。

    ⭐ `golden_total` / `guard_titles` 传 ``None`` = **该维度不检查**
      (⇒ 不是"检查后为空")。分开是因为三种红因要能分开点名。
    """
    out: list[ClaimViolation] = []

    if golden_total is not None:
        if claims.golden_total is None:
            out.append(
                ClaimViolation(
                    "anchor_drift",
                    "面板上找不到「用例总数」这个指标 ⇒ 快照常量改名/搬走了(锚点漂移), "
                    "不是'没有这个数'",
                )
            )
        elif claims.golden_total.strip() != str(golden_total):
            out.append(
                ClaimViolation(
                    "golden_total",
                    f"面板宣称用例总数 = {claims.golden_total!r}, 而金标集真值是 "
                    f"{golden_total} ⇒ 面板在拿过期数字当现状",
                )
            )

    if guard_titles is None:
        return out

    if not claims.guards:
        out.append(
            ClaimViolation(
                "anchor_drift",
                "面板上一条 PASS 守卫都抽不出来 ⇒ 守卫报表常量改名/搬走了(锚点漂移)",
            )
        )
        return out

    for fname, desc in claims.guards:
        if fname not in guard_titles:
            out.append(
                ClaimViolation(
                    "guard_missing",
                    f"面板点名的守卫文件 {fname!r} 不存在 ⇒ 面板展示的是一个不存在的守卫",
                )
            )
            continue
        nd = _normalize_claim(desc)
        if len(nd) < MIN_CLAIM_LEN:
            out.append(
                ClaimViolation(
                    "claim_too_short",
                    f"{fname}: 描述 {desc!r} 归一化后只有 {len(nd)} 字 "
                    f"(< {MIN_CLAIM_LEN}) ⇒ 短到能落进任何标题, 不算'对得上'",
                )
            )
            continue
        if not any(nd in _normalize_claim(t) for t in guard_titles[fname]):
            out.append(
                ClaimViolation(
                    "guard_desc",
                    f"{fname}: 面板转述的 {desc!r} 在该文件里找不到对应的真实用例标题 ⇒ "
                    "描述已腐化(它说的不是那个守卫现在守的东西)",
                )
            )
    return out


# ============================================================
# 族定义 (唯一一份)
# ============================================================

#: 权限码的"域"白名单 —— 取自后端权限目录的域前缀, 避免把普通字符串误判成权限码。
#: ⭐ `workflow` 是自定义工作流模式新增的域（`workflow:manage`）。
#:   ⚠️ 域白名单**必须**跟着后端权限目录一起长 —— 否则新权限码在前端
#:   根本扫不到 ⇒ "新增能力门控点必须登记"这条纪律对新域**失效**。
PERMISSION_CODE_RE = re.compile(
    r"""['"](?P<code>(?:doc|user|role|team|audit|task|action|workflow):[a-z:]+)['"]"""
)


def store_reader_names(
    store_rel: str,
    field_re: str,
    root: Path | None = None,
) -> set[str]:
    """store 里凡是**读该族数据**的导出纯函数名。

    ⚠️⭐ 2026-10-30 批次 8-P: 这条推导是**被一次清单漂移逼出来的** ——
      `MessageDock` 改读 `useWorkforceStore(pendingApprovalCount)`(纯函数,
      带口径校验)之后, 旧正则 `s.approvals|store.approvals|approvalsTotal`
      **再也扫不到它** ⇒ 它被清单判成「已不消费」⇒ 渲染点清单**漂移**了。

    ⇒ 所以"读审批数据的写法"不能只靠**字面量**认, 得把 store 导出的
      纯函数名**推导**出来一并纳入 ⇒ 新增一种读法时清单自动跟着走。

    ⭐⭐⭐ 2026-10-31 批次 8-T: 函数体的截取边界必须停在**下一个顶层导出**处,
      不能只找 `export function ` ——
      store 的下一个顶层导出通常是 `export const useWorkforceStore = create(...)`
      (不是 function) ⇒ 旧写法的 `find("export function ")` 返回 -1
      ⇒ body 退化成「往后 1500 个字符」⇒ **扫进了整个 store 的初始状态**
      (`approvals: []` / `approvalsTotal: 0` / `approvalsScope: null`)
      ⇒ 一个**读任务作用域**的纯函数 (`isAllTasksScope`) 被误判成
      「读审批数据的纯函数」⇒ 任何 import 它的视图都成了"审批渲染点"
      ⇒ 渲染点清单**漂移**(推导多出 `OrchestrationPage.tsx`),
      且它不满足族性质「task_id 必须配 task_title」⇒ 两条守卫当场红。
      ⇒ 症状与"产品引入了新的审批渲染点"完全一样, 但真因在**规则**这边
      ⇒ 按纪律**改判据、不改产品**。

    ⚠️ `root` 参数只为**反向自检**存在(喂一个合成的 store 文件),
      默认行为(= 真 store)不许变。
    """
    base = root if root is not None else FRONTEND_SRC
    src = (base / store_rel).read_text(encoding="utf-8")
    names: set[str] = set()
    # ⭐ 下一个**顶层导出**(函数 / 常量 / 变量 / 类 / 类型都算) —— 只有这一种边界
    #   才既不漏掉别的函数、又不把 store 的初始状态扫进来。
    _NEXT_TOP_EXPORT = re.compile(r"^export\s+(?:function|const|let|var|class|type)\b", re.M)
    for m in re.finditer(r"export function (\w+)\(", src):
        nxt = _NEXT_TOP_EXPORT.search(src, m.end())
        body = src[m.end() : nxt.start() if nxt else m.end() + 1500]
        if re.search(field_re, body):
            names.add(m.group(1))
    return names


def permission_code_files() -> dict[str, set[str]]:
    """扫描 frontend/src, 返回 {相对路径: {权限码, ...}}。

    ⭐ 这是「能力门控点」的**推导**侧: 任何文件里出现权限码 ⇒ 它就在做
    能力判断 ⇒ 必须登记进 GATE_FILES (否则"改错了也没人红")。
    """
    found: dict[str, set[str]] = {}
    for path in FRONTEND_SRC.rglob("*"):
        if path.suffix not in (".ts", ".tsx"):
            continue
        src = strip_js_comments(path.read_text(encoding="utf-8"))
        codes = {m.group("code") for m in PERMISSION_CODE_RE.finditer(src)}
        if codes:
            rel = path.relative_to(FRONTEND_SRC).as_posix()
            found[rel] = codes
    return found


#: 「能力门控点」清单 —— 声明侧(推导侧是 permission_code_files())。
#: ⭐ 作用是"漏了会红": 扫出来的权限码文件必须都在这里。
#:
#: ⭐⭐ 2026-10-31 批次 8-R: 新增 `components/EmployeeWorkspace.tsx` ——
#:   它在本批给「交办任务」加了 `task:create` 门控 ⇒ **它成了**一个门控点
#:   ⇒ 按 8-O 立的那条规矩("新增能力门控点必须登记")必须登记进来。
#:   (不是漏登记: 是这一批**新造出来**的门控点。)
GATE_FILES: dict[str, tuple[str, ...]] = {
    "permission": (
        "views.ts",
        "components/WorkforceView.tsx",
        "components/EmployeeWorkspace.tsx",
        # ⭐ 自定义工作流模式: 工作流面板用 `workflow:manage` 做写入门控
        #   ⇒ 它**成了**一个门控点 ⇒ 按 8-O 的规矩必须登记进来。
        "components/pages/WorkflowsPanel.tsx",
    ),
}


def permission_gate_guard_refs() -> dict[str, set[str]]:
    """每个**登记的门控点** → 哪些**守卫文件**在**代码里**点名了它。

    ⭐ 为什么要它 (2026-10-31 批次 8-R):
      `GATE_FILES` 是**声明侧**, `permission_code_files()` 是**推导侧** ——
      两者双向对账只保证「**没有漏登记**」, **保证不了**「登记了的那几个真的有人管」。
      ⇒ 这正是 8-Q 那条教训「**清单 ≠ 覆盖**」的同族:
        清单可以齐得很, 而**覆盖**是空的(登记了, 却没有任何守卫真的盯着它)。

    ⚠️ 这是**覆盖度信号**, 不是「证明有守卫」:
      它只说明"某个守卫文件提到了这个文件", **不**说明那里的断言真的有效
      ⇒ 它与效果级判据**互补**, 不能互相顶替。

    ⚠️ 只认**代码**里出现的路径字面量 (注释被剥掉) ——
      否则"在注释里写一句『这个文件由 xxx 守』"就能骗过它。

    ⭐⭐ **判据所在的文件自己不算覆盖** (即「不许断言自己」):
      凡是在代码里**调用了本函数**的文件一律排除 ——
      · `render_points.py` (本模块: 声明侧, 清单里写着名字不等于有人盯着它);
      · 调用本函数的那个用例文件 (它在评价别人, 不该顺带把自己算成覆盖)。
      ⇒ 排除是**推导出来的**(按调用点), 不是写死路径 ⇒ 判据搬家也不会漏。
    """
    out: dict[str, set[str]] = {rel: set() for rel in GATE_FILES["permission"]}
    # 后端守卫 (pytest): 路径字面量(全名或文件名)出现在**代码**里。
    for path in sorted(BACKEND_TESTS.rglob("*.py")):
        if not path.name.startswith("test_"):
            continue  # 只认真正的用例文件 (conftest / 工具模块不算)
        src = strip_py_comments(path.read_text(encoding="utf-8"))
        if "permission_gate_guard_refs" in src:
            continue  # ⭐ 判据自己(与调用方)不算覆盖
        rel_guard = path.relative_to(REPO_DIR).as_posix()
        for rel in out:
            base = rel.rsplit("/", 1)[-1]
            if rel in src or base in src:
                out[rel].add(rel_guard)
    # 前端守卫 (vitest): import 路径里带这个模块名。
    for path in sorted(FRONTEND_TESTS.rglob("*.ts*")):
        src = strip_js_comments(path.read_text(encoding="utf-8"))
        rel_guard = path.relative_to(REPO_DIR).as_posix()
        for rel in out:
            base = rel.rsplit("/", 1)[-1]
            stem = base.rsplit(".", 1)[0]
            # 只认**相对** import ('../src/...') —— 第三方包路径里的同名片段不算。
            hit = rel in src or base in src
            if not hit:
                hit = bool(re.search(rf"from\s+'\.[^']*{re.escape(stem)}'", src))
            if hit:
                out[rel].add(rel_guard)
    return out



#: store 导出的「读审批数据」的纯函数名 (推导 ⇒ 新增读法自动纳入锚)。
APPROVAL_READER_NAMES = store_reader_names(
    "stores/workforce.ts", r"\bapprovals(Total|Scope)?\b"
)
_APPROVAL_READER_NAMES = APPROVAL_READER_NAMES


def test_files_importing(component_rel: str) -> list[str]:
    """哪些测试文件真的 import 了这个组件(⇒ 真的渲染过它)。

    ⚠️ 这是**弱代理**: "被 import"只证明"这个组件被渲染过",
    **不**证明"它的每一处行为都被断言了"。
    ⇒ 它与族性质**互补**, 不能互相顶替:
      · 本函数 ⇒ 「这个渲染点有没有被任何测试碰过」(覆盖度信号)
      · 族性质 ⇒ 「这个渲染点有没有走该族的真相源」(效果信号)
    """
    name = component_rel.rsplit("/", 1)[-1].removesuffix(".tsx").removesuffix(".ts")
    out = []
    for path in FRONTEND_TESTS.rglob("*.ts*"):
        src = path.read_text(encoding="utf-8")
        if re.search(rf"import\s+\w+\s+from\s+'[^']*{name}'", src):
            out.append(path.relative_to(REPO_DIR).as_posix())
    return out



#: 审批单状态字面量 —— 与 TaskStatus 的取值**完全不同**, 因此可以区分。
_APPROVAL_STATUS_LITERAL = re.compile(r"['\"](pending|approved|rejected|expired)['\"]")

#: 动作状态字面量 (ACTION_LABELS 的键)。
_ACTION_STATUS_LITERAL = re.compile(r"['\"](EXECUTED|FAILED|REJECTED|SKIPPED)['\"]")

#: 写死的统计窗口 (数字 + 日)。
_HARDCODED_WINDOW = re.compile(r"\d+\s*日")


FAMILIES: dict[str, Family] = {
    # ---------------------------------------------------------
    "employees": Family(
        name="employees",
        min_render_points=2,
        note="workforce 名册 (GET /api/employees)。⚠️ 与 office 抽屉的 "
        "employees 是**两个不同的族**(不同端点/不同 store) ⇒ 用 exclude 分开。",
        anchor=re.compile(
            r"\b(?:s|state|store)\.employees\b|\bemployees\.find\b|"
            r"\buseWorkforceStore\b[\s\S]{0,120}?\bemployees\b"
        ),
        exclude=(re.compile(r"\buseOfficeStore\b"),),
        declared=(
            "App.tsx",
            "components/ChiefHome.tsx",
            "components/ChatWindow.tsx",
            "components/EmployeesRoster.tsx",
            "components/MessageDock.tsx",
            "components/NotificationDrawer.tsx",
            "components/WorkforceView.tsx",
            # ⭐ 自定义工作流模式: 工作流面板的「默认员工」列读的是**同一份名册**
            #   ⇒ 它是 employees 族的一个渲染点 ⇒ 必须登记（清单 ≠ 覆盖的教训）。
            "components/pages/WorkflowsPanel.tsx",
            "shell/ModuleRail.tsx",
            "shell/StationRailGroup.tsx",
        ),
        properties=(
            interpolated_raw_property("employee_id", "display_name"),
        ),
    ),
    # ---------------------------------------------------------
    "approvals": Family(
        name="approvals",
        min_render_points=2,
        note="审批待办 (GET /api/approvals)。判据含 store 导出的纯函数名 ⇒ "
        "新增一种读法时清单自动跟着走(8-P 逼出来的改法)。",
        anchor=re.compile(
            r"\b(?:s|state|store)\.approvals\b|\bapprovalsTotal\b|\bapprovalsScope\b|"
            + ("|".join(sorted(_APPROVAL_READER_NAMES)) if _APPROVAL_READER_NAMES else r"(?!x)x")
        ),
        declared=(
            "components/MessageDock.tsx",
            "components/NotificationDrawer.tsx",
            "components/WorkforceView.tsx",
        ),
        properties=(
            paired_field_property("requested_by", "requested_by_name"),
            paired_field_property("task_id", "task_title"),
            # ⚠️ **审批状态的中文化不在源码层判** —— 字段名 `status` 跨族重载
            #   (审批的 pending/approved/rejected/expired vs 任务的 PENDING/PLANNING…
            #   vs 员工的 busy/idle) ⇒ 词法层面分不出"这个 .status 是哪一族的"。
            #   (实测: MessageDock 里的 `e.status === 'busy'` 会让
            #    "该文件必须有 APPROVAL_LABELS 查表"判成假红。)
            #   ⇒ 这条性质由**效果层**守卫 (frontend/tests) 负责:
            #   真的渲染一张审批单, 断言界面上是中文而不是 pending。
        ),
    ),
    # ---------------------------------------------------------
    "selected_events": Family(
        name="selected_events",
        min_render_points=2,
        note="任务状态流转 (append-only 审计时间线)。",
        anchor=re.compile(r"\bselectedEvents\b"),
        declared=(
            "components/EmployeeWorkspace.tsx",
            "components/WorkforceView.tsx",
            "components/pages/OrchestrationPage.tsx",
        ),
        properties=(
            inline_lookup_property("from_status", "STATUS_LABELS"),
            inline_lookup_property("to_status", "STATUS_LABELS"),
            paired_field_property("actor", "actor_name"),
        ),
    ),
    # ---------------------------------------------------------
    "selected_actions": Family(
        name="selected_actions",
        min_render_points=2,
        note="动作账本 (task_actions)。8-Q **新族** —— 此前没有任何清单。",
        anchor=re.compile(r"\bselectedActions\b"),
        declared=(
            "components/EmployeeWorkspace.tsx",
            "components/WorkforceView.tsx",
            "components/pages/OrchestrationPage.tsx",
        ),
        properties=(
            # ⚠️ 这里必须用 **requires_lookup_property**(要求真的 `RISK_LABELS[...]`
            #   表达式), 不能用 requires_field —— 后者只要 import 行里有这个名字
            #   就恒真 ⇒ 删掉查表也照样通过(2026-10-31 批次 8-Q 自查发现)。
            requires_lookup_property("RISK_LABELS", why="(风险档那一列必须翻成中文)"),
            requires_lookup_property("ACTION_LABELS", why="(结局那一列必须翻成中文)"),
        ),
    ),
    # ---------------------------------------------------------
    "employee_stats": Family(
        name="employee_stats",
        min_render_points=2,
        note="员工统计 (EmployeeStats)。⚠️ 名册卡与办公室抽屉**端点不同**"
        "(/api/employees vs /api/office/{id})但**同源于** repo.employee_task_stats ⇒ "
        "算一族。锚用 done_7d/failed_7d —— 这两个字段名是本族**独占**的。",
        anchor=re.compile(r"\bdone_7d\b|\bfailed_7d\b"),
        declared=(
            "components/EmployeesRoster.tsx",
            "components/OfficeEmployeeDrawer.tsx",
        ),
        properties=(
            requires_field("window_days"),
            hardcoded_property(_HARDCODED_WINDOW, "统计窗口(数字+日)"),
        ),
    ),
    # ---------------------------------------------------------
    "tasks": Family(
        name="tasks",
        min_render_points=2,
        note="任务列表 (GET /api/tasks)。",
        anchor=re.compile(
            r"\b(?:s|state|store)\.tasks\b|\btasksTotal\b|\btasksActiveTotal\b|\btasksScope\b"
        ),
        declared=(
            "components/EmployeeWorkspace.tsx",
            "components/WorkforceView.tsx",
            "components/pages/OrchestrationPage.tsx",
        ),
    ),
    # ---------------------------------------------------------
    "documents": Family(
        name="documents",
        min_render_points=2,
        note="文档清单 (GET /api/documents)。8-Q 新族 —— 此前无任何清单。",
        anchor=re.compile(r"\b(?:s|state|store)\.documents\b|\buseDocumentsStore\b"),
        declared=(
            "App.tsx",
            "components/DocumentDetailPanel.tsx",
            "components/DocumentManager.tsx",
            "components/documentActions.ts",
            "shell/DocumentRailGroup.tsx",
        ),
        properties=(
            no_token_property(("PERM_GROUPS", "permGroup"), "假分组筛选"),
            hardcoded_property(re.compile(r"\d+\s*份"), "文档份数"),
        ),
    ),
    # ---------------------------------------------------------
    "transfer": Family(
        name="transfer",
        note="转人工这条数据 (SSE transfer 事件 → chat store.transfer)。",
        anchor=re.compile(
            r"\bslaText\b|\bTransferInfo\b|\b(?:s|state|store)\.transfer\b"
        ),
        declared=(
            # ⚠️ ChatWindow 是**宿主**: 它判断"要不要显示转交卡片", 把整个对象
            #   当 prop 传给 TransferHandoff ⇒ 它也消费这份数据, 也在清单里。
            #   (内容级性质对它不适用 —— 用 Property.scope 区分。)
            "components/ChatWindow.tsx",
            "components/TransferHandoff.tsx",
        ),
        properties=(
            # ⚠️ scope = 「访问了 transfer 的某个字段」⇒ 只有**内容渲染者**适用。
            #   ChatWindow 是**宿主**: 它只判断"要不要显示这张卡片",
            #   把整个对象当 prop 传下去 (`transfer={transfer}`) ⇒ 不碰字段。
            #   ⇒ 对宿主要求"必须用 slaText / 不许有死按钮" ⇒ 假红。
            requires_field("slaText", scope=re.compile(r"\btransfer\.\w")),
            no_dead_button_property("Button", scope=re.compile(r"\btransfer\.\w")),
        ),
    ),
    # ---------------------------------------------------------
    "observability_snapshot": Family(
        name="observability_snapshot",
        note="观测面板的**提交态快照**常量。",
        anchor=re.compile(r"\bGOLDEN_SNAPSHOT\b|\bGUARD_SNAPSHOT\b"),
        declared=("components/pages/ObservabilityPage.tsx",),
        properties=(
            snapshot_no_rotting_score_property(
                ("const GOLDEN_SNAPSHOT", "const GUARD_SNAPSHOT")
            ),
        ),
    ),
}


# ============================================================
# 推导
# ============================================================

def derived_consumers(family: Family) -> set[str]:
    """从源码**推导**该族的渲染点集合 (超集)。

    ⭐ 推导 = 「扫描范围内的文件里出现了该族的锚」。
    ⚠️ 词法推导天然有**假阳性**(如只读了 action、只 import 了类型) ——
    那是**可接受的**: 性质检查只在文件**真的渲染了该族字段**时才触发,
    而假阳性文件不渲染 ⇒ 不会假红。
    ⚠️ 但**假阳性里混着另一个族**(如 useOfficeStore 的 employees)就不可接受
    ⇒ 所以 Family 有 exclude。
    """
    out: set[str] = set()
    for rel in frontend_source_files():
        src = frontend_source(rel)
        if not family.anchor.search(src):
            continue
        if any(pat.search(src) for pat in family.exclude):
            continue
        out.add(rel)
    return out


def declared_consumers(family: Family) -> set[str]:
    return set(family.declared)


def violations(family: Family, rel: str) -> list[str]:
    """该渲染点违反了本族哪些性质。"""
    src = frontend_source(rel)
    out: list[str] = []
    for prop in family.properties:
        if not prop.applies_to(src):
            continue
        for msg in prop.check(src):
            out.append(f"[{prop.name}] {msg}")
    return out


def property_violations(prop: Property, src: str) -> list[str]:
    """单条性质在给定源码上的违规 (尊重 scope)。"""
    if not prop.applies_to(src):
        return []
    return prop.check(src)


# ============================================================
# 全部已登记的渲染点路径 (供元守卫对账)
# ============================================================

#: **单点断言**的目标组件路径 —— 也住在这里, 免得散落在各个测试文件里。
#: (这些是"这个组件必须写着这句话"这类断言的目标, 不是多渲染点族的清单。)
PATHS: dict[str, str] = {
    "document_manager": "components/DocumentManager.tsx",
    "transfer_handoff": "components/TransferHandoff.tsx",
    "observability_page": "components/pages/ObservabilityPage.tsx",
}


def declared_paths() -> set[str]:
    """所有族里登记过的渲染点路径 + 单点断言目标。"""
    out: set[str] = set(PATHS.values())
    for fam in FAMILIES.values():
        out.update(fam.declared)
    return out


#: 渲染点路径的字面量形态 (元守卫用它扫 backend/tests 里的散落硬编码)。
RENDER_POINT_PATH_RE = re.compile(
    r"['\"](?:components|shell)/[A-Za-z0-9_./-]+\.tsx?['\"]|['\"]App\.tsx['\"]"
)
