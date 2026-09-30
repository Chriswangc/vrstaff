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

    def test_startup_banner_warns_on_mismatch(self, monkeypatch, capsys):
        """
        ⭐ 防线: `uvicorn --port X` 会绕过 settings, 此时横幅若只印
        settings.PORT 就会**误导排查** ("服务启动 -> :8000" 而实际在 18000)。

        ⚠️ 这条曾经是对 lifespan 源码做 `inspect.getsource` + 两个字符串
        grep (`"_shown_port" in src` / `"不一致" in src`), 于是那段逻辑
        整体是死代码也照样绿 —— 它当时写的是
        `getattr(app, "servers", [])`, 而 lifespan 的 `app` 是 FastAPI 实例,
        Starlette 从不设 `servers` 属性, getattr 恒返回 []。
        **对源码 grep 守不住运行时行为**, 这里改成真的调用一次并看输出。
        """
        import asyncio
        import sys

        from app import config
        from app.main import lifespan

        monkeypatch.setattr(
            sys, "argv",
            ["uvicorn", "app.main:app", "--port", "9999"], raising=False)
        # 让"实际端口 != settings.PORT"这个场景成立
        monkeypatch.setattr(config.settings, "PORT", 18000, raising=False)

        async def _drive():
            async with lifespan(object()):
                pass

        try:
            asyncio.run(_drive())
        except Exception:
            pass  # lifespan 里其他初始化失败不影响横幅断言

        out = capsys.readouterr().out
        assert "服务启动" in out
        assert ":9999" in out, f"横幅必须印实际端口 9999, 实际输出: {out!r}"
        assert "不一致" in out, "实际端口与 settings 不一致时必须告警, 否则会误导排查"

    def test_banner_falls_back_to_settings_port(self, monkeypatch, capsys):
        """没传 --port 时回落 settings.PORT, 不该把 None 印进 URL"""
        import asyncio
        import sys

        from app import config
        from app.main import lifespan

        monkeypatch.setattr(sys, "argv", ["uvicorn", "app.main:app"], raising=False)
        monkeypatch.setattr(config.settings, "PORT", 18000, raising=False)
        monkeypatch.delenv("PORT", raising=False)

        async def _drive():
            async with lifespan(object()):
                pass

        try:
            asyncio.run(_drive())
        except Exception:
            pass

        out = capsys.readouterr().out
        assert f":{config.settings.PORT}" in out, f"应回落 settings.PORT: {out!r}"
        assert "None" not in out

    def test_env_file_does_not_pin_8000(self):
        """
        .env 会**覆盖** config 类默认值 —— 曾因此"改了 config 却没生效"。
        这里守住 .env 里的 PORT 与 config 一致 (只校验值, 不读密钥)。
        """
        env = REPO / "backend" / ".env"
        if not env.exists():
            return  # 无 .env 时类默认值即生效
        for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line.startswith("PORT="):
                assert line.split("=", 1)[1].strip() == str(settings.PORT), (
                    ".env 的 PORT 与 settings.PORT 不一致, 会静默覆盖类默认值"
                )

    def test_env_example_port_matches(self):
        """
        ⚠️ .env.example 曾经因为编码损坏(GBK 保存 + BOM + 注释吞行尾换行),
        `PORT=18000` 整行被拖进上一行的注释里 —— 用户照抄它建 .env,
        PORT 静默落回类默认值。这里守住模板文件本身。
        """
        example = REPO / "backend" / ".env.example"
        assert example.exists(), "应保留 .env.example 作为配置模板"
        raw = example.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), (
            ".env.example 不应有 UTF-8 BOM —— 部分工具读第一行会带上 BOM"
        )
        text = raw.decode("utf-8")  # 编码损坏会在这里直接抛
        port_lines = [
            ln for ln in text.splitlines()
            if ln.strip().startswith("PORT=") and not ln.strip().startswith("#")
        ]
        assert port_lines, ".env.example 里应有可用的 PORT 赋值行"
        assert port_lines[0].split("=", 1)[1].strip() == str(settings.PORT), (
            f".env.example 的 PORT 与 settings.PORT({settings.PORT}) 不一致"
        )

