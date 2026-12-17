"""
================================================================
模块名: app/knowledge/chunking/registry.py
作用: 分块策略注册与装载（启动期校验，fail fast）
================================================================
设计思路:
  1. ⭐ **不参与任何静默降级**。策略名写错 / 策略实现违反契约 =
     配置错误, 必须**启动即失败**。若"加载失败就回落到默认策略",
     用户改 CHUNK_STRATEGY=recursivex 后会以为"策略没生效",
     实际跑的还是 sliding_window —— 而检索质量的差异极难归因,
     最终表现为一堆人排查"为什么换了分块策略召回反而变差"。
     （与 domain/loader 的 fail fast 同一原则。）

  2. 装载时做**冒烟校验**: 用一段探针文本跑一次 split, 检查四条契约
     (见 base.ChunkStrategy docstring)。契约违反要在启动期炸,
     而不是等第一份文档导入时静默损坏全库。

  3. @lru_cache 单例: 策略对象无状态且构造有开销(读 config), 请求期复用。

运行方式:
  python -m app.knowledge.chunking.registry      # 打印当前策略 + 冒烟自检结果
================================================================
"""

import logging
from functools import lru_cache

from app.knowledge.chunking.base import VALID_UNITS, ChunkStrategy
from app.config import settings

logger = logging.getLogger(__name__)

DEFAULT_STRATEGY = "sliding_window"


def _load_strategy(name: str) -> ChunkStrategy:
    """按名字构造策略实例（延迟导入，避免包初始化时的循环依赖）"""
    if name == "sliding_window":
        from app.knowledge.chunking.strategies.sliding_window import SlidingWindowStrategy

        return SlidingWindowStrategy()
    if name == "recursive":
        from app.knowledge.chunking.strategies.recursive import RecursiveChunkStrategy

        return RecursiveChunkStrategy()
    raise ValueError(
        f"未知的分块策略 {name!r}。可用策略: {', '.join(available_strategies())}"
    )


def available_strategies() -> tuple[str, ...]:
    """已注册的策略名（唯一真相源, 供报错信息与管理页展示）"""
    return ("sliding_window", "recursive")


_PROBE = (
    "第一段讲的是配置项。\n\n"
    "第二段讲的是排障流程。需要先看日志，再判断是不是环境问题。"
)


def validate_strategy(strategy: ChunkStrategy) -> None:
    """启动期冒烟校验：违反契约即抛异常（不降级）

    校验四条:
      1. 返回 list[Chunk]，且 index 从 0 连续
      2. 纯文本（不是对象 / bytes / None）
      3. 纯空白输入 → []
      4. **无统一前缀**（RRF 去重 key 是 content[:100]，统一前缀会让 N 块塌成 1 块）
    """
    if not isinstance(getattr(strategy, "name", None), str) or not strategy.name:
        raise ValueError("分块策略必须声明非空 name")

    if not callable(getattr(strategy, "split", None)):
        raise ValueError(f"分块策略 {strategy.name!r} 未实现 split()")

    # 契约 3: 空白输入
    if strategy.split("") != [] or strategy.split("   \n  ") != []:
        raise ValueError(
            f"分块策略 {strategy.name!r} 违反契约: 空白输入必须返回 [] "
            "（返回空块会被 embedding 成无语义向量, 表现为'命中了但什么都没说'）"
        )

    chunks = strategy.split(_PROBE)
    # 契约 1
    # ⚠️ 必须用**结构检查**而非 isinstance(c, Chunk): tests/conftest.py 的
    #    _reset_app_modules 每个测试前后清空 sys.modules 里的 app.*, 于是
    #    registry 持有的 Chunk 类与策略模块新 import 出来的 Chunk 类
    #    **是两个不同的类对象**, isinstance 恒为 False。
    #    更本质的原因: 契约是 Protocol, 按结构验证才是对的校验方式 ——
    #    任何满足 shape 的对象都合法, 不该被"必须是我 import 的那个类"绑死。
    if not isinstance(chunks, list):
        raise ValueError(
            f"分块策略 {strategy.name!r} 违反契约: split() 必须返回 list"
        )
    if not all(hasattr(c, "text") and hasattr(c, "index") for c in chunks):
        raise ValueError(
            f"分块策略 {strategy.name!r} 违反契约: 每个分块必须有 .text 与 .index"
        )
    if [c.index for c in chunks] != list(range(len(chunks))):
        raise ValueError(
            f"分块策略 {strategy.name!r} 违反契约: Chunk.index 必须从 0 连续递增"
        )
    # 契约 2
    if not all(isinstance(c.text, str) and c.text.strip() for c in chunks):
        raise ValueError(
            f"分块策略 {strategy.name!r} 违反契约: Chunk.text 必须是非空纯文本"
        )
    # 契约 4
    if len(chunks) >= 2 and len({c.text[:100] for c in chunks}) == 1:
        raise ValueError(
            f"分块策略 {strategy.name!r} 违反契约: 所有块前 100 字符相同 —— "
            "疑似给每块加了统一前缀。RRF 去重 key 就是 content[:100], "
            "N 块会塌成 1 块, 检索多样性归零"
        )


@lru_cache(maxsize=1)
def get_strategy() -> ChunkStrategy:
    """返回当前配置指定的策略单例。

    ⚠️ fail fast: 配置错误直接抛, **不**回落到默认策略。理由见模块 docstring 1。
    """
    name = getattr(settings, "CHUNK_STRATEGY", DEFAULT_STRATEGY)

    unit = getattr(settings, "CHUNK_SIZE_UNIT", "char")
    if unit not in VALID_UNITS:
        raise ValueError(
            f"CHUNK_SIZE_UNIT={unit!r} 非法, 合法值: {', '.join(VALID_UNITS)}"
        )

    strategy = _load_strategy(name)
    validate_strategy(strategy)
    logger.info(
        "[chunking] 策略=%s size=%s%s overlap=%s",
        strategy.name, settings.CHUNK_SIZE, unit, settings.CHUNK_OVERLAP,
    )
    return strategy


def reset_cache() -> None:
    """测试用: 清空策略单例缓存（改配置后需重载）"""
    get_strategy.cache_clear()


if __name__ == "__main__":  # pragma: no cover - 手工自检入口
    s = get_strategy()
    print(f"当前策略: {s.name}")
    print(f"可用策略: {', '.join(available_strategies())}")
    for c in s.split(_PROBE):
        print(f"  [{c.index}] {c.text}")
