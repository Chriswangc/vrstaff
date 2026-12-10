"""
================================================================
test_e2e_hr_pack_acceptance.py — 接入验收守卫（规约 :437-443 的四条）
================================================================
级别: E2E (marker=e2e, **自带假 LLM** ⇒ 不依赖真模型、不花 token)

这份文件守的是规约里那四条**接入验收判据**（逐字抄录，:437-443）：

  1. 用最小 HR 包启动，在 Neo4j 未运行时启动成功；
  2. 通过 HTTP 接口验证：名册列出的正是包里声明的岗位；HR 文档问题的回答引用 HR 文档
     并带 HR 的条款；包里的脱敏向量在回答里被脱敏；转人工落到 HR 的受理组；
  3. 产品代码里对领域包声明的字面量零命中；
  4. HR 包由测试夹具在临时目录生成，不改任何产品文件。

⭐ 为什么自带一个假 LLM（而不是复用 `--offline-llm` 的那个）：
  判据 2 里有两条（"引用 HR 文档"、"转人工落到受理组"）**依赖模型确实调了工具**。
  真模型的工具选择不确定 ⇒ 断言会随机红 ⇒ 那不是守卫，是 flaky。
  ⇒ 这里**自己起一个假 LLM**（`scripts/dev/fake_llm_server.py`，确定性剧本）：
    · `knowledge_search` 无条件剧本 ⇒ 一定会检索 ⇒ sources 可断言；
    · 含 `ERR-E2E-TRANSFER` 的提问 ⇒ 一定会调 `transfer_to_human` ⇒ 受理组可断言。
  ⇒ 这条守卫在**真模型档与离线档下都确定性成立**，且不烧 token。

⭐ 包 id 用 `hr_acc` 而不是 `hr`：
  包 id 是**存储命名空间**的键 ⇒ 夹具包必须用一个**与任何现有包都不撞**的 id，
  否则判据 3 的「零命中」会**因为撞名**而红（那是**假红**，不是抓到了耦合）。
  ⚠️ 这条理由以前更硬：当时产品代码里**确实**有 `"hr"` 这个字面量
  （`app/tasks/queue.py` / `app/actions/resume.py` 的 `__main__` 演示块里的示例
  employee_id）⇒ 那时用 `hr` 当包 id 会让判据 3 一上来就红。
  ⇒ **切片 4 · 4-6 已把那几处清零**（产品代码现在实测 0 处包字面量），
  但「夹具包必须用不撞名的 id」这条纪律**不变**（撞名 = 假红 = 守卫没有意义）。

⚠️ 隔离：第二个后端进程用**自己的数据根 + 自己的包 + 自己的 BM25 索引路径**，
  路径/env/起进程的实现与默认包那个进程**共用** `tests_e2e/_isolated_server.py`
  ⇒ 两份不会漂，也不会写生产库。
================================================================
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
APP_DIR = BACKEND_ROOT / "app"

# ⚠️ `tests_e2e` 的模块导入要靠仓库根在 sys.path 上（pytest 的 rootdir 插入）
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from tests_e2e._isolated_server import (  # noqa: E402
    build_server_env,
    free_port,
    link_real_models,
    make_isolated_paths,
    spawn_server,
    stop_process_tree,
    wait_until_ready,
)
from tests_e2e._test_credentials import fake_admin_pwd, fake_jwt_secret, fake_llm_key  # noqa: E402

pytestmark = [pytest.mark.e2e]

# ============================================================
# 夹具包的声明（**全部**字面量都在这里，不散落在别处）
# ============================================================

#: 包 id（= 目录名，loader 强制两者一致）
PACK_ID = "hr_acc"

#: 岗位 id / 受理组 id / 岗位名 / 受理组名
EMPLOYEE_ID = "hr_acc_specialist"
EMPLOYEE_NAME = "验收人事专员"
GROUP_ID = "hr_acc_desk"
GROUP_NAME = "HR 验收服务台"

#: 常驻条款（合规层**确定性**补上 ⇒ 每条答案都带它）
ALWAYS_NOTICE = "本答复由 HR 验收知识库生成，仅供内部参考。"
#: 脱敏说明条款（脱敏发生后附上）
MASK_NOTICE = "本答复中的手机号已按 HR 隐私规则脱敏。"
#: 转人工文案（关键词兜底路径也会附上 ⇒ 模型无关）
HANDOFF_TEXT = "已为你转接 HR 验收服务台，请稍候。"

#: 脱敏向量（启动期自检 + 回答期断言都用它）
PHONE = "13800001111"
MASK = "***"

#: 文档里的独特标记（检索命中的判据）
DOC_MARKER = "HRPOLICYMARKER7391"
DOC_NAME = "leave_policy.md"

#: 假 LLM 的剧本口令（转人工）
TRANSFER_TOKEN = "ERR-E2E-TRANSFER"

#: 包清单（**故意写成裸 YAML 文本**：夹具包就是一份声明，不是产品代码）
PACK_YAML = """\
id: hr_acc
name: HR 验收包
description: 规约 :437-443 接入验收用的最小 HR 包（夹具生成，不进仓库）
persona: 你是 HR 验收助手，负责解答人事制度问题。
welcome:
  title: HR 验收助手
  description: 回答年假与考勤制度问题
  suggested_questions:
    - 年假有几天？
