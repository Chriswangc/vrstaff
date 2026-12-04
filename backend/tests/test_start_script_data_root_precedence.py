"""
================================================================
守卫: start.sh 的数据根解析优先级必须与后端一致
================================================================

两边各有一份"数据根"的读取逻辑, 规则**必须一致**, 否则分裂脑:

  - 后端: pydantic-settings —— os.environ > backend/.env > 类默认值
  - 启动脚本: start.sh::resolve_data_dir —— 外部环境变量 > backend/.env > 默认值

不一致会怎样? 外部设了 VRSTAFF_DATA_DIR=E:/data 时:
  - 后端按 E:/data 读模型 / SQLite / BM25
  - compose 按 backend/.env 里的 D:/ 挂载
  → 容器写一处、后端读另一处。数据"导入了"但检索恒空, 且没有任何报错。

本守卫直接跑真实的 bash 函数, 而不是去 grep 脚本源码 ——
grep 只能证明"某段文本在", 跑函数才能证明"优先级真的对"。
================================================================
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
START_SH = REPO_ROOT / "start.sh"


def _bash_exe() -> str | None:
    for candidate in (
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
    ):
        if Path(candidate).exists():
            return candidate
    found = shutil.which("bash")
    return found


def _resolve(tmp_root: Path, env_value: str | None, dotenv_body: str) -> str:
    """在临时 ROOT 下跑 start.sh 的 resolve_data_dir, 返回解析结果。"""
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
if [ -n "{env_value or ''}" ]; then export VRSTAFF_DATA_DIR="{env_value}"; else unset VRSTAFF_DATA_DIR; fi
resolve_data_dir
"""
    proc = subprocess.run(
        [bash, "-c", script],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, f"resolve_data_dir 执行失败:\n{proc.stderr}"
    return proc.stdout.strip()


def test_default_when_nothing_configured(tmp_path):
    assert _resolve(tmp_path, None, "FOO=bar\n") == "D:/vrstaff-data"


def test_dotenv_value_used_when_no_environ(tmp_path):
    assert (
        _resolve(tmp_path, None, "VRSTAFF_DATA_DIR=C:/from-dotenv\n") == "C:/from-dotenv"
    )


def test_environ_beats_dotenv(tmp_path):
    """外部环境变量优先于 .env —— 必须与 pydantic-settings 的优先级一致。"""
    assert (
        _resolve(
            tmp_path,
            "E:/from-environ",
            "VRSTAFF_DATA_DIR=C:/from-dotenv\n",
        )
        == "E:/from-environ"
    )


def test_start_script_exports_resolved_dir():
    """start.sh 必须把定案的数据根 export 出去, compose 才拿得到。"""
    source = START_SH.read_text(encoding="utf-8")
    assert "export VRSTAFF_DATA_DIR" in source, (
        "start.sh 必须 export VRSTAFF_DATA_DIR —— compose 用它做 bind mount"
    )
    assert "_VRSTAFF_DATA_DIR_RESOLVED" in source, (
        "start.sh 必须把定案的数据根存进 _VRSTAFF_DATA_DIR_RESOLVED —— "
        "否则 `source backend/.env` 会把 .env 里的同名键覆盖掉定案值, "
        "优先级就与后端(pydantic-settings)不一致了"
    )
