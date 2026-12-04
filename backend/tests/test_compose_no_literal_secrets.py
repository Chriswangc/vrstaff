"""
================================================================
守卫: compose 不得内嵌 Neo4j 字面凭据
(2026-11-04 波次二 · M4)
================================================================

历史缺陷: docker/docker-compose.yml 在三处(NEO4J_AUTH / healthcheck
cypher-shell -p / backend 的 NEOO4J_PASSWORD env)硬编码同一字面密码
—— 任何拿到仓库的人即持有图数据库凭据, 且密码轮换要同步改三处。

修复后语义: 三处一律引用 ${NEO4J_PASSWORD}, 真实值只存在
docker/.env(compose 插值)与 backend/.env(后端运行时), 两者均被
.gitignore 的 .env 规则覆盖; docker/.env.example 提供占位模板。
未设置该变量时 compose 会报 "variable not set" —— 刻意的 fail-fast。

能红证明: 把 compose 任一处还原成字面密码 → 本文件红
(登记于 scripts/dev/verify_e2e_catches_regressions.py)。
================================================================
"""

import re
from pathlib import Path

_COMPOSE = Path(__file__).parent.parent.parent / "docker" / "docker-compose.yml"


def test_neo4j_credentials_use_env_interpolation():
    src = _COMPOSE.read_text(encoding="utf-8")

    offenders: list[str] = []

    m = re.search(r"NEO4J_AUTH:\s*neo4j/(\S+)", src)
    assert m, "compose 里找不到 NEO4J_AUTH 行(结构漂移, 请更新本守卫的锚点)"
    if not m.group(1).startswith("${"):
        offenders.append(f"NEO4J_AUTH 内嵌字面密码: {m.group(1)[:4]}***")

    hc = re.search(r'cypher-shell",\s*"-u",\s*"neo4j",\s*"-p",\s*"([^"]+)"', src)
    assert hc, "healthcheck 结构漂移, 请更新本守卫的锚点"
    if not hc.group(1).startswith("${"):
        offenders.append(f"healthcheck 内嵌字面密码: {hc.group(1)[:4]}***")

    be = re.search(r"- NEO4J_PASSWORD=(\S+)", src)
    assert be, "backend 服务缺 NEOO4J_PASSWORD env, 请更新本守卫的锚点"
    if not be.group(1).startswith("${"):
        offenders.append(f"backend env 内嵌字面密码: {be.group(1)[:4]}***")

    assert offenders == [], (
        f"compose 出现字面 Neo4j 凭据 {offenders} —— "
        f"凭据只允许经 ${{NEO4J_PASSWORD}} 插值(docker/.env), 不允许进 git"
    )


def test_compose_env_example_exists():
    """docker/.env.example 必须存在: 新 clone 没有 docker/.env 时,
    compose 报 "variable not set" 的报错要能对上一个可照抄的模板。"""
    example = _COMPOSE.parent / ".env.example"
    assert example.exists(), "缺 docker/.env.example(插值变量的照抄模板)"
    assert "NEO4J_PASSWORD" in example.read_text(encoding="utf-8")
