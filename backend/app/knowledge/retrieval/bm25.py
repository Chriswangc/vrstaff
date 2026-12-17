"""
================================================================
模块名: bm25.py
作用: BM25 关键词检索 — rank_bm25 + jieba 分词，进程内实现

设计思路:
  1. 为什么需要 BM25（已有向量检索）？
     → 向量检索理解"语义"（网关≈gateway），但对精确词弱（错误码 ERR-SYS5001
        这类专有 token 会被平均化，召回差）
     → BM25 精确匹配关键词，错误码/系统名/工单号这类查询靠它兜底
     → 两者互补：向量管"意思像"，BM25 管"字面命中"
  2. 为什么进程内实现而非独立服务？
     → BM25 是纯 CPU 词法算法，38 条 FAQ 的索引内存 <1MB，查询 <1ms
     → 独立服务反而增加运维成本，没有收益
  3. 中文分词: jieba（rank_bm25 不自带分词，必须先切词）
     → 停用词过滤: "的/是/了/在/和/与/或" 等高频虚词不参与匹配
     → 自定义词典: ERR-SYS5001 / TKT-2024001 等专有 token 不被 jieba 拆开
  4. 索引生命周期: seed_data 构建后 JSON 持久化, 运行时懒加载。
     ⚠️ 持久化只存 {ids, texts, names}, 载入时经 build() 确定性重建 BM25 对象 ——
        不用 pickle: 反序列化不可信文件可触发任意代码执行, 而这里需要的
        信息 (id + 文本 + 展示名) 本来就是纯数据; 旧 pickle 文件加载会失败, 按
        get_bm25 的降级路径报错并提示重新 seed。
        names 是 format 3 新增（引用溯源展示名, 见 source_names.py）;
        format 2 的旧索引仍可载入, 只是标题退化为空并 warn。
================================================================
"""

import json
import logging
import re
import tempfile
from pathlib import Path

import jieba
from rank_bm25 import BM25Okapi

from app.config import settings

logger = logging.getLogger(__name__)

# 停用词 (高频虚词/标点, 不贡献语义匹配)
_STOPWORDS = frozenset({
    '的', '是', '了', '在', '和', '与', '或', '也', '都', '就', '不', '有',
    '为', '对', '到', '从', '把', '被', '让', '使', '给', '向', '于', '以',
    '及', '等', '这', '那', '其', '之', '而', '则', '可', '需', '应', '请',
    '我', '你', '他', '她', '它', '们', '个', '中', '上', '下', '里', '外',
    '一个', '一些', '什么', '怎么', '如何', '为什么', '可以', '需要', '想要',
    '吗', '呢', '吧', '啊', '哦', '嗯', '哈', '嘛', '呀',
    ' ', '\t', '\n', '\r',
})

# 专有 token 正则 (不被 jieba 拆开, 整体保留)
_PROPRIETARY_PATTERN = re.compile(r'(ERR-[A-Z]+-\d+|ERR-[A-Z]+\d+|TKT-\d+|doc_\w+)')


def _init_jieba_dict():
    """添加自定义词典, 确保专有 token 不被拆开

    使用 suggest_freq 而非 add_word (兼容性更好, 不会被 jieba 拆开已有词)
    """
    # 常见错误码前缀 + 系统名 (调高频率, 确保不被拆分)
    proprietary_tokens = [
        'ERR-SYS', 'ERR-DB', 'ERR-AUTH', 'ERR-API', 'ERR-OPS',
        'TKT-2024', 'TKT-2025', 'TKT-2026',
        '支付网关', '订单中心', '用户中心', '配置中心', '消息队列',
        'CI-CD', '支付回调', '订单状态机', 'DB连接池',
    ]
    for token in proprietary_tokens:
        try:
            jieba.suggest_freq(token, tune=True)
        except Exception:
            pass  # jieba 未初始化时忽略, lcut 会自动初始化


# 延迟初始化 (jieba 首次调用时自动初始化, suggest_freq 在 lcut 后生效)
try:
    _init_jieba_dict()
except Exception:
    pass


def _tokenize(text: str) -> list[str]:
    """中文分词（jieba 切词 + 停用词过滤 + 专有 token 保护）"""
    # 先提取专有 token, 避免被 jieba 拆开
    proprietary_tokens = _PROPRIETARY_PATTERN.findall(text)
    # 将专有 token 替换为占位符, jieba 不会拆开占位符
    masked = _PROPRIETARY_PATTERN.sub(' ', text)
    # jieba 分词 + 停用词过滤
    tokens = [t for t in jieba.lcut(masked) if t.strip() and t not in _STOPWORDS]
    # 加回专有 token
    tokens.extend(proprietary_tokens)
    return tokens


