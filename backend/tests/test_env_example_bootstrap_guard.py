"""
================================================================
模块名: test_env_example_bootstrap_guard.py
作用: .env.example 必须"照抄就能跑" —— 缺的键由 start.sh 自动补
级别: L0 单元测试
对应 SPEC: AGENTS.md「存储层与运行时数据根」+ 启动脚本约定
================================================================

缺陷（2026-10-21 审计发现，已复核到源码行）:

    ① `.env.example` 里**没有 JWT_SECRET_KEY** 这个键,
       而 app/main.py 启动期 fail-fast 拒绝用空/占位/过短的密钥启动
       → 新机"照着模板抄一份 .env"**一定起不来**, 而报错只说"密钥没配",
       不会指向"模板里漏了这个键"。
    ② `.env.example` 的 NEO4J_URI 写的是 bolt://localhost:**7687**,
       而 compose 把容器的 7687 映射到宿主 **27687**, config.py 的默认值也是
       27687 → .env 覆盖默认值 → 后端连不上图库 → **图谱路静默降级**
       (答案照样出, 只是少了一路召回, 没有任何报错)。

⭐ 本守卫直接跑**真实的 bash 函数**(`ensure_env_file`), 而不是 grep 源码 ——
   grep 只能证明"某段文本在", 跑函数才能证明"真的补上了"。
================================================================
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
START_SH = REPO_ROOT / "start.sh"
ENV_EXAMPLE = REPO_ROOT / "backend" / ".env.example"


def _bash_exe() -> str | None:
    for candidate in (
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
    ):
        if Path(candidate).exists():
            return candidate
    return shutil.which("bash")


def _jwt_key_in(dotenv_body: str) -> str:
    match = re.search(r"^JWT_SECRET_KEY=(.*)$", dotenv_body, re.MULTILINE)
    return (match.group(1).strip() if match else "")


def _run_ensure_env_file(tmp_root: Path, dotenv_body: str) -> str:
    """在临时 ROOT 下跑 start.sh 的 ensure_env_file, 返回 .env 的最终内容。"""
    bash = _bash_exe()
    if bash is None:
        pytest.skip("本机没有 bash, 无法执行 start.sh 的函数")

    backend = tmp_root / "backend"
    backend.mkdir(parents=True, exist_ok=True)
    (backend / ".env").write_text(dotenv_body, encoding="utf-8")

    script = f"""
cd "{REPO_ROOT.as_posix()}"
source <(sed '/^case /,$d' start.sh)
ROOT="{tmp_root.as_posix()}"
ensure_env_file >/dev/null 2>&1
cat "$ROOT/backend/.env"
"""
    proc = subprocess.run(
        [bash, "-c", script], capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, f"ensure_env_file 执行失败:\n{proc.stderr}"
    return proc.stdout


# ============================================================
# ① 模板本身
# ============================================================

class TestEnvExample:
    def test_env_example_declares_jwt_secret_key(self):
        """模板里必须有这个键 —— 否则新机照抄就起不来。"""
        body = ENV_EXAMPLE.read_text(encoding="utf-8")
        assert re.search(r"^JWT_SECRET_KEY=", body, re.MULTILINE), (
            ".env.example 里没有 JWT_SECRET_KEY —— 新机照抄后端会 fail-fast 拒绝启动"
        )

    def test_env_example_neo4j_port_matches_backend_default(self):
        """模板的 Neo4j 端口必须与后端默认/容器映射一致(27687)。"""
        from app.config import Settings

        default_uri = Settings.model_fields["NEO4J_URI"].default
        body = ENV_EXAMPLE.read_text(encoding="utf-8")
        match = re.search(r"^NEO4J_URI=(.*)$", body, re.MULTILINE)
        assert match, ".env.example 里没有 NEO4J_URI"
        assert match.group(1).strip() == default_uri, (
            f"模板的 NEO4J_URI({match.group(1).strip()}) 与后端默认({default_uri}) 不一致 "
            "→ .env 覆盖默认值 → 连不上图库 → 图谱路静默降级"
        )


# ============================================================
# ② 启动脚本真的会把空密钥补上
# ============================================================

class TestEnsureEnvFileGeneratesJwtKey:
    def test_empty_key_is_generated(self, tmp_path):
        """空密钥 → 生成一个随机值(长度 ≥ 32 字节, 够后端 fail-fast 通过)。"""
        result = _run_ensure_env_file(tmp_path, "JWT_SECRET_KEY=\nOTHER=1\n")
        secret = _jwt_key_in(result)

        assert secret, "JWT_SECRET_KEY 仍为空 —— 新机照抄 .env 后端起不来"
        assert len(secret) >= 32, f"生成的密钥太短({len(secret)}), 后端会拒绝启动"

    def test_existing_key_is_not_overwritten(self, tmp_path):
        """⭐ 已有密钥**绝不覆盖** —— 覆盖等于让所有人已签发的 token 全部失效。"""
        original = "a" * 64
        result = _run_ensure_env_file(tmp_path, f"JWT_SECRET_KEY={original}\n")
        secret = _jwt_key_in(result)

        assert secret == original, (
            f"已有密钥被覆盖了 —— 重启一次换一次密钥, 所有已签发 token 失效: {secret[:16]}..."
        )

    def test_generated_key_is_random_per_machine(self, tmp_path):
        """两次生成必须不同 —— 否则就是固定密钥(等于没有密钥)。"""
        first = _jwt_key_in(_run_ensure_env_file(tmp_path / "a", "JWT_SECRET_KEY=\n"))
        second = _jwt_key_in(_run_ensure_env_file(tmp_path / "b", "JWT_SECRET_KEY=\n"))

        assert first and second
        assert first != second, "两次生成的密钥相同 —— 这是固定密钥, 等于没有密钥"
