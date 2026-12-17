"""
================================================================
模块名: app/packs/runtime.py
作用: **当前激活包**的运行时解析（包 id / 存储命名空间 / 集合名）
================================================================
设计思路:
  1. ⭐ 一次部署一个包（规约决策 42/48）：切包要重启 ⇒ 激活包是**启动期常量**，
     不是请求期参数。本模块把"当前包"缓存成进程级单例。

  2. ⭐ 但**取包的过程必须是纯函数接缝**（`loader.load_pack`）——
     守卫要能造两个夹具包对比（"切包不串味"就是这么测的），
     所以"读目录 → 校验 → 得到 Pack"与"用哪个包"分成两层：
       · `loader.load_pack(dir)` = 纯函数接缝（可测）
       · `runtime.get_active_pack()` = 运行时单例（产品用）

  3. ⭐ 存储命名空间**只在这里**与 `app/packs/storage.py` 汇合：
     别的模块问 "documents 集合叫什么" 只问 runtime，
     不会各自拼字符串 —— 两处各拼一次迟早漂移，
     而漂移的后果是"两个包的数据互相可见"（那种错不会报错）。
================================================================
"""

from __future__ import annotations

import os

from app.packs.loader import assert_valid_pack, load_pack
from app.packs.models import Pack
from app.packs.storage import collection_name, pack_paths

#: 缓存的激活包与其解析出来的根目录（`None` = 还没加载过）
_ACTIVE_PACK: Pack | None = None
_ACTIVE_ROOT: str = ""


def get_active_pack() -> Pack:
    """当前激活的领域包（进程级单例）。

    ⚠️ **失败即抛**：包加载/校验失败 = 进程起不来（ADR-0006 决定 2）。
       这里绝不静默回落到默认包 —— 那会让"配错了包"这件事**没有任何症状**。

    ⚠️ 缓存键取自 `VRSTAFF_DOMAIN_PACK`（环境变量优先），
       而不是 `settings.VRSTAFF_DOMAIN_PACK`：
       `settings` 是 import 期快照，改它不会触发重新解析；
       测试要能在一个进程里换包（造夹具包对比"切包不串味"）。
    """
    global _ACTIVE_PACK, _ACTIVE_ROOT

    pack_dir = (
        os.environ.get("VRSTAFF_DOMAIN_PACK")
        or os.environ.get("DOMAIN_PACK")
        or _default_pack_dir()
    )
    root = _resolved_root(pack_dir)
    if _ACTIVE_PACK is not None and _ACTIVE_ROOT == root:
        return _ACTIVE_PACK

    # `load_pack` 返回 PackErrors 时必须致命 —— assert_valid_pack 就是那个
    # "把字段级错误变成致命错误"的入口（ADR-0006 决定 2）。
    _ACTIVE_PACK = assert_valid_pack(load_pack(pack_dir))
    _ACTIVE_ROOT = root
    return _ACTIVE_PACK


def reset_active_pack() -> None:
    """丢弃缓存的激活包（仅测试用：换包后要重新解析）。"""
    global _ACTIVE_PACK, _ACTIVE_ROOT
    _ACTIVE_PACK = None
    _ACTIVE_ROOT = ""


def _default_pack_dir() -> str:
    """默认包目录（来自 `settings.VRSTAFF_DOMAIN_PACK`，缺省 `packs/equipment_ops`）。"""
    from app.config import settings

    return settings.VRSTAFF_DOMAIN_PACK


def _resolved_root(pack_dir: str) -> str:
    """把包目录解析成绝对路径（与 loader 的解析口径一致）。

    ⚠️ 用 loader 自己的 `_resolve_root` 而不是自己拼 ——
       两处各写一份解析规则，迟早有一处漏掉"相对仓库根"这一路。
    """
    from app.packs.loader import _resolve_root

    return str(_resolve_root(pack_dir))


def active_pack_id() -> str:
    """当前包的 id（存储命名空间的键）。"""
    return get_active_pack().id


def active_collection(base: str) -> str:
    """当前包下的 Milvus 集合名（如 `it_support__documents`）。

    ⛔ **已随 Milvus 退役**：切片 5 之后向量库定位单位是 `(pack_id, collection)`
    复合键，**不再有集合名拼接**（集合名只表达"哪一类语料"，不参与隔离）。
    ⇒ 本函数**仅为兼容保留**，生产路径已无调用点
    （唯一残留调用点是 tests/ 里 `patch("app.packs.runtime.active_collection", ...)`
    —— 直接删函数会让那些 patch 抛 AttributeError ⇒ 测试从"红"变成"报错"）。
    """
    return collection_name(active_pack_id(), base)


def active_paths(data_root: str) -> dict[str, str]:
    """当前包下的路径（sqlite / checkpoint / bm25 / uploads / fingerprint）。"""
    root = data_root.rstrip("/\\")
    return {k: str(v) for k, v in pack_paths(root, active_pack_id()).items()}
