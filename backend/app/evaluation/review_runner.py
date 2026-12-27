"""
================================================================
模块名: app/evaluation/review_runner.py
作用: 独立评审套件 CLI —— 读黄金集跑批产物，逐条送**独立评审模型**，落产物 + 退出码
级别: 评估层入口（逻辑在 app/evaluation/review/）

对应 SPEC: specs/agent-quality-loop-spec.md §4.4（决策 D5 / D7 / D8）
设计思路:
  1. 为什么输入是**跑批产物**而不是自己重跑黄金集：
       评审对象必须是"执行 Agent 真实产出过的回答 + 工具记录"，而不是另跑一遍。
       ⇒ 黄金集跑批（run_pack_golden.py）产出什么，就评审什么。
  2. 为什么离线档自己起假 LLM：
       与 run_pack_golden.py 同款纪律：CI 里没有真模型也要能验证
       「提示组装 → 调用 → 解析 → 落地过滤 → 结论策略 → 聚合」这条链。
       剧本是**按请求现算**的：落地证据从真实的待审回答里截一段
       （静态串不可能对任意产物都落地）。
  3. 退出码为什么是 0/1/2 三档：镜像 run_ontology_ablation ——
       2 = 拒绝运行（缺配置/缺 key，**不写假数**）；1 = 门禁红；0 = 通过。
运行方式:
    cd backend && python -m app.evaluation.review_runner --mode offline \\
        --input ../docs/baseline/slice1-pack-golden-offline.json
    cd backend && python -m app.evaluation.review_runner --mode real --input <真模型档产物>
================================================================
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from app.config import settings
from app.evaluation.review.candidates import (
    DEFAULT_CANDIDATE_PATH,
    write_candidate_document,
)
from app.evaluation.review.client import (
    NOT_APPLICABLE,
    ReviewConfig,
    get_review_llm,
    resolve_review_llm_config,
    review_independence,
)
from app.evaluation.review.rubric import (
    REVIEW_PROMPT_MARKER,
    SECTION_ANSWER,
    SECTION_TOOL_CALLS,
    pack_facts,
)
from app.evaluation.review.runner import DEFAULT_OUT_PATHS, load_input, review_suite

#: 仓库根（backend/app/evaluation/review_runner.py → 上三级）
REPO_ROOT = Path(__file__).resolve().parents[3]

#: 离线档剧本：评审员自报身份（不是真模型 ⇒ independence=not_applicable）
OFFLINE_REVIEWER_PROVIDER = "offline-scripted-reviewer"

_ANSWER_HEAD = f"### {SECTION_ANSWER}\n"
_TOOLS_HEAD = f"\n### {SECTION_TOOL_CALLS}"


# ============================================================
# 包事实 / 执行侧模型
# ============================================================


def _load_pack_facts(input_meta: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """产物记了包 id 就按它加载；没记就用当前 VRSTAFF_DOMAIN_PACK；都拿不到 ⇒ (None, 原因)。

    ⚠️ 包事实只是给评审员的**参考资料**：拿不到不拦评审（确定性闸门另有守卫），
      但原因要写进提示里，评审员知道"包事实缺失"这件事。
    """
    pack_id = str(input_meta.get("pack") or "").strip()
    if pack_id:
        if Path(pack_id).name != pack_id or pack_id in {".", ".."}:
            return None, f"产物里的包 id 非法: {pack_id!r}"
        target: str | Path = f"packs/{pack_id}"
    elif settings.VRSTAFF_DOMAIN_PACK:
        target = settings.VRSTAFF_DOMAIN_PACK
    else:
        return None, "产物未记录包 id，且 VRSTAFF_DOMAIN_PACK 为空"
    try:
        from app.packs.loader import assert_valid_pack, load_pack

        return pack_facts(assert_valid_pack(load_pack(target))), ""
    except Exception as exc:
        return None, f"包加载失败: {type(exc).__name__}: {exc}"[:160]


def _executor_from_artifact(input_meta: dict[str, Any]) -> dict[str, Any]:
    """执行侧模型：优先取产物 `meta.executor`（产出那批答案时的配置），取不到才用当前配置。

    ⚠️ 两种来源都记在 `source` 里 —— 用"跑评审时的配置"冒充"产出答案时的配置"，
      会让 independence 判在一个可能早就变了的配置上。
    """
    recorded = input_meta.get("executor")
    if isinstance(recorded, dict) and recorded.get("provider") and recorded.get("model"):
        return {
            "provider": str(recorded.get("provider")),
            "model": str(recorded.get("model")),
            "base_url": str(recorded.get("base_url") or ""),
            "source": "artifact",
        }
    from app.utils.llm import resolve_llm_config

    cfg = resolve_llm_config()
    return {
        "provider": cfg.provider,
        "model": cfg.model,
        "base_url": cfg.base_url or "",
        "source": "current_settings",
    }


# ============================================================
# 离线档剧本（按请求现算）
# ============================================================


def _last_user_text(body: dict[str, Any]) -> str:
    for msg in reversed(body.get("messages") or []):
        if isinstance(msg, dict) and msg.get("role") == "user":
            content = msg.get("content")
            return content if isinstance(content, str) else ""
    return ""


def answer_in_prompt(human_text: str) -> str:
    """从评审 HumanMessage 里取出「执行 Agent 的回答」那一段（离线剧本用）。"""
    if _ANSWER_HEAD not in human_text:
        return ""
    tail = human_text.split(_ANSWER_HEAD, 1)[1]
    return tail.split(_TOOLS_HEAD, 1)[0].strip()


def offline_review_text(body: dict[str, Any]) -> str:
    """离线档固定剧本：1 条**落地**的 P1（证据 = 待审回答开头一段）+ 1 条**绝不落地**的 P0。

    ⭐ 落地那条的证据必须按请求现算：静态串对任意产物都不保证是答案的子串，
      而"落地 / 不落地各一条"正是离线档要验证的分支。
    """
    answer = answer_in_prompt(_last_user_text(body))
    return json.dumps(
        {
            "verdict": "需修改",
            "issues": [
                {
                    "location": "第1段",
                    "type": "reasoning",
                    "severity": "P1",
                    "evidence": answer[:30],
                    "reason": "（离线剧本）结论没有引用工具结果",
                    "suggested_fix": "（离线剧本）补上依据",
                    "needs_test_case": True,
                },
                {
                    "location": "第9段",
                    "type": "fabrication",
                    "severity": "P0",
                    "evidence": "（离线剧本）待审材料里绝不存在的一句话",
                    "reason": "（离线剧本）这条证据是编的，必须被落地过滤拦下",
                    "suggested_fix": "",
                    "needs_test_case": False,
                },
            ],
            "missing_tests": [],
            "summary": "（离线剧本）固定结论，仅证明接线",
            "confidence": 0.8,
        },
        ensure_ascii=False,
    )


def start_offline_review_llm() -> tuple[Any, ReviewConfig, Any]:
    """起假 LLM（评审剧本）并构造评审配置 ⇒ (llm, cfg, server)。调用方负责 server.stop()。"""
    from scripts.dev.fake_llm_server import FakeLLMServer, ScriptedTextReply

    server = FakeLLMServer(
        scripts=[],
        text_replies=[ScriptedTextReply(marker=REVIEW_PROMPT_MARKER, text=offline_review_text)],
    ).start()
    cfg = ReviewConfig(
        provider=OFFLINE_REVIEWER_PROVIDER,
        protocol="openai",
        base_url=server.base_url,
        api_key="offline-scripted",
        model=OFFLINE_REVIEWER_PROVIDER,
        max_tokens=512,
        temperature=0.0,
        independence=NOT_APPLICABLE,
    )
    return get_review_llm(cfg), cfg, server


# ============================================================
# CLI
# ============================================================


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="review_runner", description="独立评审套件：评审跑批产物里的每条回答"
    )
    parser.add_argument("--input", required=True, help="黄金集跑批产物 / eval_qa_*.json")
    parser.add_argument("--mode", choices=("offline", "real"), default="offline")
    parser.add_argument(
        "--out", default="", help="输出 JSON 路径（缺省 docs/baseline/review-<mode>.json）"
    )
    args = parser.parse_args(argv)

    # ---- 真模型档：缺评审配置就拒绝运行（不写假数）----
    if args.mode == "real":
        cfg = resolve_review_llm_config()
        if cfg is None:
            print(
                "[review] 真模型档未运行：REVIEW_LLM_PROVIDER 未配置 ⇒ 独立评审套件不可用"
                " ⇒ 拒绝写假数（未验证）；离线档可跑 --mode offline",
                file=sys.stderr,
            )
            return 2
        if not cfg.has_key:
            print(
                f"[review] 真模型档未运行：未找到 REVIEW_LLM_API_KEY（评审 provider={cfg.provider}, "
                f"model={cfg.model}）⇒ 拒绝写假数（未验证）；"
                "⚠️ 不会回落 LLM_API_KEY —— 那是被评的模型的钥匙",
                file=sys.stderr,
            )
            return 2
        llm, review_cfg, server = get_review_llm(cfg), cfg, None
    else:
        llm, review_cfg, server = start_offline_review_llm()

    try:
        cases, input_meta = load_input(args.input)
        facts, facts_note = _load_pack_facts(input_meta)
        executor = _executor_from_artifact(input_meta)
        if args.mode == "real":
            independence = review_independence(
                review_cfg.provider,
                review_cfg.model,
                executor["provider"],
                executor["model"],
                review_base_url=review_cfg.base_url,
                executor_base_url=executor["base_url"],
            )
        else:
            independence = NOT_APPLICABLE
        payload = review_suite(
            cases,
            llm,
            mode=args.mode,
            reviewer={"provider": review_cfg.provider, "model": review_cfg.model},
            executor=executor,
            independence=independence,
            input_artifact=str(args.input),
            input_meta=input_meta,
            facts=facts,
            facts_note=facts_note,
        )
    finally:
        if server is not None:
            server.stop()

    out = Path(args.out) if args.out else REPO_ROOT / DEFAULT_OUT_PATHS[args.mode]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))

    # ⭐ 改进回流的**候选文件**（人工确认后才进黄金集；本脚本**绝不**改黄金集）
    questions = {
        str(c.get("id")): str(c.get("question") or "") for c in cases if isinstance(c, dict)
    }
    candidate_path = write_candidate_document(
        payload, REPO_ROOT / DEFAULT_CANDIDATE_PATH, questions=questions
    )

    gate, summary = payload["gate"], payload["summary"]
    print()
    print("=" * 60)
    print(f"  独立评审套件（{args.mode}）" + ("" if args.mode == "real" else "——**内容不作结论**"))
    print("=" * 60)
    print(
        f"  评审员: {review_cfg.provider}/{review_cfg.model}  执行侧: "
        f"{executor['provider']}/{executor['model']}（来源: {executor['source']}）"
        f"  independence: {independence}"
    )
    if facts_note:
        print(f"  ⚠ 包事实不可用: {facts_note}")
    print(
        f"  评审 {payload['meta']['reviewed_count']} 条 / 跳过 {payload['meta']['skipped_count']} 条"
        f" / 评审未生效 {payload['meta']['review_error_count']} 条"
    )
    print(f"  结论分布: {json.dumps(summary['verdict_counts'], ensure_ascii=False)}")
    print(
        f"  问题按严重档: {json.dumps(summary['by_severity'], ensure_ascii=False)}"
        f"  证据落地率: {summary['issue_grounding_rate']}"
        f"  候选用例: {len(summary['candidate_cases'])} 条（须人工确认）"
    )
    print(f"  门禁通过: {gate['passed']}  否决项: {gate['veto_reasons']}")
    print(f"  产物: {out}")
    print(f"  候选文件: {candidate_path}（**待人工确认**；本脚本不改黄金集）")
    print("=" * 60)
    return 0 if gate["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
