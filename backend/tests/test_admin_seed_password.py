"""
================================================================
模块名: test_admin_seed_password.py
作用: 初始化管理员密码的配置化 — 固定密码可配, 留空则随机
级别: L0 单元测试
对应 SPEC: TDD 测试规范 — auth 初始化种子 seam
================================================================
"""




class TestSeedPasswordSource:
    """
    ⭐ 固定密码必须来自配置, 不能硬编码在源码里。
    硬编码 = 凭据进 git —— 任何拿到仓库的人都能登录 admin。
    """

    def test_config_default_is_random(self):
        """
        类默认值应为空 → 走随机密码分支 (生产安全)。

        ⚠️ 不能靠 `Settings(_env_file=None)` 断言: tests/conftest.py 会
        `load_dotenv(.env)` 把真实值灌进 os.environ, 而 pydantic-settings
        仍会从环境变量读到 —— 那样断言的是"本机配了什么", 不是"类默认是什么"。
        所以直接查字段定义。
        """
        from app.config import Settings

        assert Settings.model_fields["ADMIN_SEED_PASSWORD"].default == ""

    def test_empty_value_means_random(self, monkeypatch, tmp_path):
        """
        留空 → 必须回落到随机密码, 不能变成空密码。

        ⚠️ 这条曾经 monkeypatch 了配置却**从不调用 seed_initial_admin**,
        只对源码做 `inspect.getsource` 字符串匹配 —— 于是分支 unreachable、
        `or` 短路顺序写反、甚至整个函数被删掉, 它照样绿。
        字符串断言守不住运行时行为。这里改成**真的跑一遍**,
        再用 verify_password 反查落库的那个哈希。
        """
        from app import config
        from app.modules.admin import router as admin_mod
        from app.auth.password import verify_password

        _use_tmp_db(monkeypatch, tmp_path)
        monkeypatch.setattr(config.settings, "ADMIN_SEED_PASSWORD", "", raising=False)

        returned = admin_mod.seed_initial_admin()
        assert returned, "留空时必须生成随机密码, 不能返回空串"
        assert returned != "admin" or len(returned) > 5, \
            "随机密码应带随机后缀, 而不是裸 'admin'"

        # 落库的哈希必须能用返回的密码校验通过
        row = _fetch_admin_hash(admin_mod)
        assert row, "users 表应有一行 admin"
        assert verify_password(returned, row) is True, \
            "落库哈希必须与返回的密码匹配, 否则 admin 永远登不上"

    def test_seed_reads_config(self, monkeypatch, tmp_path):
        """配置了固定密码时, 必须用它建账号而不是随机密码"""
        from app import config
        from app.modules.admin import router as admin_mod
        from app.auth.password import verify_password

        _use_tmp_db(monkeypatch, tmp_path)
        monkeypatch.setattr(
            config.settings, "ADMIN_SEED_PASSWORD", "ConfiguredPw123", raising=False
        )

        returned = admin_mod.seed_initial_admin()
        assert returned == "ConfiguredPw123", \
            "配置了固定密码就必须用它, 不能被随机分支覆盖"
        assert verify_password(
            "ConfiguredPw123", _fetch_admin_hash(admin_mod)
        ) is True

    def test_admin_seed_password_has_a_single_source(self):
        """所有**建 admin 账号**的路径必须读同一配置项, 否则行为分叉。

        ⭐ 切片 5.5：`migrate_permissions.py`（SQLite 时代的一次性权限迁移
           脚本）随 SQLite 退役被删 ⇒ "固定两条路径"这个清单不再成立 ⇒
           改成**全仓扫描**：产品代码里每一处 `ADMIN_SEED_PASSWORD` 的**取值**
           都必须来自配置（`settings.` / `config.`）⇒ 将来有人新写一条 seed
           路径却自己另立一个来源, 都会在这里被抓到。
        ⚠️ 为什么用 AST 而不是"扫字符串": 文档字符串与日志文案里也会提到这个
           名字（app/main.py 的启动日志就提到）⇒ 扫字符串会误报。
        """
        import ast
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        sources = sorted(root.glob("app/**/*.py")) + sorted(root.glob("*.py"))
        offenders = []
        for path in sources:
            # ⚠️ 用 utf-8-sig: 个别文件带 BOM ⇒ ast.parse 会报
            #   "invalid non-printable character U+FEFF"（与本守卫无关）。
            try:
                tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            except SyntaxError:
                # 不是合法 Python 的 .py（散落的模板/临时文件）⇒ 本守卫不管它
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Attribute) or node.attr != "ADMIN_SEED_PASSWORD":
                    continue
                holder = ast.unparse(node.value)
                if "settings" in holder or "config" in holder:
                    continue
                offenders.append(f"{path.relative_to(root)}:{node.lineno}: {ast.unparse(node)}")
        assert not offenders, (
            "ADMIN_SEED_PASSWORD 必须统一从配置读 (config.settings.ADMIN_SEED_PASSWORD)，"
            f"这些地方不是: {offenders}"
        )

    def test_no_hardcoded_credential_in_source(self):
        """源码里不应出现具体密码字面量。

        ⭐ 切片 5.5：扫描范围从"两个固定文件"扩到**全部产品代码**
           （app/ + backend 根下的 .py）⇒ 原来只看两个文件, 别处写死
           密码是漏网的。
        """
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        targets = sorted(root.glob("app/**/*.py")) + sorted(root.glob("*.py"))
        for path in targets:
            src = path.read_text(encoding="utf-8")
            assert "Abc123" not in src, f"{path.relative_to(root)} 硬编码了密码字面量"


