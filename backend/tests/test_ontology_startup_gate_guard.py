"""
================================================================
模块名: test_ontology_startup_gate_guard.py
作用: `./start.sh ontology` 的**弱默认值闸门** —— 上游 .env.example 里的公开默认值未替换就拒绝启动
级别: L0 行为级守卫（直接跑 start.sh 的真实 bash 函数, 不 grep 源码）
对应 SPEC: AGENTS.md「本体（旁路部署的 NVIDIA Auto Ontology）」+ docker/ontology/README.md
================================================================

缺陷（2026-12-11 收编 AO 快照时发现, 2026-12-15 补闸门）:

  上游 `vendor/auto-ontology/.env.example` 带一串**公开的默认密钥/口令**:
    AUTH_SECRET=myverylongsecret123
    AUTO_ONTOLOGY_ADMIN_PASSWORD=autoontologypassword123
    POSTGRES_PASSWORD=change-me / PGADMIN_PASSWORD=change-me
    *_API_KEY=nvapi-your-api-key-here
    CONNECTION_STRINGS=postgresql://user:password@...

  `./start.sh ontology` 缺 `.env` 时会**复制这份模板**。此前只 `warn` 不拦
  ⇒ 人一忙直接回车, AO 就带着**人人可查的公开值**监听起来。

⭐ 判据落点:
  · 直接跑 `ao_env_unreplaced_keys` 与 `cmd_ontology` 两个真实 bash 函数;
  · 反向面: 全部替换成非占位值后必须**放行**（不能变成"永远红"）;
  · 输出**只许出现键名**, 不许回显键值（避免把真密钥打进终端/日志）。

探针: `scripts/dev/probe_ontology_startup_gate_red.py`（每条守卫都必须能自证红）。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
START_SH = REPO_ROOT / "start.sh"
ENV_EXAMPLE = REPO_ROOT / "vendor" / "auto-ontology" / ".env.example"

#: 上游公开默认值（只用来断言"闸门输出不泄露它们", 不是拿来当凭据）
PUBLIC_WEAK_VALUES = (
    "myverylongsecret123",
    "autoontologypassword123",
    "nvapi-your-api-key-here",
)

#: 一份"已逐项替换"的 .env（全是测试用的假随机值 —— 不是真凭据）
FILLED_ENV = """\
AUTH_SECRET=3f0c9a6e2b8d4f17a1c5e9b7d2f6a8c4
AUTO_ONTOLOGY_ADMIN_PASSWORD=Strong-Pass-9b7f3c1e
POSTGRES_PASSWORD=StrongPg-5d2a8e6f
PGADMIN_PASSWORD=StrongAdmin-7c4b2f9a
DEFAULT_MODELS_API_KEY=nvapi-real-looking-test-value-xyz
CONNECTION_STRINGS=postgresql://ao:strong@localhost:15433/vrstaff
"""


def _bash_exe() -> str | None:
    for candidate in (
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
    ):
        if Path(candidate).exists():
            return candidate
    return shutil.which("bash")


def _run_bash(script: str) -> subprocess.CompletedProcess:
    bash = _bash_exe()
    if bash is None:
        pytest.skip("本机没有 bash, 无法执行 start.sh 的函数")
    return subprocess.run(
        [bash, "-c", script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )


def _split_rc(output: str) -> tuple[int, list[str]]:
    match = re.search(r"^__RC__=(\d+)\r?$", output, re.MULTILINE)
    assert match, f"没打印出退出码标记 __RC__=…（脚本没跑完？）:\n{output[-1500:]}"
    body = output[: match.start()]
    keys = [line.strip() for line in body.splitlines() if line.strip()]
    return int(match.group(1)), keys


def _run_gate(tmp_path: Path, env_body: str | None) -> tuple[int, list[str], str]:
    ao_dir = tmp_path / "ao"
    ao_dir.mkdir(parents=True, exist_ok=True)
    env_path = ao_dir / ".env"
    if env_body is not None:
        env_path.write_text(env_body, encoding="utf-8")
    script = f"""
cd "{REPO_ROOT.as_posix()}"
source <(sed '/^case /,$d' start.sh)
ao_env_unreplaced_keys "{env_path.as_posix()}"
rc=$?
echo "__RC__=$rc"
"""
    proc = _run_bash(script)
    assert proc.returncode == 0, f"bash 自身失败（非闸门退出码）:\n{proc.stderr}"
    output = proc.stdout
    rc, keys = _split_rc(output)
    return rc, keys, output


def _run_cmd_ontology(
    tmp_path: Path, env_body: str | None
) -> tuple[int, str, str]:
    """跑真实的 `cmd_ontology`（只把 `check_env_tools` 换成空壳）;

    `docker` 用 PATH 里的假脚本截获 ⇒ **永远不碰真 Docker / 真容器**。
    """
    ao_dir = tmp_path / "ao"
    ao_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ENV_EXAMPLE, ao_dir / ".env.example")
    if env_body is not None:
        (ao_dir / ".env").write_text(env_body, encoding="utf-8")

    docker_log = tmp_path / "docker.log"

    script = f"""
