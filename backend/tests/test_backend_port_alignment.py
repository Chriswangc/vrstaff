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
   (localhost:3100/api → vite 代理 → 后端), 而不是直连后端端口。
"""

import pathlib
import re

import pytest
from app.config import settings

REPO = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _isolate_data_dirs(tmp_path, monkeypatch):
    """把 lifespan 会 mkdir 的数据目录全部指向临时路径。

    ⭐ 为什么必须做: 本文件下面的横幅测试会真的跑一遍 `app.main.lifespan`,
       而 lifespan 开头就是把 UPLOAD_DIR / MODELS_DIR
       逐个 mkdir。conftest 的 `_isolate_runtime_paths` 只管 UPLOAD_DIR,
       **MODELS_DIR 不管**; 再叠加任何对 settings 的 mock,
       `Path(<MagicMock>)` 会被字符串化成字面量
       "MagicMock", 于是在 backend/ 下长出一棵
       `MagicMock/settings.MODELS_DIR/...` 空目录树。

       那不是被测行为, 是测试自己制造的污染 —— 每跑一次留一身。

    ⭐ 切片 5.5：SQLite 已退役 ⇒ 这里**不再**有 SQLITE_PATH;
       改守 config 现在真正派生的 4 条路径字段（顺带把 BM25 索引与
       工作区也圈进临时目录，免得某个用例把产物写到生产数据根）。
    """
    for attr in ("UPLOAD_DIR", "MODELS_DIR", "WORKSPACE_DIR", "BM25_INDEX_PATH"):
        monkeypatch.setattr(settings, attr, str(tmp_path / attr.lower()), raising=False)


def _port_from(path: pathlib.Path, pattern: str) -> int | None:
    text = path.read_text(encoding="utf-8")
    m = re.search(pattern, text)
    return int(m.group(1)) if m else None


def _vite_target_line() -> str:
    """vite.config.ts 里声明 /api 代理 target 的那一行(原样返回)。"""
    text = (REPO / "frontend" / "vite.config.ts").read_text(encoding="utf-8")
    for line in text.splitlines():
        if "target:" in line and "localhost" in line:
            return line.strip()
    return ""


def _vite_default_port() -> int | None:
    """提取 vite 代理的**默认**后端端口。

    同时认两种写法(2026-10-10 加第二种):
      1. 裸字面量   `target: 'http://localhost:18000'`
      2. env 覆盖   `target: process.env.VITE_E2E_BACKEND || 'http://localhost:18000'`
         (浏览器级 E2E 需要把代理指向隔离后端, 见 docs/e2e-testing.md §10)

    ⚠️ 原来只认 (1), 于是 (2) 出现后守卫**静默失效**(提取出 None),
       三处对齐检查从此形同虚设 —— 它看起来还在跑, 实际已经不比对端口了。
    """
    return _port_from(
        REPO / "frontend" / "vite.config.ts", r"http://localhost:(\d+)"
    )


class TestPortsAligned:
    def test_config_port_matches_start_sh(self):
        start_sh = _port_from(REPO / "start.sh", r"BACKEND_PORT=(\d+)")
        assert start_sh is not None, "start.sh 应声明 BACKEND_PORT"
        assert settings.PORT == start_sh, (
            f"config.PORT={settings.PORT} != start.sh BACKEND_PORT={start_sh}; "
            "不一致会导致按 config 起后端时前端连不上"
        )

    def test_config_port_matches_vite_proxy(self):
        vite = _vite_default_port()
        assert vite is not None, (
            "vite.config.ts 应声明 proxy target 的**默认端口** —— "
            f"当前正则没匹配到。目标行应形如:\n"
            f"    target: process.env.VITE_E2E_BACKEND || 'http://localhost:18000',\n"
            f"    或裸字面量 target: 'http://localhost:18000',"
            f"实际内容:\n{_vite_target_line()}"
        )
        assert settings.PORT == vite, (
            f"config.PORT={settings.PORT} != vite proxy 默认={vite}; "
            "后端起在别的端口, 前端永远连不上"
        )

    def test_three_way_alignment(self):
        """config / vite / start.sh 三处必须同值"""
        vite = _vite_default_port()
        start_sh = _port_from(REPO / "start.sh", r"BACKEND_PORT=(\d+)")
        assert settings.PORT == vite == start_sh, (
            f"三处不一致: config={settings.PORT} vite={vite} start.sh={start_sh}"
        )

    def test_vite_proxy_env_override_is_optional(self):
        """代理目标允许 env 覆盖(E2E 用), 但**默认值必须是 18000**。

        ⚠️ 这条守卫最初只认字面量 `target: 'http://localhost:18000'`,
           于是把代理改成 `process.env.X || 'http://localhost:18000'`
           (为了浏览器级 E2E 能指向隔离后端)之后, 它**静默失效** ——
           正则匹配不到 → 提取出 None → 三处对齐检查失去意义。
           守卫失效比没有守卫更糟: 它看起来还在跑。
        """
        line = _vite_target_line()
        assert "VITE_E2E_BACKEND" in line or re.search(
            r"target:\s*'http://localhost:\d+'", line
        ), f"vite proxy target 行无法识别: {line!r}"
        # env 覆盖存在时, 必须仍带一个 http://localhost:<port> 的默认值
        if "VITE_E2E_BACKEND" in line:
            assert re.search(r"'http://localhost:\d+'", line), (
                f"env 覆盖时必须保留默认端口字面量(守卫依赖它): {line!r}"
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