class TestExistingAdminPassword:
    """已存在账号的密码哈希是 bcrypt 存的, 且能被正确校验"""

    def test_hash_roundtrip(self):
        from app.auth.password import hash_password, verify_password

        h = hash_password("Abc123")
        assert h != "Abc123", "密码必须以哈希存储, 不能明文落库"
        assert verify_password("Abc123", h) is True
        assert verify_password("wrong", h) is False


class TestConfiguredPasswordIsNotPrintedAtStartup:
    """⭐ 2026-12-05 评审修复 (P1): 配置来的密码不许再抄进启动日志。

    启动日志会进 journal / 文件 / 日志采集器 —— 打印配置里的密钥, 等于把它抄到
    保密等级更低的地方。运维本来就知道自己配的密码。
    ⚠️ 随机生成的那条路径必须照常打印 (那是得知密码的唯一渠道) —— 所以不能简单地
      「一律不打印」。
    """

    def test_configured_password_stays_out_of_the_log(self, monkeypatch, capsys):
        from app import config
        from app import main as main_mod

        monkeypatch.setattr(config.settings, "ADMIN_SEED_PASSWORD", "Cfg-" + "Secret9", raising=False)

        main_mod._announce_seeded_admin("Cfg-" + "Secret9")

        out = capsys.readouterr().out
        assert "默认 admin 已创建" in out, "创建这件事本身仍要在启动日志里说一声"
        assert "Secret9" not in out, "配置里的密码被抄进了启动日志"

    def test_generated_password_is_still_printed(self, monkeypatch, capsys):
        from app import config
        from app import main as main_mod

        monkeypatch.setattr(config.settings, "ADMIN_SEED_PASSWORD", "", raising=False)

        main_mod._announce_seeded_admin("adminGeneratedXYZ")

        assert "adminGeneratedXYZ" in capsys.readouterr().out, (
            "随机生成的密码必须打印 —— 否则没有任何人能知道它"
        )

    def test_lifespan_announces_through_the_helper(self):
        """接线: 启动路径必须经由 _announce_seeded_admin, 不许另起一句 print。"""
        import ast
        import inspect
        import textwrap

        from app import main as main_mod

        module = ast.parse(textwrap.dedent(inspect.getsource(main_mod.lifespan)))
        printed = [
            node for node in ast.walk(module)
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "print"
        ]
        assert not any(
            "initial_pwd" in ast.unparse(node) or "initial_pwd" in ast.unparse(a)
            for node in printed for a in node.args
        ), "lifespan 里有一句 print 直接输出 initial_pwd —— 绕过了 _announce_seeded_admin"
        assert any(
            isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_announce_seeded_admin"
            for node in ast.walk(module)
        )


def _source_of(fn) -> str:
    import inspect

    return inspect.getsource(fn)


def _use_tmp_db(monkeypatch, tmp_path):
    """把 admin 模块的写入**隔离**在测试库里, 不碰生产库。

    ⭐ 切片 5.5：SQLite 已整体退役 ⇒ 隔离改成**换库**（`PG_DSN` 指向
    `<生产库名>_test`，由 `tests/conftest.py` 在 import 期注入到
    **环境变量**）⇒ "库文件路径"这个概念不存在了 ⇒ 这里**不再改任何路径**。

    ⚠️ 为什么不能在测试里改 `settings.PG_DSN`:
      → conftest 每个用例前后都会清掉 sys.modules 里的 app.* ⇒ 打在旧
        settings 实例上的补丁会随旧实例一起消失 ⇒ 重新 import 的
        app.config 又拿回 .env 里的生产 DSN（2026-09-29 污染事故的形态）。
      → **环境变量**才是跨实例生效的注入点（pydantic-settings：env 优先于 .env）。

    ⇒ 所以这个 helper 现在的职责从"改路径"变成"**验证隔离仍然生效**"：
      admin 的写入口（seed_initial_admin）落进哪个库，必须当场问连接本身。
    """
    from app.modules.admin import router as admin_mod

    conn = admin_mod._conn()
    try:
        row = conn.execute("SELECT current_database()").fetchone()
    finally:
        conn.close()
    db_name = str(row[0]) if row else ""
    assert db_name.endswith("_test") or "_test_" in db_name, (
        f"admin 的连接落在 {db_name!r} 而不是测试库（应以 '_test' 结尾或含 '_test_' 段）⇒ "
        "seed_initial_admin 会把 admin 账号写进生产库"
    )
    # 形参保留: 既有测试签名不改（tmp_path 在 PG 时代不再有对应物）
    return tmp_path


def _fetch_admin_hash(admin_mod) -> str | None:
    """直读 users 表拿 admin 的哈希 —— 不走 seed 的返回值, 验证真实落库结果"""
    conn = admin_mod._conn()
    try:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE username='admin'"
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()