cd "{REPO_ROOT.as_posix()}"
source <(sed '/^case /,$d' start.sh)
# source <(…) 时 $0 不是 start.sh ⇒ ROOT 会被算成 bash 自己的目录; 复位到真实仓库根
ROOT="{REPO_ROOT.as_posix()}"
cd "$ROOT"
check_env_tools() {{ :; }}
# 同 shell 的子 shell 会继承函数 ⇒ 用它截获 docker, 永远不碰真 Docker
docker() {{ printf '%s\\n' "$*" >> "$FAKE_DOCKER_LOG"; }}
AO_DIR="{ao_dir.as_posix()}"
export FAKE_DOCKER_LOG="{docker_log.as_posix()}"
( cmd_ontology )
rc=$?
echo "__RC__=$rc"
"""
    proc = _run_bash(script)
    output = proc.stdout + proc.stderr
    match = re.search(r"^__RC__=(\d+)\r?$", output, re.MULTILINE)
    assert match, f"cmd_ontology 没跑到打印退出码:\n{output[-1500:]}"
    rc = int(match.group(1))
    called = docker_log.read_text(encoding="utf-8") if docker_log.exists() else ""
    return rc, output, called


# ============================================================
# ① 判据函数: 上游模板必然被拦; 填全后必然放行
# ============================================================


def test_upstream_template_is_blocked_and_key_names_are_listed(tmp_path):
    rc, keys, output = _run_gate(
        tmp_path, ENV_EXAMPLE.read_text(encoding="utf-8")
    )
    assert rc == 1, f"照抄上游 .env.example 竟然通过了闸门（退出码 {rc}）"
    for expected in (
        "AUTH_SECRET",
        "AUTO_ONTOLOGY_ADMIN_PASSWORD",
        "POSTGRES_PASSWORD",
        "PGADMIN_PASSWORD",
        "DEFAULT_MODELS_API_KEY",
        "CONNECTION_STRINGS",
    ):
        assert expected in keys, (
            f"闸门没点名 {expected}（实际列出: {keys}）⇒ 用户不知道该改哪一项"
        )
    for secret in PUBLIC_WEAK_VALUES:
        assert secret not in output, (
            f"闸门输出里出现了键值 {secret!r} —— 只许报键名, 不许回显值"
        )


def test_filled_env_passes_the_gate(tmp_path):
    rc, keys, output = _run_gate(tmp_path, FILLED_ENV)
    assert rc == 0, f"已逐项替换的 .env 仍被闸门拦下（退出码 {rc}）:\n{output}"
    assert keys == [], f"清理后的 .env 仍被列出未替换键: {keys}"


def test_empty_secret_is_blocked(tmp_path):
    body = FILLED_ENV.replace(
        "AUTH_SECRET=3f0c9a6e2b8d4f17a1c5e9b7d2f6a8c4", "AUTH_SECRET="
    )
    rc, keys, _ = _run_gate(tmp_path, body)
    assert rc == 1, "AUTH_SECRET 留空（等于没设）竟然通过了闸门"
    assert keys == ["AUTH_SECRET"], f"只该报出 AUTH_SECRET, 实际: {keys}"


def test_quoted_weak_default_is_still_blocked(tmp_path):
    body = FILLED_ENV.replace(
        "PGADMIN_PASSWORD=StrongAdmin-7c4b2f9a",
        'PGADMIN_PASSWORD="change-me"',
    )
    rc, keys, _ = _run_gate(tmp_path, body)
    assert rc == 1, "带引号的弱默认值绕过了闸门"
    assert keys == ["PGADMIN_PASSWORD"], f"实际: {keys}"


def test_missing_env_file_reports_not_readable(tmp_path):
    rc, keys, _ = _run_gate(tmp_path, None)
    assert rc == 2, ".env 不存在时应返回 2（读不到）, 而不是静默通过"
    assert keys == []


# ============================================================
# ② 行为面: cmd_ontology 在闸门未过时**一次 docker 都不调**
# ============================================================


def test_missing_env_copies_template_then_refuses_without_calling_docker(tmp_path):
    rc, output, docker_called = _run_cmd_ontology(tmp_path, None)
    assert rc == 1, f"缺 .env 照抄模板后竟然启动成功（退出码 {rc}）:\n{output}"
    assert docker_called == "", (
        f"闸门未过却调了 docker: {docker_called!r} ⇒ 公开默认值已经跑起来了"
    )
    assert "AUTH_SECRET" in output and "AUTO_ONTOLOGY_ADMIN_PASSWORD" in output, (
        f"拒绝信息没有点名弱默认值键:\n{output[-1200:]}"
    )
    for secret in PUBLIC_WEAK_VALUES:
        assert secret not in output, (
            f"拒绝信息把公开默认值 {secret!r} 打印出来了 —— 只许报键名"
        )
    # 模板仍被复制出来 ⇒ 用户能就地填
    copied = tmp_path / "ao" / ".env"
    assert copied.is_file(), "缺 .env 时应先复制模板供用户逐项替换"


def test_existing_weak_env_refuses_without_calling_docker(tmp_path):
    weak_env = FILLED_ENV.replace(
        "AUTH_SECRET=3f0c9a6e2b8d4f17a1c5e9b7d2f6a8c4",
        "AUTH_SECRET=myverylongsecret123",
    )
    rc, output, docker_called = _run_cmd_ontology(tmp_path, weak_env)
    assert rc == 1
    assert docker_called == "", f"已有弱默认值 .env 仍调用了 docker: {docker_called!r}"
    assert "AUTH_SECRET" in output


def test_filled_env_reaches_docker_compose(tmp_path):
    rc, output, docker_called = _run_cmd_ontology(tmp_path, FILLED_ENV)
    assert rc == 0, f"已填全的 .env 反而起不来（退出码 {rc}）:\n{output[-1500:]}"
    assert docker_called.strip() == "compose up -d", (
        f"闸门放行后没有走到 docker compose up -d, 实际调用: {docker_called!r}"
    )
