"""
================================================================
模块名: app/agent/validation/evidence_check.py
作用: 证据编号核对 —— 答案里引用的规程 / 手册 / 案例编号（及其章节）必须在包知识文档里有出处
级别: L4 · 智能体层（出口确定性校验的一检）
对应 SPEC: specs/agent-quality-loop-spec.md §4.1 M1-a（决策 D1 / D2）
================================================================

设计思路:
  1. ⭐ 为什么需要: 工业问答里「编造一个看起来很像的标准编号」是头号幻觉形态 ——
     一个不存在但格式正确的编号读起来与真编号毫无区别, 而既有出口校验只核
     `[n]` 引用下标, 从不验证「这份规程存在吗 / 这一章存在吗」。
  2. ⭐ 合法集合**从包派生**（决策 D1）: 文档编号 = 包知识目录里文件名的前缀
     （`XXX-001_标题.md` → `XXX-001`）, 来源与导入器同一份
     （`app.packs.docindex.pack_documents`）⇒ 换包零改动, 产品代码里没有包字面量。
  3. ⭐ 候选形态也**从合法编号派生**: 数字串 → `\\d+`, 大写字母串 → `[A-Z]+`
     ⇒ 只识别「长得像本包编号」的 token; 两段式资产号等不会被误当证据。
  4. ⭐ 判定只有**一份实现**（决策 D2）: 黄金集数据校验
     （`tests/test_equipment_golden_set.py`）与运行时出口都调这里 ——
     判据两份必然漂, 漂了的后果是「测试认为有出处、出口认为没有」。
  5. ⚠️ 取不到合法集合 ⇒ `applicable=False` 且 `reason` 可见 —— 不是绿。
  6. ⚠️ 章节尾注（`§1.2`）按标题 / 条款行号核; 标签尾注只认「案例一 / 第三条」这类
     序数标签, 其它紧跟的普通词不核（自由文本里那不是证据的一部分, 核它只会误报）。

运行方式:
    from app.agent.validation.evidence_check import known_evidence, check_evidence
    r = check_evidence("依据 EQ-SOP-001 §1.2", known_evidence(pack))
================================================================
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from app.packs.models import Pack

logger = logging.getLogger(__name__)

#: `applicable` 的三种口径
REASON_OK = "ok"
REASON_NO_KNOWN = "no_known_evidence"
REASON_UNAVAILABLE = "evidence_source_unavailable"

#: 章节尾注（`§1.2` / `§ 3`）
_SECTION_TAIL_RE = re.compile(r"\s*§\s*(\d+(?:\.\d+)*)")
#: 编号之后、空白隔开的一个短 token（用来判断是不是序数标签）
_NEXT_TOKEN_RE = re.compile(r"\s+([^\s，。；,;:：()（）「」“”\[\]【】]{1,12})")
#: 序数标签尾注（`案例一` / `第三条` / `二`）—— 只有这类标签才核「在文档里出现」
_LABEL_TAIL_RE = re.compile(
    r"^(?:案例|附录|表|图)?(?:第)?[一二三四五六七八九十百]+(?:条|款|节|章|部分)?$"
)

#: 合法集合缓存（key = 包根 + 文件指纹）⇒ 每条答案不必重读目录
_CACHE: dict[tuple, dict[str, str]] = {}


# ============================================================
# 合法集合（从包派生）
# ============================================================


def _fingerprint(pack: Pack) -> tuple:
    """包知识目录的指纹（文件名 + mtime + 大小）—— 文档被修订后缓存自动失效。"""
    from app.packs import docindex

    try:
        files = docindex.pack_doc_files(pack)
    except Exception:  # noqa: BLE001 - 指纹算不出就当空目录, 由调用方判不适用
        files = []
    sig: list[tuple] = []
    for path in files:
        try:
            st = path.stat()
        except OSError:
            continue
        sig.append((path.name, st.st_mtime_ns, st.st_size))
    return (str(getattr(pack, "root", "")), str(getattr(pack, "id", "")), tuple(sig))


def known_evidence(pack: Pack) -> dict[str, str]:
    """文档编号 → 正文（**从包派生**）。取不到 ⇒ `{}`（调用方据此判不适用，可见）。"""
    try:
        key = _fingerprint(pack)
    except Exception as exc:  # noqa: BLE001 - 指纹失败不该让出口校验炸掉
        logger.warning("[evidence_check] 指纹计算失败: %s: %s", type(exc).__name__, exc)
        return {}
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    try:
        from app.packs import docindex

        docs, errors = docindex.pack_documents(pack)
    except Exception as exc:  # noqa: BLE001 - 读不到文档 = 判据拿不到, 不是绿
        logger.warning("[evidence_check] 读不到包知识文档: %s: %s", type(exc).__name__, exc)
        return {}
    if errors:
        logger.warning("[evidence_check] 部分包文档读取失败: %s", errors)
    out: dict[str, str] = {}
    for doc in docs:
        code = Path(doc.name).stem.split("_", 1)[0].strip()
        if code and code not in out:
            out[code] = doc.text
    _CACHE.clear()
    _CACHE[key] = out
    return out


# ============================================================
# 候选形态（从合法编号派生）
# ============================================================


def _shape_of(code: str) -> str:
    """一个合法编号 → 它的「形态」（数字串 / 大写字母串泛化，其余原样转义）。"""
    parts: list[str] = []
    for match in re.finditer(r"\d+|[A-Z]+|[^A-Z\d]+", code):
        token = match.group(0)
        if token[0].isdigit():
            parts.append(r"\d+")
        elif token[0].isupper():
            parts.append(r"[A-Z]+")
        else:
            parts.append(re.escape(token))
    return "".join(parts)


def evidence_pattern(codes: Iterable[str]) -> re.Pattern[str] | None:
    """从合法编号派生候选形态。没有合法编号 ⇒ `None`（调用方判不适用）。

    ⚠️ 两侧用 `(?<![A-Za-z0-9-])` / `(?![A-Za-z0-9-])` 夹住 ——
       `EQ-0001` 不会被 `EQ-000` 之类的形态从中间咬掉一段。
    """
    shapes = sorted({_shape_of(c.strip()) for c in codes if c and c.strip()}, key=len, reverse=True)
    if not shapes:
        return None
    return re.compile(r"(?<![A-Za-z0-9-])(?:" + "|".join(shapes) + r")(?![A-Za-z0-9-])")


# ============================================================
# 判定
# ============================================================


@dataclass(frozen=True)
class EvidenceCheck:
    """一次证据编号核对的结论。

    `checked` 每项: `{raw, code, section, label, ok, kind, why}`；
    `kind` 对失败项 ∈ {`unknown_code`, `unknown_section`, `unknown_label`}，通过项为空串。
    """

    applicable: bool
    reason: str = REASON_OK
    checked: tuple[dict, ...] = ()

    @property
    def unknown_codes(self) -> list[str]:
        """编号本身不在包里的（去重，保序）。"""
        return _unique(h["raw"] for h in self.checked if h["kind"] == "unknown_code")

    @property
    def unknown_sections(self) -> list[str]:
        """编号在、章节 / 标签不在的（去重，保序）。"""
        return _unique(
            h["raw"] for h in self.checked if h["kind"] in ("unknown_section", "unknown_label")
        )

    @property
    def failed(self) -> bool:
        return self.applicable and bool(self.unknown_codes or self.unknown_sections)


def _unique(items: Iterable[str]) -> list[str]:
    out: list[str] = []
    for item in items:
        if item and item not in out:
            out.append(item)
    return out


def _section_grounded(section: str, text: str) -> bool:
    """章节号在文档里有标题（`## 1.` / `### 2.2.`）或条款行（`1.2 ...`）之一。"""
    heading = re.search(rf"(?m)^#{{2,}}\s*{re.escape(section)}(?:\.|\s)", text)
    clause = re.search(rf"(?m)^{re.escape(section)}(?:\s|$)", text)
    return bool(heading or clause)


def check_evidence(text: str, docs: Mapping[str, str]) -> EvidenceCheck:
    """核对一段文本里所有「长得像本包证据编号」的 token。

    参数:
        text: 答案正文
        docs: 文档编号 → 正文（`known_evidence(pack)`）

    返回:
        `EvidenceCheck`。没有合法集合 ⇒ `applicable=False`（不是绿，调用方必须可见）。
    """
    if not docs:
        return EvidenceCheck(applicable=False, reason=REASON_NO_KNOWN)
    pattern = evidence_pattern(docs.keys())
    if pattern is None:
        return EvidenceCheck(applicable=False, reason=REASON_NO_KNOWN)
    body = text or ""
    hits: list[dict] = []
    for match in pattern.finditer(body):
        code = match.group(0)
        rest = body[match.end() :]
        section = ""
        label = ""
        raw = code
        sec = _SECTION_TAIL_RE.match(rest)
        if sec is not None:
            section = sec.group(1)
            raw = code + sec.group(0)
        else:
            tok = _NEXT_TOKEN_RE.match(rest)
            if tok is not None and _LABEL_TAIL_RE.match(tok.group(1)):
                label = tok.group(1)
                raw = f"{code} {label}"
        ok = True
        kind = ""
        why = ""
        if code not in docs:
            ok, kind, why = False, "unknown_code", f"{code} 不是包内文档编号"
        elif section and not _section_grounded(section, docs[code]):
            ok, kind, why = False, "unknown_section", f"{code} 里找不到章节 {section}"
        elif label and label not in docs[code]:
            ok, kind, why = False, "unknown_label", f"{code} 里找不到「{label}」"
        hits.append(
            {
                "raw": raw,
                "code": code,
                "section": section,
                "label": label,
                "ok": ok,
                "kind": kind,
                "why": why,
            }
        )
    return EvidenceCheck(applicable=True, reason=REASON_OK, checked=tuple(hits))


def is_grounded(evidence: str, docs: Mapping[str, str]) -> tuple[bool, str]:
    """单个证据编号串（`XXX-001 §1.2`）是否有出处 —— 黄金集数据校验用的薄封装。

    ⚠️ 与 `check_evidence` 是同一份判据：这里只是把「串里第一个候选」的结论取出来。
       编号串根本不被识别为候选（形态与本包编号不像）⇒ 判无出处，`why` 说明原因。
    """
    result = check_evidence(evidence, docs)
    if not result.applicable:
        return False, "没有可用的包知识文档编号"
    first = next(iter(result.checked), None)
    if first is None:
        head = evidence.split()[0] if evidence.split() else evidence
        return False, f"{head} 不是包内文档编号（也不像本包的编号形态）"
    return bool(first["ok"]), str(first["why"])