class BM25Index:
    """
    BM25 倒排索引

    用法:
        # 构建（seed 阶段）
        index = BM25Index()
        index.build([{"id": "faq_0", "text": "问题+答案文本"}, ...])
        index.save(path)

        # 查询（运行阶段）
        index = BM25Index.load(path)
        results = index.search("ERR-SYS5001 怎么处理", top_k=5)
    """

    def __init__(self):
        self.ids: list[str] = []
        self.texts: list[str] = []
        # 引用溯源展示名, 与 ids/texts **逐位对齐**（构建期由
        # source_names.derive_source_name 从同一份 metadata 派生, 保证
        # 与向量路同名 —— 见该模块 docstring 的事故说明）。
        # 早于 format 3 的索引没有这个字段, 载入时回落为全 ""。
        self.names: list[str] = []
        self._bm25: BM25Okapi | None = None

    def build(self, entries: list[dict]):
        """
        构建索引

        参数:
            entries: [{"id": ..., "text": ..., "name": ...}, ...]
            text 建议与 ChromaDB faqs 集合一致（question + answer）
            name 可选 —— 引用展示名, 缺省 ""（保持旧调用方行为不变）
        """
        self.ids = [e["id"] for e in entries]
        self.texts = [e["text"] for e in entries]
        # `(e.get("name") or "")`: 同 §11.2 —— 键存在值为 None 时
        # get 的默认值不生效, 下游 .strip() 会直接炸。
        self.names = [(e.get("name") or "") for e in entries]
        corpus = [_tokenize(t) for t in self.texts]
        self._bm25 = BM25Okapi(corpus) if corpus else None

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        """
        关键词检索

        返回:
            [{"id", "text", "score", "name"}, ...] 按分数降序，过滤零分文档
            （query 词不在语料中时分数全 0，过滤后返回空列表）
        """
        if self._bm25 is None:
            return []

        scores = self._bm25.get_scores(_tokenize(query))
        # 按分数降序取 top_k，过滤 score<=0（无词面命中的文档）
        ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        results = []
        for i in ranked[:top_k]:
            if scores[i] > 0:
                results.append({
                    "id": self.ids[i],
                    "text": self.texts[i],
                    "score": float(scores[i]),
                    # ⚠️ 越界防御: names 与 ids 理论同长, 但索引可能来自
                    # 手工拼装的 format 2 文件或旧对象, 不能让它把检索打挂
                    "name": self.names[i] if i < len(self.names) else "",
                })
        return results

    def save(self, path: str):
        """持久化索引（JSON: ids + texts + names, 载入时确定性重建）。

        format 3 = 新增 names（引用展示名）。
        format 2 = 只有 ids + texts，仍然**可以**载入（回落成空名）——
        故意不做破坏性升级: 现网索引不必立刻重建就能继续跑, 只是引用
        标题暂时退化, 且 load() 会 warn 提示跑 seed。
        """
        if ".." in Path(path).parts:
            raise ValueError(f"BM25 索引路径不允许包含 ..: {path}")
        target = Path(path).resolve()
        config_root = str(Path(settings.BM25_INDEX_PATH).resolve().parent)
        # ⚠️ tempdir 也要 resolve：macOS 上 gettempdir() 返回 `/var/folders/…`，
        #   而 Path(...).resolve() 得到 `/private/var/folders/…` ⇒ 不 resolve 会
        #   把合法的临时目录索引误判成越界（同一目录两种写法）。
        temp_root = str(Path(tempfile.gettempdir()).resolve())
        if not (
            str(target).startswith(config_root)
            or str(target).startswith(temp_root)
        ):
            raise ValueError(
                f"BM25 索引路径不在允许目录内 (仅限配置目录 / 系统临时目录): {path}"
            )
        # ⚠️ 写前对齐校验: names 与 ids 不等长 = build() 被绕过或对象被手工
        # 改过。这正是 AGENTS.md §14.1 说的"写进去了不等于写对了" ——
        # 与其写出一个能 load 但取名全错位的文件，不如当场拒写。
        if len(self.names) != len(self.ids):
            raise ValueError(
                f"BM25 索引 names/ids 不等长 (names={len(self.names)} "
                f"ids={len(self.ids)}), 拒绝写入错位索引"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "format": 3,
            "ids": self.ids,
            "texts": self.texts,
            "names": self.names,
        }
        target.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

    @classmethod
    def load(cls, path: str) -> "BM25Index":
        """从 JSON 文件加载索引并确定性重建 BM25。

        为什么重建而不是反序列化对象: BM25Okapi 的全部状态都由
        (ids, texts) 经 _tokenize 决定, 重建结果与 build 时逐位一致;
        这样持久化文件是纯数据 (JSON), 没有"加载即执行"的字节码面。
        旧 pickle 文件会在这里抛错, 由 get_bm25 的降级路径报错并提示重新 seed。

        format 2 (无 names) 仍然可载入: names 回落为 [""] * len(ids) 并 warn。
        降级必须可观测 —— 否则就成了"引用标题空着但没人知道要跑 seed"。
        """
        if ".." in Path(path).parts:
            raise ValueError(f"BM25 索引路径不允许包含 ..: {path}")
        target = Path(path).resolve()
        config_root = str(Path(settings.BM25_INDEX_PATH).resolve().parent)
        # ⚠️ tempdir 也要 resolve：macOS 上 gettempdir() 返回 `/var/folders/…`，
        #   而 Path(...).resolve() 得到 `/private/var/folders/…` ⇒ 不 resolve 会
        #   把合法的临时目录索引误判成越界（同一目录两种写法）。
        temp_root = str(Path(tempfile.gettempdir()).resolve())
        if not (
            str(target).startswith(config_root)
            or str(target).startswith(temp_root)
        ):
            raise ValueError(
                f"BM25 索引路径不在允许目录内 (仅限配置目录 / 系统临时目录): {path}"
            )
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "ids" not in data or "texts" not in data:
            raise ValueError(
                f"BM25 索引文件格式不合法 (期望 JSON format>=2, 含 ids/texts): {path}"
            )
        ids = data["ids"]
        texts = data["texts"]
        names = data.get("names")
        if names is None:
            # format 2: 引用展示名缺失。检索**照常工作**, 只是引用标题
            # 暂时为空 —— 所以是 warning 而不是 error（约定 #14: 降级不破坏）。
            logger.warning(
                "[bm25] 索引为 format 2 (无 names, %d 条): 引用来源标题将退化"
                "为技术标签。请跑一次 seed 重建索引以恢复溯源显示。",
                len(ids),
            )
            names = [""] * len(ids)
        elif len(names) != len(ids):
            # 有 names 但对不齐 = 文件被截断或手工改坏, 这种"半个真相"
            # 比没有真相更危险, 直接拒载。
            raise ValueError(
                f"BM25 索引 names/ids 不等长 (names={len(names)} ids={len(ids)}): {path}"
            )
        index = cls()
        entries = [
            {"id": doc_id, "text": text, "name": name}
            for doc_id, text, name in zip(ids, texts, names, strict=False)
        ]
        index.build(entries)
        return index


