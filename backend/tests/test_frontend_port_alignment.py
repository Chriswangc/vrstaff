"""
============================================================
守卫: 前端端口三处一致 + 不落 Windows 排除端口区间 + strictPort 必开
（2026-11-24 · 开发端口 3000 → 3100 的收口）
============================================================

真实事故（2026-11-24 用户实测）:

    `./start.sh` 起不来 ⇒ `Error: listen EACCES: permission denied ::1:3000`
    ⇒ Vite bind 失败 ⇒ start.sh 在前端这一步 exit 1。

根因: **3000 落在 Windows 的排除端口区间**里（Docker Desktop / HNS 保留
2942-3041，IPv4 与 IPv6 都占）⇒ 任何进程 bind 3000 都会被内核拒绝。

⭐ 为什么这个缺陷能活这么久（三条都缺一不可地缺了）:

    ① 后端有 `test_backend_port_alignment.py`，但它钉的是**后端**端口
       （config / vite 代理 / start.sh 三处 18000 一致）——
       **前端端口一条都没钉**。
    ② 前端默认端口写在 `frontend/vite.config.ts` 里，启动脚本另有一份，
       两份之间**没有任何机器可读的契约** ⇒ 改一处、另一处静默留在 3000。
    ③ 端口被占这件事在开发机上**不可复现**（CI 是 Linux，没有排除区间）
       ⇒ 只有 Windows 开发机能撞上，而 CI 永远绿。

本守卫钉住下面每一条（**每条都必须能红**，见文件末尾的反向自检）:

    R1  start.sh 的 `FRONTEND_PORT` 默认值 == `frontend/vite.config.ts` 的
        `server.port` 默认值（**两处必须同值**，否则"改端口"永远改不全）。
    R2  两处读的是**同一个环境变量名**（`FRONTEND_PORT`）——
        只对齐默认值不够：若 vite 写死端口而 start.sh 走 env，
        `FRONTEND_PORT=xxxx ./start.sh start` 就会"看起来生效、实际没生效"。
    R3  vite 必须 `strictPort: true` —— 端口被占时**直接失败**，
        不许静默挪到下一个端口（静默挪端口 = "验证对象错了"那类事故）。
    R4  默认前端端口**不得落在 Windows 排除端口区间**里
        （静态已知保留段 + Windows 上实时读 `netsh` 的实际区间）。
    R5  `docker/docker-compose.yml` 的前端端口发布必须
        `"${FRONTEND_PORT:-<同一个默认值>}:3000"`
        —— 宿主口可配（宿主口发布同样会 EACCES！）、**容器内仍是 3000**
        （nginx 在容器里 listen 3000），且 healthcheck 仍探容器内部的 3000。
    R6  后端 CORS 白名单必须含默认前端端口（改端口忘了同步 CORS ⇒
        浏览器全量跨域失败，而服务端日志一片安静）。

⚠️ 本守卫**只读文件、不 import app**：
    · 判据要能在一台**没起服务、没配 .env** 的机器上跑（CI 就是这种机器）；
    · 不依赖任何运行期状态 ⇒ 判据漂移时红得干脆。

⭐⭐ 为什么本文件**不进变异注册表**（AGENTS.md §24 的纪律偏离，刻意为之）:
    往 `BEHAVIOR_MUTATIONS` 加条目 ⇒ 条目数变 ⇒ `.github/workflows/ci.yml`
    的 `# @budget entries` 必须同步 ⇒ **改预算数字**（本批硬约束禁止）。
    ⇒ 改用**自带反例自检**（文件末尾）+ **实机改坏即红**（回执里贴实测输出）
    两种方式证明判据有效，语义等价于变异证明。
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent

START_SH = REPO_ROOT / "start.sh"
VITE_CONFIG = REPO_ROOT / "frontend" / "vite.config.ts"
COMPOSE = REPO_ROOT / "docker" / "docker-compose.yml"
MAIN_PY = BACKEND_ROOT / "app" / "main.py"

#: 承载"可配置端口"的环境变量名 —— 三处（start.sh / vite / compose）共用它。
#: ⭐ 这是**单一真相源的名字**：改名字三处必须同步改，守卫 R2 会点名。
FRONTEND_PORT_ENV = "FRONTEND_PORT"

#: Windows 上**已知**的排除端口区间（保留段），2026-11-24 用
#: `netsh interface ipv4 show excludedportrange protocol=tcp` 实测得出。
#:
#: ⚠️ 为什么**静态**钉一份（而不是只读 netsh）：
#:     · CI 跑在 Linux 上，netsh 不存在 ⇒ 动态检查在 CI 恒 skip，
#:       等于这条性质在 CI 上**没人守**；
#:     · 而"3000 落在保留段"这个事实是**稳定**的（Hyper-V / HNS 预留），
#:       静态钉住才能跨平台常驻。
#:     · 动态检查仍然保留（见 R4 的第二条用例）—— 保留段会随系统版本漂移，
#:       本机实时区间才拦得住"昨天还好好的今天就起不来"。
#:
#: 实测输出（IPv4 与 IPv6 一致）:
#:     1224-1657 / 2942-3041 / 11850-12368
KNOWN_EXCLUDED_RANGES: tuple[tuple[int, int], ...] = (
    (1224, 1657),
    (2942, 3041),
    (11850, 12368),
)


# ============================================================
# 纯函数：文本 → 事实（可独立单测，反向自检的底座）
# ============================================================


def start_sh_default_port(text: str) -> int | None:
    """start.sh 里 `FRONTEND_PORT=${FRONTEND_PORT:-<默认>}` 的默认值。

    提取不到返回 None（**不猜**）—— 调用方必须据此报"守卫失明"，
    绝不许把 None 当成"通过"。
    """
    m = re.search(r"FRONTEND_PORT=\$\{FRONTEND_PORT:-(\d+)\}", text)
    return int(m.group(1)) if m else None


def start_sh_uses_env(text: str) -> bool:
    """start.sh 是否把 FRONTEND_PORT **导出**给子进程（vite 靠它拿到端口）。"""
    return bool(
        re.search(r"^export\s+FRONTEND_PORT\s*$", text, re.MULTILINE)
        or re.search(r"^export\s+FRONTEND_PORT=", text, re.MULTILINE)
    )


def vite_default_port(text: str) -> int | None:
    """vite.config.ts 里 `port: Number(process.env.FRONTEND_PORT || <默认>)` 的默认值。"""
    m = re.search(
        r"port:\s*Number\(\s*process\.env\.FRONTEND_PORT\s*\|\|\s*(\d+)\s*\)", text
    )
    return int(m.group(1)) if m else None


def vite_reads_env(text: str) -> bool:
    """vite 的端口是否**由 env 驱动**（而不是写死数字）。"""
    return bool(
        re.search(
            r"port:\s*Number\(\s*process\.env\.FRONTEND_PORT\s*\|\|", text
        )
    )


def vite_strict_port(text: str) -> bool:
    """vite 是否 `strictPort: true`（端口被占时直接失败，不静默挪端口）。"""
    return bool(re.search(r"strictPort:\s*true", text))


def compose_publish_port(text: str) -> tuple[int | None, int | None]:
    """compose 里前端端口发布 `(宿主默认口, 容器内口)`。

    期望的形状: `"${FRONTEND_PORT:-3100}:3000"`
    ⇒ 返回 (3100, 3000)。形状变了（写死 / 少了容器内口）⇒ 返回 (None, None)。
    """
    m = re.search(r'\$\{FRONTEND_PORT:-(\d+)\}:(\d+)', text)
    if not m:
        return None, None
    return int(m.group(1)), int(m.group(2))


def compose_healthcheck_port(text: str) -> int | None:
    """compose 前端 healthcheck 探测的**容器内部**端口。"""
    frontend_block = _compose_frontend_block(text)
    if frontend_block is None:
        return None
    m = re.search(r"http://localhost:(\d+)/", frontend_block)
    return int(m.group(1)) if m else None


def _compose_frontend_block(text: str) -> str | None:
    """截出 compose 里 `frontend:` 服务那一段（到下一个同级服务为止）。"""
    m = re.search(r"^  frontend:\n(?P<body>.*?)(?=^  \S|\Z)", text, re.MULTILINE | re.DOTALL)
    return m.group("body") if m else None


def cors_origins(text: str) -> list[str]:
    """后端 CORS 白名单里的 origin 列表（只认 `http://localhost:<port>` 形态）。"""
    return re.findall(r'"(http://localhost:\d+)"', text)


def port_in_ranges(port: int, ranges: tuple[tuple[int, int], ...]) -> list[tuple[int, int]]:
    """端口落在哪些区间里（区间是闭区间）。"""
    return [(lo, hi) for lo, hi in ranges if lo <= port <= hi]


def collect_problems(
    start_sh_text: str,
    vite_text: str,
    compose_text: str,
    main_text: str,
    *,
    excluded_ranges: tuple[tuple[int, int], ...] = KNOWN_EXCLUDED_RANGES,
) -> list[str]:
    """把 R1~R6 收成一个**纯函数** ⇒ 反向自检可以直接喂坏样本。

    返回问题清单（空清单 = 一切正常）。
    """
    problems: list[str] = []

    sh_port = start_sh_default_port(start_sh_text)
    vite_port = vite_default_port(vite_text)

    # ---- 提取失明 ⇒ 立刻报（绝不当成"通过"）----
    if sh_port is None:
        problems.append(
            "start.sh 里读不到 FRONTEND_PORT 的默认值"
            "（期望 `FRONTEND_PORT=${FRONTEND_PORT:-<数字>}`）"
        )
    if vite_port is None:
        problems.append(
            "frontend/vite.config.ts 里读不到端口默认值（期望 "
            "`port: Number(process.env.FRONTEND_PORT || <数字>)`）"
        )
    if sh_port is not None and vite_port is not None and sh_port != vite_port:
        problems.append(
            f"start.sh 默认端口 {sh_port} != vite 默认端口 {vite_port} "
            "⇒ 改端口永远改不全（前端端口以前就是这样静默烂掉的）"
        )

    # ---- R2: 两处必须读同一个 env 变量名 ----
    if not start_sh_uses_env(start_sh_text):
        problems.append(
            f"start.sh 没有 `export {FRONTEND_PORT_ENV}` ⇒ vite 子进程拿不到该端口"
        )
    if not vite_reads_env(vite_text):
        problems.append(
            f"vite.config.ts 的端口不是由 `{FRONTEND_PORT_ENV}` 驱动的 ⇒ "
            f"`{FRONTEND_PORT_ENV}=xxxx` 会「看起来生效、实际没生效」"
        )

    # ---- R3: strictPort ----
    if not vite_strict_port(vite_text):
        problems.append(
            "vite.config.ts 没有 `strictPort: true` ⇒ 端口被占时会静默挪到下一个端口"
            "（= 用户访问到的不是你以为的那个进程）"
        )

    # ---- R4: 默认端口不得落在排除区间 ----
    for label, port in (("start.sh", sh_port), ("vite", vite_port)):
        if port is None:
            continue
        hit = port_in_ranges(port, excluded_ranges)
        if hit:
            problems.append(
                f"{label} 的默认前端端口 {port} 落在排除端口区间 {hit} 里 "
                "⇒ bind 会 EACCES（permission denied）"
            )

    # ---- R5: compose 的端口发布 ----
    host_default, container_port = compose_publish_port(compose_text)
    if host_default is None or container_port is None:
        problems.append(
            'compose 的前端端口发布不是 `"${FRONTEND_PORT:-<默认>}:3000"` 形态 '
            "⇒ 宿主端口写死 ⇒ 宿主端口发布同样会 EACCES"
        )
    else:
        if container_port != 3000:
            problems.append(
                f"compose 前端容器内端口是 {container_port}，应为 3000"
                "（nginx 在容器里 listen 3000；改的是宿主口，不是容器内口）"
            )
        if sh_port is not None and host_default != sh_port:
            problems.append(
                f"compose 的宿主默认端口 {host_default} != start.sh 默认端口 {sh_port}"
                "⇒ compose 与开发脚本暴露在不同端口"
            )
    hc_port = compose_healthcheck_port(compose_text)
    if hc_port is None:
        problems.append("compose 前端 healthcheck 里读不到探测端口")
    elif hc_port != 3000:
        problems.append(
            f"compose 前端 healthcheck 探的是 {hc_port}，应为**容器内部**的 3000"
            "（把宿主口写进 healthcheck 会让容器永远 unhealthy）"
        )

    # ---- R6: CORS 白名单 ----
    if sh_port is not None:
        origins = cors_origins(main_text)
        expected = f"http://localhost:{sh_port}"
        if expected not in origins:
            problems.append(
                f"后端 CORS 白名单里没有 {expected}（现有: {origins}）"
                "⇒ 改端口忘了同步 CORS ⇒ 浏览器全量跨域失败而服务端毫无日志"
            )

    return problems


# ============================================================
# 真实文件：R1~R6
# ============================================================


def _read(path: Path) -> str:
    assert path.is_file(), f"文件不存在: {path}"
    return path.read_text(encoding="utf-8")


class TestFrontendPortContract:
    def test_r1_start_sh_and_vite_defaults_match(self):
        """R1: start.sh 与 vite.config.ts 的默认前端端口必须同值。"""
        sh_port = start_sh_default_port(_read(START_SH))
        vite_port = vite_default_port(_read(VITE_CONFIG))
        assert sh_port is not None, "start.sh 里读不到 FRONTEND_PORT 默认值（守卫失明）"
        assert vite_port is not None, "vite.config.ts 里读不到端口默认值（守卫失明）"
        assert sh_port == vite_port, (
            f"start.sh 默认端口 {sh_port} != vite 默认端口 {vite_port}"
            " ⇒ 改端口永远改不全"
        )

    def test_r2_both_sides_drive_port_from_same_env_var(self):
        """R2: 两处读同一个 env 变量名，且 start.sh 把它导出。"""
        sh_text = _read(START_SH)
        vite_text = _read(VITE_CONFIG)
        assert start_sh_uses_env(sh_text), f"start.sh 没有 export {FRONTEND_PORT_ENV}"
        assert vite_reads_env(vite_text), (
            f"vite.config.ts 的端口没有由 {FRONTEND_PORT_ENV} 驱动"
        )

    def test_r3_vite_enables_strict_port(self):
        """R3: strictPort 必须开 —— 端口被占时直接失败，不静默挪端口。"""
        assert vite_strict_port(_read(VITE_CONFIG)), (
            "vite.config.ts 缺 `strictPort: true` ⇒ 端口被占会静默挪端口"
        )

    def test_r4_default_port_not_in_windows_excluded_ranges(self):
        """R4a: 默认前端端口不得落在 Windows **已知保留段**里（跨平台常驻）。"""
        port = start_sh_default_port(_read(START_SH))
        assert port is not None, "start.sh 里读不到 FRONTEND_PORT 默认值（守卫失明）"
        hit = port_in_ranges(port, KNOWN_EXCLUDED_RANGES)
        assert not hit, (
            f"默认前端端口 {port} 落在 Windows 排除端口区间 {hit} 里 "
            "⇒ bind 会 EACCES（permission denied）"
        )

    @pytest.mark.skipif(sys.platform != "win32", reason="netsh 只在 Windows 上存在")
    def test_r4_default_port_not_in_live_excluded_ranges(self):
        """R4b: 默认前端端口不得落在**本机实时**排除区间里（保留段会漂移）。"""
        port = start_sh_default_port(_read(START_SH))
        assert port is not None, "start.sh 里读不到 FRONTEND_PORT 默认值（守卫失明）"
        live = live_excluded_ranges()
        assert live, "读不到本机排除端口区间 ⇒ 判据失明（不许当成'通过'）"
        hit = port_in_ranges(port, live)
        assert not hit, (
            f"默认前端端口 {port} 落在本机实时排除区间 {hit} 里 ⇒ bind 会 EACCES"
        )

    def test_r5_compose_publishes_configurable_host_port(self):
        """R5: compose 宿主口可配 + 容器内仍 3000 + healthcheck 仍探 3000。"""
        compose_text = _read(COMPOSE)
        host_default, container_port = compose_publish_port(compose_text)
        assert host_default is not None, (
            'compose 前端端口发布不是 `"${FRONTEND_PORT:-<默认>}:3000"` 形态'
        )
        assert container_port == 3000, (
            f"compose 前端容器内端口是 {container_port}，应为 3000"
        )
        sh_port = start_sh_default_port(_read(START_SH))
        assert host_default == sh_port, (
            f"compose 宿主默认端口 {host_default} != start.sh 默认端口 {sh_port}"
        )
        hc_port = compose_healthcheck_port(compose_text)
        assert hc_port == 3000, (
            f"compose 前端 healthcheck 探的是 {hc_port}，应为容器内部的 3000"
        )

    def test_r6_cors_whitelist_contains_default_frontend_port(self):
        """R6: 后端 CORS 白名单必须含默认前端端口。"""
        port = start_sh_default_port(_read(START_SH))
        assert port is not None, "start.sh 里读不到 FRONTEND_PORT 默认值（守卫失明）"
        origins = cors_origins(_read(MAIN_PY))
        assert f"http://localhost:{port}" in origins, (
            f"后端 CORS 白名单里没有 http://localhost:{port}（现有: {origins}）"
        )

    def test_real_files_have_no_problems(self):
        """一次性跑完 R1~R6（真实文件）⇒ 必须 0 问题。"""
        problems = collect_problems(
            _read(START_SH), _read(VITE_CONFIG), _read(COMPOSE), _read(MAIN_PY)
        )
        assert problems == [], "前端端口契约被破坏:\n  - " + "\n  - ".join(problems)


# ============================================================
# 实时排除区间（netsh）—— R4b 的底座
# ============================================================


def live_excluded_ranges() -> list[tuple[int, int]]:
    """读本机**实时**排除端口区间（IPv4 + IPv6 合并）。

    ⚠️ 读不到（netsh 不可用 / 输出格式变了）⇒ 返回空列表 ⇒ 调用方必须
    报"判据失明"，**不许**当成"没有排除区间 ⇒ 通过"。
    """
    ranges: set[tuple[int, int]] = set()
    for proto in ("ipv4", "ipv6"):
        try:
            proc = subprocess.run(
                [
                    "netsh",
                    "interface",
                    proto,
                    "show",
                    "excludedportrange",
                    "protocol=tcp",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        for line in (proc.stdout or "").splitlines():
            m = re.match(r"^\s*(\d+)\s+(\d+)\s*(\*?)\s*$", line)
            if m:
                ranges.add((int(m.group(1)), int(m.group(2))))
    return sorted(ranges)


# ============================================================
# 反向自检：判据本身必须能报出问题（改坏就红）
# ============================================================

_GOOD_START_SH = (
    "FRONTEND_PORT=${FRONTEND_PORT:-3100}\n"
    "export FRONTEND_PORT\n"
)
_GOOD_VITE = (
    "  server: {\n"
    "    port: Number(process.env.FRONTEND_PORT || 3100),\n"
    "    strictPort: true,\n"
    "  },\n"
)
_GOOD_COMPOSE = (
    "  frontend:\n"
    '    ports:\n'
    '      - "${FRONTEND_PORT:-3100}:3000"\n'
    "    healthcheck:\n"
    '      test: ["CMD", "wget", "--spider", "-q", "http://localhost:3000/"]\n'
)
_GOOD_MAIN = (
    "    allow_origins=[\n"
    '        "http://localhost:3100",\n'
    "    ],\n"
)


def _problems(**overrides) -> list[str]:
    payload = {
        "start_sh_text": _GOOD_START_SH,
        "vite_text": _GOOD_VITE,
        "compose_text": _GOOD_COMPOSE,
        "main_text": _GOOD_MAIN,
    }
    payload.update(overrides)
    return collect_problems(**payload)


class TestCriteriaCanGoRed:
    def test_good_sample_reports_nothing(self):
        """基线: 好样本 ⇒ 0 问题（证明判据不是"永远报"）。"""
        assert _problems() == []

    def test_detects_start_sh_and_vite_mismatch(self):
        """R1: 两处默认值不一致 ⇒ 必须报出来。"""
        problems = _problems(start_sh_text="FRONTEND_PORT=${FRONTEND_PORT:-3200}\nexport FRONTEND_PORT\n")
        assert problems, "start.sh 与 vite 默认端口不一致时必须报出来"
        assert any("!= vite" in p for p in problems), problems

    def test_detects_vite_port_not_env_driven(self):
        """R2: vite 端口写死 ⇒ 必须报出来（FRONTEND_PORT 会形同虚设）。"""
        problems = _problems(vite_text="  server: {\n    port: 3100,\n    strictPort: true,\n  },\n")
        assert problems, "vite 端口不由 env 驱动时必须报出来"
        assert any("FRONTEND_PORT" in p for p in problems), problems

    def test_detects_missing_strict_port(self):
        """R3: strictPort 缺失 ⇒ 必须报出来。"""
        problems = _problems(
            vite_text="  server: {\n    port: Number(process.env.FRONTEND_PORT || 3100),\n  },\n"
        )
        assert problems, "strictPort 缺失时必须报出来"
        assert any("strictPort" in p for p in problems), problems

    def test_detects_port_inside_excluded_range(self):
        """R4: 默认端口落进保留段（3000 在 2942-3041 里）⇒ 必须报出来。"""
        problems = _problems(
            start_sh_text="FRONTEND_PORT=${FRONTEND_PORT:-3000}\nexport FRONTEND_PORT\n",
            vite_text="  server: {\n    port: Number(process.env.FRONTEND_PORT || 3000),\n    strictPort: true,\n  },\n",
        )
        assert problems, "端口落在排除区间时必须报出来"
        assert any("排除端口区间" in p for p in problems), problems

    def test_detects_compose_with_hardcoded_host_port(self):
        """R5: compose 宿主口写死 ⇒ 必须报出来（宿主口发布同样会 EACCES）。"""
        problems = _problems(
            compose_text=(
                "  frontend:\n"
                "    ports:\n"
                '      - "3000:3000"\n'
                '    healthcheck:\n'
                '      test: ["CMD", "wget", "--spider", "-q", "http://localhost:3000/"]\n'
            )
        )
        assert problems, "compose 宿主口写死时必须报出来"
        assert any("compose" in p for p in problems), problems

    def test_detects_compose_healthcheck_pointing_at_host_port(self):
        """R5: healthcheck 探宿主口 ⇒ 必须报出来（容器永远 unhealthy）。"""
        problems = _problems(
            compose_text=(
                "  frontend:\n"
                "    ports:\n"
                '      - "${FRONTEND_PORT:-3100}:3000"\n'
                "    healthcheck:\n"
                '      test: ["CMD", "wget", "--spider", "-q", "http://localhost:3100/"]\n'
            )
        )
        assert problems, "healthcheck 探错端口时必须报出来"
        assert any("healthcheck" in p for p in problems), problems

    def test_detects_cors_missing_frontend_port(self):
        """R6: CORS 白名单缺默认前端端口 ⇒ 必须报出来。"""
        problems = _problems(main_text='    allow_origins=[\n        "http://localhost:5173",\n    ],\n')
        assert problems, "CORS 白名单缺前端端口时必须报出来"
        assert any("CORS" in p for p in problems), problems

    def test_detects_blind_extraction(self):
        """提取失明 ⇒ 必须报出来（绝不许把"读不到"当成"通过"）。"""
        problems = _problems(start_sh_text="# 端口写哪儿去了？\n")
        assert problems, "读不到默认值时必须报出来（守卫失明）"
        assert any("start.sh" in p for p in problems), problems
