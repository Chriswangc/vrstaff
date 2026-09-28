"""
================================================================
模块名: test_backend_port_alignment.py
作用: 后端端口三处必须一致 (config / vite 代理 / start.sh)
级别: L0 单元测试
================================================================

真实事故 (本项目连续几轮端到端验证全部作废):

  `config.PORT` / `.env PORT` / `frontend/vite.config.ts` 的 proxy target /
  `start.sh` 的 BACKEND_PORT 曾经不一致 (8000 vs 18000)。后果是:

    · 按 config.PORT 在 8000 起后端 → **前端代理指向 18000, 连不上**
    · 手工 curl :8000 一切正常 → 得出"修好了"的错误结论
    · 用户实际连的是 18000 上一个 10 小时前启动的**旧进程**,
      修复完全没生效, 用户看到的仍是旧报错

⭐ 这类"验证对象错了"的问题比任何单点 bug 都危险: 结论看起来是对的,
   但它对用户毫无意义。端到端验证必须走**浏览器真实路径**
   (localhost:3000/api → vite 代理 → 后端), 而不是直连后端端口。
"""

import pathlib
import re

from app.config import settings

REPO = pathlib.Path(__file__).resolve().parents[2]


def _port_from(path: pathlib.Path, pattern: str) -> int | None:
    text = path.read_text(encoding="utf-8")
    m = re.search(pattern, text)
    return int(m.group(1)) if m else None


class TestPortsAligned:
    def test_config_port_matches_start_sh(self):
        start_sh = _port_from(REPO / "start.sh", r"BACKEND_PORT=(\d+)")
        assert start_sh is not None, "start.sh 应声明 BACKEND_PORT"
        assert settings.PORT == start_sh, (
            f"config.PORT={settings.PORT} != start.sh BACKEND_PORT={start_sh}; "
            "不一致会导致按 config 起后端时前端连不上"
        )

    def test_config_port_matches_vite_proxy(self):
        vite = _port_from(
            REPO / "frontend" / "vite.config.ts", r"target:\s*'http://localhost:(\d+)'")
        assert vite is not None, "vite.config.ts 应声明 proxy target"
        assert settings.PORT == vite, (
            f"config.PORT={settings.PORT} != vite proxy={vite}; "
            "后端起在别的端口, 前端永远连不上"
        )

    def test_three_way_alignment(self):
        """config / vite / start.sh 三处必须同值"""
        vite = _port_from(
            REPO / "frontend" / "vite.config.ts", r"target:\s*'http://localhost:(\d+)'")
        start_sh = _port_from(REPO / "start.sh", r"BACKEND_PORT=(\d+)")
        assert settings.PORT == vite == start_sh, (
            f"三处不一致: config={settings.PORT} vite={vite} start.sh={start_sh}"
        )

    def test_port_is_not_8000(self):
        """
        8000 在 Windows/WSL2 上会被 socket 权限锁 (start.sh 原文注明),
        用它会导致"看似起来了、实际前端连不上"。
        """
        assert settings.PORT != 8000, "后端端口不应是 8000"

    def test_startup_banner_warns_on_mismatch(self):
        """
        ⭐ 防线: `uvicorn --port X` 会绕过 settings, 此时横幅若只印
        settings.PORT 就会**误导排查** ("服务启动 -> :8000" 而实际在 18000)。
        必须印实际端口, 且不一致时告警 —— 这正是本项目踩过的坑。
        """
        import inspect

        from app.main import lifespan

        src = inspect.getsource(lifespan)
        assert "_shown_port" in src, "横幅应使用实际监听端口"
        assert "不一致" in src, "实际端口与 settings 不一致时应告警"

    def test_env_file_does_not_pin_8000(self):
        """
        .env 会**覆盖** config 类默认值 —— 曾因此"改了 config 却没生效"。
        这里守住 .env 里的 PORT 与 config 一致 (只校验值, 不读密钥)。
        """
        import os

        env = REPO / "backend" / ".env"
        if not env.exists():
            return  # 无 .env 时类默认值即生效
        for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line.startswith("PORT="):
                assert line.split("=", 1)[1].strip() == str(settings.PORT), (
                    ".env 的 PORT 与 settings.PORT 不一致, 会静默覆盖类默认值"
                )
        assert os.environ.get("PORT") in (None, str(settings.PORT)), \
            "环境变量 PORT 会覆盖 .env, 应与 settings.PORT 一致或未设置"

