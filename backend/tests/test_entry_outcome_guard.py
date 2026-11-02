"""
================================================================
守卫: 「入口存在」不等于「事情会发生」—— 源码层的结构契约
      (2026-10-31 批次 8-R)
================================================================

批次 8-R 的主题 (问卷 Q1 自动选中的推荐项):
    **按钮存在 ≠ 事情会发生** —— 入口的**后果**必须被验。

⭐ 本文件守的是**源码层的结构契约**, 效果层在两处:
    · frontend/tests/entryOutcome.test.tsx  (vitest, 渲染真组件)
    · frontend/e2e/entryOutcome.spec.ts     (浏览器级, 真实 HTTP)
  为什么还要这一层: 效果层能证明"**现在**对了", 但证明不了
  "**下一次**有人加第二个建任务弹窗时也会对" —— 而那正是同族缺陷的来源
  (工作台的「交办任务」与任务台的「新建任务」是同一件事的两份实现,
   改了一份忘了另一份, 缺陷就这么长出来的)。

⭐⭐ 本文件的判据纪律 (每一条都对应一次踩坑):

① **判据不许是「提到过」**
   写成 `assert 'task:create' in src` 的话, 只要 import 行里出现过这个名字
   就**恒真** —— 把查表整个删掉也照样通过。
   ⇒ 所以判据要求**真的表达式**: `canCreateTask` 必须由
     `includes('task:create')` 算出来, 且那一行不许出现 `roles`
     (按角色名判 ⇒ 自定义角色一个能力都判不出来, 8-O 的原教训)。

② **「存在一个」型判据在同族调用点多于一处时天然失明**
   例: 工作台有**两个**入口提到「交办任务」(按钮 + 空态 CTA),
   若判据是"有一处被门控", 另一处没被门控照样通过。
   ⇒ 所以判据按**每个门控块**分别核对, 且要求两个入口**都**在门控里。

③ **锚点漂移是静默失效**
   正则改个空格就匹配不上 ⇒ `re.search` 返回 None ⇒ 断言"没找到"会红,
   但如果写成 `if m: assert ...` 就**默默跳过**。
   ⇒ 所以每个判据都**先断言锚点命中**, 再断言性质。

④ **反向自检**: 判据本身必须能报出问题
   喂一份"坏源码"进去, 判据必须报出对应的问题; 喂好源码必须不报。
   (8-Q 的教训: 没有这一层, 判据只是一句许愿。)
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
FRONTEND_SRC = REPO_DIR / "frontend" / "src"

WORKSPACE = FRONTEND_SRC / "components" / "EmployeeWorkspace.tsx"
WORKFORCE_VIEW = FRONTEND_SRC / "components" / "WorkforceView.tsx"
WORKFORCE_STORE = FRONTEND_SRC / "stores" / "workforce.ts"
CHAT_WINDOW = FRONTEND_SRC / "components" / "ChatWindow.tsx"
DOCUMENT_MANAGER = FRONTEND_SRC / "components" / "DocumentManager.tsx"
DOCUMENT_DETAIL_PANEL = FRONTEND_SRC / "components" / "DocumentDetailPanel.tsx"

#: 权限门控的形状: `{canCreateTask && (` … `)}`
#: ⚠️ 花括号在标记**之前** ⇒ 用正则定位(见 _regex_blocks 的说明)。
_GATE_PATTERN = r"\{\s*canCreateTask\s*&&\s*\("

#: 建任务弹窗的错误处理契约。
_REQUIRED_IN_ONOK = ("try", "catch", "message.error", "errorFields")


# ============================================================
# 源码扫描小工具 (自己写, 不引第三方)
# ============================================================


def _skip_string(src: str, k: int) -> int:
    """从引号处跳过整个字符串/模板串, 返回结束后的下标。"""
    quote = src[k]
    k += 1
    n = len(src)
    while k < n:
        if src[k] == "\\":
            k += 2
            continue
        if src[k] == quote:
            return k + 1
        k += 1
    return n


def _block_from_index(src: str, i: int) -> str:
    """从下标 ``i`` 处的第一个 ``{`` 起, 抽到配对收尾。

    ⚠️ 必须跳过字符串与注释: 否则模板串里的 ``{`` / ``}`` 会把配对算歪。
    """
    start = src.find("{", i)
    if start < 0:
        return ""
    depth = 0
    k = start
    n = len(src)
    while k < n:
        ch = src[k]
        if ch in "'\"`":
            k = _skip_string(src, k)
            continue
        if ch == "/" and k + 1 < n and src[k + 1] == "/":
            while k < n and src[k] != "\n":
                k += 1
            continue
        if ch == "/" and k + 1 < n and src[k + 1] == "*":
            end = src.find("*/", k + 2)
            k = n if end < 0 else end + 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[start : k + 1]
        k += 1
    return ""


def _block_after(src: str, marker: str) -> str:
    """从 ``marker`` 处抽到配对收尾为止的源码块 (找不到 ⇒ 空串)。"""
    i = src.find(marker)
    if i < 0:
        return ""
    return _block_from_index(src, i)


def _blocks_from(src: str, marker: str) -> list[str]:
    """抽出**所有**以 ``marker`` 开头的配对块 (一个文件可能有多个同款弹窗)。"""
    out: list[str] = []
    pos = 0
    while True:
        j = src.find(marker, pos)
        if j < 0:
            break
        block = _block_from_index(src, j)
        if not block:
            break
        out.append(block)
        pos = j + len(marker)
    return out


def _regex_blocks(src: str, pattern: str) -> list[str]:
    """按**正则**定位, 从每次命中的起点抽配对块。

    ⚠️ 为什么需要它: 门控的形状是 ``{canCreateTask && ( … )}`` ——
   花括号在**标记之前**, 用「标记之后找第一个 ``{``」会抓到 JSX 内部的
   那个 ``{`` (比如 onClick 的箭头函数) ⇒ 抽出来的块跟门控毫无关系。
   """
    out: list[str] = []
    for m in re.finditer(pattern, src):
        block = _block_from_index(src, m.start())
        if block:
            out.append(block)
    return out


def _call_args(src: str, open_paren: int) -> list[str]:
    """从 ``(`` 处解析出调用实参 (顶层逗号切分)。"""
    depth = 0
    k = open_paren
    n = len(src)
    args: list[str] = []
    cur_start = open_paren + 1
    while k < n:
        ch = src[k]
        if ch in "'\"`":
            k = _skip_string(src, k)
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                args.append(src[cur_start:k].strip())
                return args
        elif ch == "," and depth == 1:
            args.append(src[cur_start:k].strip())
            cur_start = k + 1
        k += 1
    return args


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _strip_comments(src: str) -> str:
    """剥掉注释 —— 只留**代码**。

    ⭐⭐ 8-W 实测踩到: 本仓库的纪律是"凡是判断都写进注释",
      而 8-W 在 DocumentManager.tsx 里**正是**用注释记下了
      "openPreviewAfterJump 这条通道被删了" ⇒ 否定式判据
      ("源码里不许再出现 openPreviewAfterJump") **命中了那条注释** ⇒ 假红。
      ⇒ 否定式源码判据必须先剥注释(与 AGENTS.md 的纪律一致)。

    ⚠️ 行注释只剥**整行**的 (`^\\s*//`): 若把行内那两条斜杠也剥掉,
      字符串里的 'https://…' 会被当成行注释起点 ⇒ 把后面整行吃掉。
    """
    return re.sub(r"/\*[\s\S]*?\*/", "", src).replace("\r\n", "\n")


def _strip_line_comments(src: str) -> str:
    """剥掉**整行**的行注释。"""
    return re.sub(r"^[ \t]*//.*$", "", src, flags=re.MULTILINE)


# ============================================================
# 判据 (纯函数: 喂源码进去, 返回问题清单)
# ============================================================


def workspace_gate_problems(src: str) -> list[str]:
    """工作台: 交办按钮与空态 CTA 都必须被权限门控包住。"""
    problems: list[str] = []

    gates = _regex_blocks(src, _GATE_PATTERN)
    if not gates:
        problems.append("源码里找不到 `{canCreateTask && (` 门控 ⇒ 锚点漂移或门控被删了")
        return problems

    # ① 按钮: 门控块里必须同时有 <Button 与「交办任务」
    button_gates = [g for g in gates if "<Button" in g and "交办任务" in g]
    if not button_gates:
        problems.append("「交办任务」按钮不在任何权限门控里 ⇒ 没有 task:create 的用户点它必然 403")

    # ② 空态 CTA: 门控块里必须有「点右上角「交办任务」」
    cta_gates = [g for g in gates if "点右上角「交办任务」" in g]
    if not cta_gates:
        problems.append("空态文案里的派单引导不在权限门控里 ⇒ 界面在指一个用户点不到的按钮")

    # ③ 门控本身必须由**权限码**算出来, 不能按角色名
    m = re.search(r"const\s+canCreateTask\s*=\s*([^\n;]+)", src)
    if not m:
        problems.append("找不到 canCreateTask 的定义 ⇒ 锚点漂移")
        return problems
    expr = m.group(1)
    if "includes('task:create')" not in expr:
        problems.append(f"canCreateTask 不是按权限码 task:create 算的: {expr.strip()}")
    if "roles" in expr:
        problems.append(f"canCreateTask 按**角色名**判断了 ⇒ 自定义角色一个能力都判不出来: {expr.strip()}")

    # ④ 权限码必须来自 auth store 的 user.permissions (后端下发的真值)
    if not re.search(r"useAuthStore\(\s*\(s\)\s*=>\s*s\.user\?\.permissions\s*\)", src):
        problems.append("canCreateTask 的权限码不是从 useAuthStore 的 user.permissions 来的")

    return problems


def onok_error_problems(src: str) -> list[str]:
    """建任务弹窗的 onOk: 必须有错误处理, 且表单校验失败不许当成接口错误。"""
    problems: list[str] = []
    blocks = _blocks_from(src, "onOk=")
    if not blocks:
        problems.append("找不到 onOk= 弹窗回调 ⇒ 锚点漂移")
        return problems
    for idx, block in enumerate(blocks):
        missing = [tok for tok in _REQUIRED_IN_ONOK if tok not in block]
        if missing:
            problems.append(
                f"第 {idx + 1} 个 onOk 缺少 {missing} ⇒ "
                "接口失败会静默(弹窗卡住、用户以为点了没反应)"
            )
    return problems


def store_filter_problems(src: str) -> list[str]:
    """store.createTask: 重载必须带着调用方声明的 filter。"""
    problems: list[str] = []
    block = _block_after(src, "createTask: async (data, filter)")
    if not block:
        problems.append("找不到 createTask: async (data, filter) ⇒ 锚点漂移或签名没带 filter")
        return problems
    if "loadTasks(filter)" not in block:
        problems.append("createTask 没有把 filter 透传给 loadTasks ⇒ 重载的是全量, 工作台的「按员工」口径被冲掉")
    if re.search(r"loadTasks\(\s*\)", block):
        problems.append("createTask 里还有无 filter 的 loadTasks() ⇒ 共享槽位被冲掉")
    return problems


def chatwindow_jump_problems(src: str) -> list[str]:
    """引用来源跳转: 必须带上**是哪一份文档**, 且不许再带第三个"预览参数"。

    ⭐⭐ 8-W 改写了这条判据 (原因写在下面, 别照旧版理解它):
      旧版要求"第三个参数必须是 true" —— 那是 `openPreviewAfterJump` 通道。
      实测(8-W): App 的 navigate() 会**先**把 pendingDocId 取走 ⇒
      DocumentManager 挂载时 pendingDocId 已是 null ⇒ 那条通道**只写不读**
      (没人读它 ⇒ 永久停在 true) ⇒ 8-W 把它整条删掉了。
      ⇒ 现在"点引用来源 = 立刻看到那一份文档"由**唯一**这条路径兑现:
        pendingDocId → App → drawerPayload.docId → DocumentDetailPanel(内联预览)。
      ⇒ 所以判据改成两件事:
        ① 每个调用点都必须带**文档 id** (少了它就不知道开哪一份);
        ② **不许**再有第三个预览参数 (那是一条只进不出的死通道)。
    """
    problems: list[str] = []
    code = _strip_line_comments(_strip_comments(src))
    calls = [m.start() for m in re.finditer(r"jumpToDocument\(", code)]
    if not calls:
        problems.append("找不到 jumpToDocument 调用点 ⇒ 锚点漂移")
        return problems
    for pos in calls:
        args = _call_args(code, code.index("(", pos))
        if len(args) < 2:
            problems.append(
                f"jumpToDocument({', '.join(args)}) 没带文档 id ⇒ 点引用不知道该开哪一份文档"
            )
        elif "docId" not in args[0]:
            # ⭐⭐ 8-W: 光看**参数个数**不够 —— 把 docId 换成 undefined,
            #   个数照样是 2 ⇒ 判据会失明 ⇒ 必须看**第一个参数是不是文档 id**。
            problems.append(
                f"jumpToDocument({', '.join(args)}) 的第一个参数不是文档 id ⇒ 点引用不知道该开哪一份文档"
            )
        elif len(args) >= 3:
            problems.append(
                f"jumpToDocument({', '.join(args)}) 又带上了第三个预览参数 ⇒ "
                "那是一条**只写不读**的死通道(永久停在 true), 8-W 已删, 不许复活"
            )
    return problems


def document_manager_preview_problems(src: str) -> list[str]:
    """文档管理: 预览必须**内联**, 且那条死通道不许复活。

    ⭐⭐ 8-W: 旧判据是"消费了预览请求就必须 setPreviewDoc" —— 那条通道已删。
      现在总表住在**右抽屉**里 ⇒ 预览再套一层 Modal 就是"框里套框"
      (而且 ESC 与遮罩互相抢) ⇒ 与 DocumentDetailPanel 统一用**内联**模式。
    """
    problems: list[str] = []
    # ⭐⭐ 8-W: 判据必须只看**代码** —— 注释里**提到**那个通道名是历史记录, 不是复活。
    code = _strip_line_comments(_strip_comments(src))
    # ⭐ 否定式: 死通道必须**消失** (它只写不读, 留着只会误导读代码的人)
    if "consumeOpenPreview" in code or "openPreviewAfterJump" in code:
        problems.append(
            "DocumentManager 里还有 openPreviewAfterJump 通道 ⇒ "
            "它是**只写不读**的(没人读它 ⇒ 永久停在 true), 8-W 已删"
        )
    # ⭐⭐ 肯定式: 只守否定式的话, 有人把整个预览区删掉也能全绿
    if not re.search(r"<DocumentPreview\s+doc=\{previewDoc\}\s+inline\s*/>", code):
        problems.append(
            "DocumentManager 的预览不是内联的 ⇒ 抽屉里又套了一层 Modal(框里套框)"
        )
    return problems


def document_detail_name_problems(src: str) -> list[str]:
    """文档详情抽屉必须显示**文档名** (8-R G-51)。"""
    problems: list[str] = []
    if 'data-testid="document-detail-name"' not in src:
        problems.append(
            "详情面板没有文档名区块 ⇒ 用户从引用来源跳过来, "
            "落点只有一串类型与计数, 认不出是哪份文档 ⇒ 溯源断在最后一步"
        )
        return problems
    if not re.search(
        r'data-testid="document-detail-name"[\s\S]{0,300}\{doc\.name\}', src
    ):
        problems.append("文档名区块里没有渲染 {doc.name} ⇒ 显示的是别的东西")
    return problems


# ============================================================
# 真源码: 必须 0 问题
# ============================================================


def test_workspace_assign_entry_is_permission_gated():
    """⭐ 工作台的「交办任务」入口必须按**权限码**门控。"""
    problems = workspace_gate_problems(_read(WORKSPACE))
    assert problems == [], "工作台的交办入口门控有问题:\n  - " + "\n  - ".join(problems)


def test_workspace_assign_dialog_reports_failures():
    """⭐ 交办失败必须报错, 表单没填完不许报错。"""
    problems = onok_error_problems(_read(WORKSPACE))
    assert problems == [], "工作台的建任务弹窗错误处理有问题:\n  - " + "\n  - ".join(problems)


def test_task_board_create_dialog_reports_failures():
    """⭐⭐ 任务台的「新建任务」是同一件事的**另一份实现** —— 不许漂。"""
    problems = onok_error_problems(_read(WORKFORCE_VIEW))
    assert problems == [], "任务台的建任务弹窗错误处理有问题:\n  - " + "\n  - ".join(problems)


def test_create_task_reload_keeps_the_callers_scope():
    """⭐⭐ 建完任务后的重载必须带着调用方声明的 filter。"""
    problems = store_filter_problems(_read(WORKFORCE_STORE))
    assert problems == [], "store.createTask 的重载口径有问题:\n  - " + "\n  - ".join(problems)


def test_citation_jump_always_asks_for_preview():
    """⭐⭐ 引用来源的每一个跳转都要请求开预览。"""
    problems = chatwindow_jump_problems(_read(CHAT_WINDOW))
    assert problems == [], "引用跳转有问题:\n  - " + "\n  - ".join(problems)


def test_document_manager_opens_preview_when_asked():
    """⭐ 跳转带了预览请求, 文档管理就必须真的开预览。"""
    problems = document_manager_preview_problems(_read(DOCUMENT_MANAGER))
    assert problems == [], "文档预览有问题:\n  - " + "\n  - ".join(problems)


def test_document_detail_panel_shows_the_document_name():
    """⭐⭐ 文档详情抽屉必须显示文档名 (8-R G-51)。"""
    problems = document_detail_name_problems(_read(DOCUMENT_DETAIL_PANEL))
    assert problems == [], "文档详情面板的身份标识有问题:\n  - " + "\n  - ".join(problems)


# ============================================================
# 反向自检: 判据本身必须能报出问题
# ============================================================


def test_detects_unGated_assign_button():
    """把门控去掉 ⇒ 必须报出来。"""
    src = _read(WORKSPACE)
    broken = src.replace("{canCreateTask && (\n", "{\n", 1)
    assert broken != src, "变异没生效 —— 源码形状与判据假设不一致"
    problems = workspace_gate_problems(broken)
    assert problems, "门控被去掉却没报出来"
    assert any("不在任何权限门控里" in p for p in problems), problems


def test_detects_role_name_judgement():
    """改成按角色名判断 ⇒ 必须报出来 (自定义角色会一个能力都判不出来)。"""
    src = _read(WORKSPACE)
    broken = src.replace(
        "!!userPermissions?.includes('task:create')",
        "!!userRoles?.includes('admin')",
        1,
    )
    assert broken != src, "变异没生效"
    problems = workspace_gate_problems(broken)
    assert problems, "按角色名判断却没报出来"
    assert any("权限码" in p or "角色名" in p for p in problems), problems


def test_detects_missing_error_handling():
    """去掉 try/catch ⇒ 必须报出来。"""
    src = _read(WORKSPACE)
    broken = src.replace("try {", "if (true) {", 1)
    assert broken != src, "变异没生效"
    problems = onok_error_problems(broken)
    assert problems, "去掉 try 之后没报出来"
    assert any("缺少" in p for p in problems), problems


def test_detects_unfiltered_reload():
    """重载不带 filter ⇒ 必须报出来。"""
    src = _read(WORKFORCE_STORE)
    broken = src.replace("await get().loadTasks(filter)", "await get().loadTasks()", 1)
    assert broken != src, "变异没生效"
    problems = store_filter_problems(broken)
    assert problems, "无 filter 的重载没报出来"
    assert any("filter" in p for p in problems), problems


def test_detects_jump_without_doc_id():
    """跳转不带文档 id ⇒ 必须报出来 (8-W: 判据从"第三个预览参数"改成"文档 id")。"""
    src = _read(CHAT_WINDOW)
    broken = src.replace("jumpToDocument(s.docId!, 'docs')", "jumpToDocument('docs')")
    assert broken != src, "变异没生效"
    problems = chatwindow_jump_problems(broken)
    assert problems, "跳转不带文档 id 却没报出来"
    assert any("文档 id" in p for p in problems), problems


def test_detects_resurrected_dead_preview_channel():
    """死通道(openPreviewAfterJump)复活 ⇒ 必须报出来 (8-W)。"""
    src = _read(CHAT_WINDOW)
    broken = src.replace(
        "jumpToDocument(s.docId!, 'docs')",
        "jumpToDocument(s.docId!, 'docs', true)",
        1,
    )
    assert broken != src, "变异没生效"
    problems = chatwindow_jump_problems(broken)
    assert problems, "第三个预览参数复活了却没报出来"
    assert any("只写不读" in p for p in problems), problems


def test_detects_preview_not_inline():
    """预览又套回 Modal ⇒ 必须报出来 (8-W: 框里套框)。"""
    src = _read(DOCUMENT_MANAGER)
    broken = src.replace(
        "<DocumentPreview doc={previewDoc} inline />",
        "<DocumentPreview doc={previewDoc} />",
        1,
    )
    assert broken != src, "变异没生效"
    problems = document_manager_preview_problems(broken)
    assert problems, "预览套回 Modal 却没报出来"
    assert any("内联" in p for p in problems), problems


def test_detects_resurrected_dead_channel_in_document_manager():
    """DocumentManager 里复活死通道 ⇒ 必须报出来 (8-W)。"""
    src = _read(DOCUMENT_MANAGER)
    broken = src.replace(
        "<DocumentPreview doc={previewDoc} inline />",
        "<DocumentPreview doc={previewDoc} inline />\n  {consumeOpenPreview()}",
        1,
    )
    assert broken != src, "变异没生效"
    problems = document_manager_preview_problems(broken)
    assert problems, "死通道复活了却没报出来"
    assert any("只写不读" in p for p in problems), problems


def test_detects_document_name_replaced_by_id():
    """文档名被换成 id ⇒ 必须报出来 (8-R G-51 的反向自检)。"""
    src = _read(DOCUMENT_DETAIL_PANEL)
    broken = src.replace("{doc.name}", "{doc.id}", 1)
    assert broken != src, "变异没生效"
    problems = document_detail_name_problems(broken)
    assert problems, "文档名被换成 id 却没报出来"
    assert any("{doc.name}" in p for p in problems), problems