# ============================================================
# 进程级单例（懒加载）
# ============================================================

_bm25_index: BM25Index | None = None


def get_bm25() -> BM25Index:
    """
    获取 BM25 索引单例

    索引文件不存在时返回空索引（检索降级为纯向量路，不中断）。

    ⚠️ 降级必须可观测: 原来只 print 一行, 而 hybrid_retrieve 只看"这路有没有
    结果" —— 索引缺失表现为"BM25 无命中", 会被归类成**正常无命中**。
    但 BM25 是关键词路的唯一来源 (错误码/工单号全靠它), 索引没了等于
    这条路彻底废掉, 属于故障而非没命中。降级是必要的, 静默才是 bug。
    """
    global _bm25_index
    if _bm25_index is None:
        try:
            _bm25_index = BM25Index.load(settings.BM25_INDEX_PATH)
        except FileNotFoundError:
            logger.error(
                "[bm25] 索引文件不存在: %s —— BM25 路已完全失效, "
                "关键词检索 (错误码/工单号) 将无结果。请先运行 seed 重建索引。",
                settings.BM25_INDEX_PATH,
            )
            _bm25_index = BM25Index()
        except Exception as e:
            logger.error("[bm25] 索引加载失败: %s —— BM25 路已完全失效: %s",
                         type(e).__name__, e)
            _bm25_index = BM25Index()
    return _bm25_index


def invalidate_bm25_cache() -> None:
    """
    清掉进程内单例, 让下次 get_bm25() 重新从磁盘加载。

    ⚠️ 为什么必须有这个口子: 索引**写**进磁盘不等于运行中的进程**读得到**。
    `_bm25_index` 是模块级缓存, 导入流水线重建索引后若不失效,
    本进程仍拿着重建前的旧对象 —— 于是用户刚导入的文档在本进程里
    永远召不回, 要重启后端才生效。表现为"导入成功了但检索不到",
    且没有任何报错 (BM25 只是"无命中", 会被降级链当成正常情况)。
    """
    global _bm25_index
    _bm25_index = None
