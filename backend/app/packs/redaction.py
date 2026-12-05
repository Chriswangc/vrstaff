"""
================================================================
模块名: app/packs/redaction.py
作用: 脱敏规则的**启动期编译**与**自检**（一条没脱敏 ⇒ 拒绝启动）
================================================================
设计思路:
  1. ⭐⭐ 为什么启动期就要验（ADR-0006 决定 4）：
     包声明了脱敏规则，"声明会脱敏"这件事如果只在请求期才体现，
     那么在第一条真实数据进来之前，系统**看起来一切正常**。
     而一旦漏掉，等真实手机号出现在答案里才发现，已经泄了。
     ⇒ 启动期逐条验证 `must_mask` 向量，把「声明」与「实际」绑定在一起。

  2. ⭐ 判定口径 = **原始敏感子串不得出现在输出里**：
     这比"输出 != 输入"更强 —— 有些掩码（`138****5678`）保留了部分原文，
     只判"变了吗"会把"掩码其实没盖住关键位"漏过去。
     例：手机号 13812345678，掩码 `138****5678` ⇒ 中间 4 位被替换，
     但 138 与 5678 仍在；判定要检查**被规则命中的那段原文**是否真的不见了。

  3. ⚠️ 正则在**启动期**编译一次：
     运行期编译失败会变成"某个用户的问题一进来就 500"，
     而错误信息完全看不出是哪个包的正则写坏了。

  4. 本模块**不 import 产品模块** —— 它是纯函数层，
     可以被单独测（不需要起服务、不需要 Milvus）。
================================================================
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.packs.models import FieldError, PackErrors, RedactionRule


@dataclass(frozen=True)
class CompiledRule:
    """一条编译好的脱敏规则。"""

    name: str
    regex: re.Pattern[str]
    mask: str

    def apply(self, text: str) -> str:
        """把命中部分替换成掩码。

        ⚠️ 掩码语义：
        · 掩码里含 `{组名}` ⇒ 用对应**命名分组**填充（可保留首尾，如 `138****5678`）
        · 否则整段替换成固定串（如 `***`）

        ⭐ 用**命名分组**而不是 `{0}`（整段命中）：
          `{0}` 只能表达"整段替换"，表达不了"保留前 3 位"这类掩码 ——
          而手机号掩码 `138****5678` 恰恰是最常见的那种。
        """
        if not self._has_group_ref():
            return self.regex.sub(self.mask, text)
        return self.regex.sub(lambda m: self._expand(m), text)

    def _has_group_ref(self) -> bool:
        return bool(self.mask) and "{" in self.mask and "}" in self.mask

    def _expand(self, match: re.Match[str]) -> str:
        """把掩码模板里的 `{组名}` 换成匹配到的分组。

        ⚠️ 分组不存在时**保留原样**（不抛错）：掩码模板写错一个组名不该让
        运行期请求炸掉 —— 但它会在**启动期自检**里露出来（向量没被脱敏）。
        """
        out: list[str] = []
        i = 0
        mask = self.mask
        while i < len(mask):
            ch = mask[i]
            if ch == "{":
                end = mask.find("}", i)
                if end == -1:
                    out.append(mask[i:])
                    break
                name = mask[i + 1 : end]
                try:
                    value = match.group(name) or ""
                except (IndexError, re.error):
                    value = "{" + name + "}"
                out.append(value)
                i = end + 1
                continue
            out.append(ch)
            i += 1
        return "".join(out)


@dataclass(frozen=True)
class CompiledRules:
    """一组编译好的规则（不可变）。"""

    rules: tuple[CompiledRule, ...] = ()

    def apply(self, text: str) -> str:
        """逐条应用。**顺序就是规则声明顺序** ⇒ 先声明的先生效。"""
        for rule in self.rules:
            text = rule.apply(text)
        return text

    def matched_spans(self, text: str) -> list[tuple[str, str]]:
        """返回 [(规则名, 命中的原文)]。

        ⭐ 自检用它：命中的原文**必须不再出现在脱敏结果里**。
        """
        spans: list[tuple[str, str]] = []
        for rule in self.rules:
            for m in rule.regex.finditer(text):
                spans.append((rule.name, m.group(0)))
        return spans


def compile_rules(rules: tuple[RedactionRule, ...]) -> CompiledRules:
    """编译脱敏规则。

    ⚠️ 正则语法错误在这里抛 `PackLoadError`（不是运行期）——
    一个写坏的正则必须让**启动失败**，而不是等第一条真实数据进来才炸。
    """
    from app.packs.loader import PackLoadError

    compiled: list[CompiledRule] = []
    for rule in rules:
        try:
            regex = re.compile(rule.pattern)
        except re.error as e:
            raise PackLoadError(
                f"脱敏规则 {rule.name!r} 的正则编译失败: {rule.pattern!r} ({e})"
            ) from e
        compiled.append(CompiledRule(name=rule.name, regex=regex, mask=rule.mask))
    return CompiledRules(rules=tuple(compiled))


def verify_must_mask(rules: CompiledRules, vectors: tuple[str, ...]) -> tuple[str, ...]:
    r"""逐条验证测试向量，返回**没被脱敏**的向量。

    ⚠️⚠️ 判定口径（三层，缺一层就漏一种泄露）：

    ① **命中段原文不得残留**：规则命中了的那段，必须真的被替换掉了。

    ② **残留的长数字串必须是"显式保留"的**：
       脱敏后剩下的数字串（≥4 位），必须能被掩码模板里的**命名分组**
       解释 —— 也就是"掩码作者明确说这部分要留着"。
       ⚠️ 为什么不能只判"完整值消失"（实测踩出来的）：
       手机号模式 `1[3-9]\d{9}` 不加边界时，会在身份证号
       `11010119900307331X` 里匹配到 "19900307331" 这一段 ⇒ 命中段确实
       被替换了，"完整身份证号"也确实不在结果里 ——
       但身份证的**前 6 位与末尾 X 还在**，泄露照样发生。
       只判①会放过它；只判"完整值消失"也会放过它。
       ③ **整体未被任何规则覆盖**的部分不得残留数字。

    ④ **压根没命中任何规则** = 没被处理过 = 失败。
    """
    failed: list[str] = []
    for vector in vectors:
        masked = rules.apply(vector)
        spans = rules.matched_spans(vector)
        if not spans:
            failed.append(vector)
            continue
        if any(hit and hit in masked for _name, hit in spans):
            failed.append(vector)
            continue
        if _digit_run_leaked(vector, masked, rules):
            failed.append(vector)
    return tuple(failed)


def _digit_run_leaked(original: str, masked: str, rules: CompiledRules) -> bool:
    """脱敏结果里残留的长数字串（≥4 位）是不是"没被解释"的。

    ⭐ 判据：残留的数字串必须能被掩码模板里的**命名分组**解释 ——
      也就是"掩码作者明确说这部分要留着"（手机号 `138****5678` 保留末 4 位）。
      解释不了的 ⇒ 泄露。

    ⚠️ 为什么这样判：单看"完整值还在不在"会放过**部分泄露**
    （身份证只被盖住中间一段，首尾还在）；单看"命中段还在不在"同样放过。
    只有把"残留"与"被显式保留的部分"对上，才能区分
    "这是掩码设计的保留" 与 "这是没盖住的漏网"。
    """
    allowed = _preserved_digit_groups(original, rules)
    for run in re.findall(r"\d{4,}", masked):
        if not any(run in kept for kept in allowed):
            return True
    return False


def _preserved_digit_groups(original: str, rules: CompiledRules) -> tuple[str, ...]:
    """掩码模板里**命名分组**保留下来的数字（按规则逐条算）。

    ⚠️ 只认命名分组（`{tail}`）—— 匿名分组（`{0}`）表达不了"保留哪一段"，
    用它当掩码模板的包在这一层判定里**没有"允许残留"的额度**，
    也就是它的残留一律算泄露。这是有意的：匿名掩码不该被当成"我留了一部分"。
    """
    kept: list[str] = []
    for rule in rules.rules:
        if "{" not in rule.mask or "}" not in rule.mask:
            continue
        names = re.findall(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", rule.mask)
        if not names:
            continue
        for m in rule.regex.finditer(original):
            for name in names:
                try:
                    value = m.group(name) or ""
                except (IndexError, re.error):
                    continue
                digits = re.sub(r"\D", "", value)
                if len(digits) >= 4:
                    kept.append(digits)
    return tuple(kept)


def assert_redaction_ok(pack_id: str, rules: CompiledRules, vectors: tuple[str, ...]) -> None:
    """脱敏自检失败 ⇒ 抛。

    ⚠️ 这是**启动期**的硬失败：一条 `must_mask` 没被脱敏就不许启动。
    宁可起不来，也不要"看起来在脱敏、实际没脱敏"。
    """
    from app.packs.loader import PackLoadError

    failed = verify_must_mask(rules, vectors)
    if failed:
        raise PackLoadError(
            f"包 {pack_id!r} 的脱敏自检失败（{len(failed)} 条测试向量没被脱敏）:\n  - "
            + "\n  - ".join(repr(v) for v in failed)
            + "\n「声明会脱敏」与「实际脱敏了」必须在启动期绑定在一起。"
        )


def redaction_errors(pack_id: str, rules: CompiledRules, vectors: tuple[str, ...]) -> PackErrors:
    """脱敏自检的**字段级**版本（给 loader / 启动流程用，不抛异常）。"""
    failed = verify_must_mask(rules, vectors)
    if not failed:
        return PackErrors(pack_id=pack_id)
    return PackErrors(
        field_errors=tuple(
            FieldError(
                field="safety.redaction.must_mask",
                message=f"测试向量没有被脱敏: {v!r}",
            )
            for v in failed
        ),
        pack_id=pack_id,
    )