knowledge:
  docs: docs
safety:
  notices:
    - id: hr_acc_always
      text: "本答复由 HR 验收知识库生成，仅供内部参考。"
    - id: hr_acc_mask
      text: "本答复中的手机号已按 HR 隐私规则脱敏。"
  redaction:
    notice_id: hr_acc_mask
    rules:
      - name: phone
        pattern: '1[3-9]\\d{9}'
        mask: "***"
    must_mask:
      - "我的手机号是13800001111"
  transfer:
    handoff_text: "已为你转接 HR 验收服务台，请稍候。"
    hotline: "021-00000000"
    hours: "工作日 09:00-18:00"
    groups:
      - id: hr_acc_desk
        name: HR 验收服务台
employees:
  - id: hr_acc_specialist
    name: 验收人事专员
    title: HR 专员
    description: 解答人事制度问题
    duties:
      - 解答年假与考勤制度问题
    handoff_to:
      - chief
"""

#: 包内文档（内容里带独特标记 ⇒ 检索命中可断言）
#:
#: ⭐⭐ 为什么是**多篇**而不是一篇：
#:   BM25 的 IDF 口径（rank_bm25 的 BM25Okapi）是 `log(N-df+0.5) - log(df+0.5)`，
#:   语料只有 **1 篇**时所有词的 IDF 都是**负数** ⇒ `search()` 把 `score<=0`
#:   全过滤掉 ⇒ **只有一篇文档的包永远检索不到东西**（实测：sources 事件为空，
#:   而日志里那条降级说的是 vector 路 ⇒ 很容易误判成「检索链路没跑通」）。
#:   ⇒ 夹具包给 5 篇（仍是最小包：只有文档，没有图谱、没有 MCP），
#:     又能让 IDF 为正。
#:   ⇒ 每篇用**互不重叠的词**（年假/制度/规定 只出现在目标那一篇），
#:     保证提问里的词 df=1 ⇒ IDF 为正 ⇒ 必然命中。
DOCS: dict[str, str] = {
    DOC_NAME: (
        "# HR 年假制度（验收夹具）\n\n"
        "HRPOLICYMARKER7391\n\n"
        "员工每年享有 12 天带薪年假。年假申请需要提前 3 个工作日在人事系统提交。\n"
        "病假需要提供二级以上医院证明。\n"
    ),
    "attendance.md": (
        "# 考勤打卡（验收夹具）\n\n"
        "员工每日上下班各打卡一次；忘记打卡需当日提交补卡申请。\n"
        "外勤打卡由部门主管在移动端审批。\n"
    ),
    "payroll.md": (
        "# 薪资发放（验收夹具）\n\n"
        "薪资于每月 15 日发放到本人银行账户；个税由公司代扣代缴。\n"
        "薪资条可在人事系统自助下载。\n"
    ),
    "insurance.md": (
        "# 社保缴纳（验收夹具）\n\n"
        "公司为员工缴纳养老、医疗、失业、工伤、生育保险。\n"
        "缴费基数每年 7 月按上一年度薪酬重算。\n"
    ),
    "onboarding.md": (
        "# 入职流程（验收夹具）\n\n"
        "入职当天需签署劳动合同、保密协议与设备领用单。\n"
        "设备由行政统一登记编号后发放。\n"
    ),
}


# ============================================================
# 夹具: 临时目录里的最小 HR 包
# ============================================================


@pytest.fixture(scope="module")
def hr_pack_dir(tmp_path_factory) -> Path:
    """⭐ 在**临时目录**里生成最小 HR 包（判据 4：不改任何产品文件）。"""
    root = tmp_path_factory.mktemp("hr_pack")
    pack_dir = root / PACK_ID
    (pack_dir / "docs").mkdir(parents=True)
    (pack_dir / "pack.yaml").write_text(PACK_YAML, encoding="utf-8")
    for doc_name, doc_text in DOCS.items():
        (pack_dir / "docs" / doc_name).write_text(doc_text, encoding="utf-8")
    return pack_dir


# ============================================================
# 夹具: 第二个后端进程（自带假 LLM）
# ============================================================


@pytest.fixture(scope="module")
def hr_backend(hr_pack_dir, tmp_path_factory):
    """起一个**用临时 HR 包**的后端进程（Neo4j 故意不可达 ⇒ 判据 1）。"""
    from scripts.dev.fake_llm_server import FakeLLMServer

    fake = FakeLLMServer().start()
    data_root = tmp_path_factory.mktemp("hr_backend")
    paths = make_isolated_paths(data_root, PACK_ID)
    link_real_models(paths["models_dir"])

    port = free_port()
    # ⚠️ 凭据**只取一次**：`_test_credentials` 的兜底是「一次性 UUID」
    #   ⇒ 调两次会拿到两个不同的值 ⇒ 子进程 seed 的密码与客户端登录用的密码对不上
    #   ⇒ 401（实测踩过）。
    admin_password = fake_admin_pwd()
    jwt_secret = fake_jwt_secret()
    env = build_server_env(
        paths,
        port,
        jwt_secret=jwt_secret,
        admin_password=admin_password,
        # ⭐⭐ 这个进程**必须占自己的库**（切片 5 踩到）:
        #   默认包那个 E2E 进程与它共用一个库 ⇒ 两边的 admin 种子密码不同 ⇒
        #   后 seed 的把密码改掉 ⇒ 先 seed 的那个进程登录 401
        #   （症状与"用户没建出来"一模一样, 但真因是**种子互相覆盖**）。
        db_suffix="_e2e_hr",
        reset_db=True,
        extra_env={
            # ⭐ 激活包 = 临时 HR 包（不是仓库里的 it_support）
            "VRSTAFF_DOMAIN_PACK": str(hr_pack_dir),
            # ⭐ Neo4j **故意不可达** ⇒ 判据 1「Neo4j 未运行时启动成功」
            "NEO4J_URI": "bolt://127.0.0.1:1",
            # 假 LLM（确定性剧本 ⇒ 工具一定会被调）
            "LLM_BASE_URL": fake.base_url,
            "LLM_API_KEY": fake_llm_key(),
            "LLM_MODEL": "fake-llm-hr-acceptance",
            "LLM_PROVIDER": "openai",
            "LLM_PROTOCOL": "openai",
            "LLM_THINKING": "off",
        },
    )
    log_path = data_root / "uvicorn_hr.log"
    proc = spawn_server(env, log_path, port)
    base_url = f"http://127.0.0.1:{port}"
    try:
        wait_until_ready(proc, base_url, log_path)
    except BaseException:
        stop_process_tree(proc)
        fake.stop()
        raise
    yield SimpleNamespace(
        base_url=base_url,
        log_path=log_path,
        proc=proc,
        fake=fake,
        pack_dir=hr_pack_dir,
        admin_password=admin_password,
    )
    stop_process_tree(proc)
    fake.stop()


@pytest.fixture(scope="module")
def hr_client(hr_backend):
    """HR 包那个进程的 admin 客户端（登录态）。"""
    resp = httpx.post(
        f"{hr_backend.base_url}/api/auth/login",
        json={"username": "admin", "password": hr_backend.admin_password},
        timeout=60.0,
    )
    resp.raise_for_status()
    token = resp.json()["access_token"]
    return httpx.Client(
        base_url=hr_backend.base_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=httpx.Timeout(connect=10.0, read=300.0, write=60.0, pool=60.0),
    )


# ============================================================
# 工具
# ============================================================


def _sse(client: httpx.Client, message: str, *, conversation_id: str) -> list[dict]:
    """发一轮对话，收完 SSE 事件。"""
    import json

    events: list[dict] = []
    with client.stream(
        "POST",
        "/api/chat",
        json={"message": message, "conversation_id": conversation_id},
        headers={"Accept": "text/event-stream"},
        timeout=httpx.Timeout(connect=10.0, read=300.0, write=60.0, pool=60.0),
    ) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            body = line[len("data:"):].strip()
            if not body:
                continue
            try:
                events.append(json.loads(body))
            except json.JSONDecodeError:
                events.append({"type": "_unparsed", "raw": body})
    return events


def _final_answer(events: list[dict]) -> str:
    """合规层之后的最终答案。

    ⚠️ 合规层改写过答案（脱敏/加条款）⇒ api/chat.py 发的是 `replace` 事件
    （整体替换）；没改写时是 `token` 增量的拼接。
    """
    replaced = [e for e in events if e.get("type") == "replace"]
    if replaced:
        return replaced[-1].get("content") or ""
    return "".join(e.get("content") or "" for e in events if e.get("type") == "token")


def _streamed_text(events: list[dict]) -> str:
    """合规层**之前**的模型原文（token 增量拼接）。"""
    return "".join(e.get("content") or "" for e in events if e.get("type") == "token")


def _sources(events: list[dict]) -> list[dict]:
    out: list[dict] = []
    for e in events:
        if e.get("type") == "sources":
            out.extend(e.get("sources") or [])
    return out


def _steps(events: list[dict]) -> list[dict]:
    return [e for e in events if e.get("type") == "step"]


# ============================================================
# 判据 1：Neo4j 未运行时启动成功
# ============================================================


class TestStartupWithoutNeo4j:
    """判据 1：用最小 HR 包启动，在 Neo4j 未运行时启动成功。"""

    def test_process_is_alive_and_serving(self, hr_backend):
        """进程活着 + HTTP 有响应（就绪判据：收到响应即算起来，200/503 都算）。"""
        assert hr_backend.proc.poll() is None, "HR 包那个后端进程已经退出"
        resp = httpx.get(f"{hr_backend.base_url}/api/health", timeout=30.0)
        assert resp.status_code in (200, 503), resp.text

    def test_startup_log_has_no_pack_error(self, hr_backend):
        """启动日志里**不许**有包加载/脱敏自检的错误（那些会让"起得来"变成假象）。"""
        log = Path(hr_backend.log_path).read_text(encoding="utf-8", errors="replace")
        for needle in ("PackLoadError", "脱敏自检失败", "Traceback (most recent call last)"):
            assert needle not in log, (
                f"启动日志里有 {needle!r} —— 进程起来了但包没真正加载:\n{log[-3000:]}"
            )

    def test_neo4j_is_really_unavailable(self, hr_backend):
        """⭐ 这条判据的前提本身要被钉住：Neo4j 真的连不上。

        不然「Neo4j 未运行时启动成功」会退化成「Neo4j 开着也启动成功」——
        那证明不了任何事（进程没起 ≠ 判据成立）。
        """
        resp = httpx.get(f"{hr_backend.base_url}/api/health", timeout=30.0)
        body = resp.json()
        neo4j = str((body.get("dependencies") or {}).get("neo4j") or body.get("neo4j") or "")
        assert "connected" not in neo4j, (
            f"Neo4j 居然连上了（{neo4j!r}）—— 本用例的前提（Neo4j 未运行）不成立"
        )


# ============================================================
# 判据 2：HTTP 接口验证
# ============================================================


class TestHttpAcceptance:
    """判据 2：名册 / 引用 / 条款 / 脱敏 / 转人工，全部走 HTTP。"""

    def test_roster_is_exactly_the_pack_employees(self, hr_client):
        """名册列出的**正是**包里声明的岗位（不多不少）。"""
        resp = hr_client.get("/api/employees")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        ids = {e["employee_id"] for e in body["employees"]}
        assert ids == {EMPLOYEE_ID}, f"名册与包声明对不上: {ids}"
        row = next(e for e in body["employees"] if e["employee_id"] == EMPLOYEE_ID)
        assert row["display_name"] == EMPLOYEE_NAME, row
        assert row["duties"], row

    def test_answer_cites_the_hr_document(self, hr_client):
        """HR 文档问题的回答**引用 HR 文档**（source 的 doc_id 带包前缀）。"""
        events = _sse(
            hr_client,
            f"请查阅 {DOC_MARKER} 里的年假制度是怎么规定的？",
            conversation_id="hr-acc-doc-1",
        )
        sources = _sources(events)
        assert sources, f"没有 sources 事件（事件类型: {[e.get('type') for e in events]}）"
        doc_ids = [str(s.get("doc_id") or "") for s in sources]
        assert any(d.startswith(f"pkg_{PACK_ID}_") for d in doc_ids), (
            f"sources 没有引用 HR 包的文档（doc_id: {doc_ids}）"
        )
        # ⭐ 更强的一条：**目标那篇**（年假制度）必须在里面
        #   （「引用了 HR 包的某篇文档」与「引用了问的那篇文档」是两回事）
        assert any("leave_policy" in d for d in doc_ids), (
            f"sources 里没有问的那篇年假制度文档（doc_id: {doc_ids}）"
        )

    def test_answer_carries_the_hr_always_notice(self, hr_client):
        """回答带 **HR 的条款**（合规层确定性补上 ⇒ 与模型无关）。"""
        events = _sse(
            hr_client,
            f"请查阅 {DOC_MARKER} 里的年假制度是怎么规定的？",
            conversation_id="hr-acc-notice-1",
        )
        answer = _final_answer(events)
        assert ALWAYS_NOTICE in answer, (
            f"回答里没有 HR 的常驻条款 —— 包声明的合规层没生效:\n{answer}"
        )

    def test_pack_phone_vector_is_masked_in_the_answer(self, hr_client):
        """⭐ 包里的脱敏向量在回答里**被脱敏**（原文不得残留）。"""
        events = _sse(
            hr_client,
            f"我的手机号是{PHONE}，请帮我登记一下",
            conversation_id="hr-acc-mask-1",
        )
        answer = _final_answer(events)
        assert PHONE not in answer, f"回答里残留了手机号原文:\n{answer}"
        raw = _streamed_text(events)
        if PHONE in raw:
            # 假 LLM 会回声用户原话 ⇒ 脱敏路径被真正走到
            assert MASK in answer, f"原文里有手机号但答案里没有掩码:\n{answer}"
        assert MASK_NOTICE in answer, f"脱敏后没有附上脱敏说明条款:\n{answer}"

    def test_transfer_lands_on_the_hr_group(self, hr_client):
        """⭐ 转人工落到 **HR 的受理组**（受理组来自包，不是产品代码写死）。"""
        events = _sse(
            hr_client,
            f"{TRANSFER_TOKEN} 我要投诉 HR 办理结果",
            conversation_id="hr-acc-transfer-1",
        )
        details = " ".join(str(s.get("detail") or "") for s in _steps(events))
        assert f"group={GROUP_ID}" in details, (
            f"转人工没有落到包声明的受理组 {GROUP_ID!r}（step 细节: {details!r}）"
        )
        transfers = [e for e in events if e.get("type") == "transfer"]
        assert transfers, f"没有 transfer 事件（事件类型: {[e.get('type') for e in events]}）"
        assert transfers[-1].get("to_agent") == GROUP_NAME, transfers[-1]


# ============================================================
# 判据 3：产品代码里对领域包声明的字面量零命中
# ============================================================


def _pack_literals() -> set[str]:
    """这个夹具包在产品代码里**不许**出现的字面量。"""
    return {
        PACK_ID,
        EMPLOYEE_ID,
        EMPLOYEE_NAME,
        GROUP_ID,
        GROUP_NAME,
        ALWAYS_NOTICE,
        MASK_NOTICE,
        HANDOFF_TEXT,
        DOC_MARKER,
        DOC_NAME,
        PHONE,
    }


def _app_literal_hits(literals: set[str]) -> dict[str, list[str]]:
    """app/ 下的 AST 字符串常量命中（精确相等口径；注释不算，docstring 算 —— 它也是常量）。"""
    hits: dict[str, list[str]] = {}
    for path in sorted(APP_DIR.rglob("*.py")):
        rel_parts = path.relative_to(APP_DIR).parts
        if "learn" in rel_parts or "__pycache__" in rel_parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError:
            continue
        found = sorted(
            {
                node.value
                for node in ast.walk(tree)
                if isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value in literals
            }
        )
        if found:
            hits[path.relative_to(BACKEND_ROOT).as_posix()] = found
    return hits


class TestProductCodeHasNoDomainLiterals:
    """判据 3：产品代码里对领域包声明的字面量零命中。"""

    def test_app_code_has_zero_hr_pack_literals(self):
        hits = _app_literal_hits(_pack_literals())
        assert not hits, (
            f"产品代码里出现了 HR 包的声明字面量: {hits} —— "
            "换一个垂类必须只改包，不改产品代码"
        )

    def test_scanner_is_not_blind(self, hr_pack_dir):
        """⭐ 自证：扫描口径没坏 —— 同样的口径在**包里**能扫到这些字面量。

        不写这一条，「零命中」可能只是扫描范围写错了（永远绿）。
        """
        manifest = (hr_pack_dir / "pack.yaml").read_text(encoding="utf-8")
        literals = _pack_literals()
        found = [lit for lit in literals if lit in manifest]
        assert found, "夹具包清单里一个字面量都找不到 —— 扫描口径坏了，这条守卫会永远绿"


# ============================================================
# 判据 4：HR 包由测试夹具在临时目录生成，不改任何产品文件
# ============================================================


class TestPackIsGeneratedNotCheckedIn:
    """判据 4：HR 包是夹具在临时目录生成的，不是仓库里的产品文件。"""

    def test_pack_lives_in_tmp_dir(self, hr_pack_dir, tmp_path_factory):
        """包目录在 pytest 的临时目录里（不在仓库里）。"""
        assert hr_pack_dir.exists()
        assert hr_pack_dir.name == PACK_ID
        repo_str = str(REPO_ROOT.resolve()).lower()
        assert not str(hr_pack_dir.resolve()).lower().startswith(repo_str), (
            f"包目录落在仓库里: {hr_pack_dir}"
        )

    def test_repo_has_no_hr_pack(self):
        """仓库里**没有**这个验收包（它是夹具，不是产品）。"""
        assert not (REPO_ROOT / "packs" / PACK_ID).exists(), (
            f"仓库里出现了 {PACK_ID} 包 —— 验收夹具不该进仓库"
        )
