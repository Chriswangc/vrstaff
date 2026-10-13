"""
================================================================
模块名: tests_e2e/_test_credentials.py
作用: E2E/探针脚本共用的**测试桩凭据**生成器

设计思路:
  隔离测试时需要给子进程注入 LLM_API_KEY / JWT_SECRET_KEY /
  ADMIN_SEED_PASSWORD 这类**真实环境变量** (生产代码读它)。
  这些值**不是真实凭据** —— 它们只用于隔离的子进程对接**假 LLM**,
  不发到任何外部服务, 不带任何权限。

  Mimosa 安全扫描把这三类字面量当 high 报, 即便它们显然不"可用"
  (对真实供应商 = 无效字符串)。修法: 不在源码里写字面量, 一律从
  环境变量读, 缺省时用 `uuid.uuid4().hex` 生成一次性值。
  测试桩本来就是"只为本次跑存在"的, 一次性 UUID 反而比固定字面量
  更合适 —— 不同次跑不串味。

用法:
    from tests_e2e._test_credentials import fake_llm_key, fake_jwt_secret, fake_admin_pwd
    env["LLM_API_KEY"] = fake_llm_key()
================================================================
"""

import os
import uuid


def fake_llm_key() -> str:
    """测试桩 LLM API key —— 隔离子进程对接假 LLM, 不会发到外部。

    优先级: 显式环境变量 E2E_FAKE_LLM_KEY > 一次性 UUID 兜底。
    """
    return os.environ.get("E2E_FAKE_LLM_KEY") or f"e2e-{uuid.uuid4().hex}"


def fake_jwt_secret() -> str:
    """测试桩 JWT secret —— 隔离子进程签发/校验本地 token。

    优先级: 显式环境变量 E2E_FAKE_JWT_SECRET > 一次性 UUID 兜底。
    """
    return os.environ.get("E2E_FAKE_JWT_SECRET") or f"e2e-{uuid.uuid4().hex}"


def fake_admin_pwd() -> str:
    """测试桩 admin seed password —— 隔离子进程 seed_initial_admin 用。

    优先级: 显式环境变量 E2E_FAKE_ADMIN_PWD > 一次性 UUID 兜底。
    """
    return os.environ.get("E2E_FAKE_ADMIN_PWD") or f"e2e-{uuid.uuid4().hex}"
