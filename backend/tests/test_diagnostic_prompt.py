"""
================================================================
测试: diagnostic_prompt.py — 系统 prompt 结构验证
（验证 prompt 包含所有关键章节，5 条样本、工具说明、L1-L4 模板、约束）
================================================================
"""

import os
import sys
import re
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.agents.diagnostic_prompt import (
    DIAGNOSTIC_SYSTEM_PROMPT,
    SAMPLE_CASES,
    REPO_INVENTORY,
)


# ============================================================
# T3.1 Prompt 必备章节
# ============================================================

def test_prompt_contains_role_definition():
    """prompt 必须包含角色定义"""
    assert "故障排查" in DIAGNOSTIC_SYSTEM_PROMPT
    assert "诊断" in DIAGNOSTIC_SYSTEM_PROMPT


def test_prompt_contains_workflow_steps():
    """prompt 必须包含两步工作流说明"""
    assert "知识库" in DIAGNOSTIC_SYSTEM_PROMPT
    assert "检索" in DIAGNOSTIC_SYSTEM_PROMPT


def test_prompt_lists_all_8_tools():
    """prompt 必须说明全部 8 个工具"""
    required_tools = [
        "search_code",
        "read_file",
        "search_kb",
        "query_db",
        "search_log",
        "conclude",
        "ask_user",
        "give_up",
    ]
    for tool_name in required_tools:
        assert tool_name in DIAGNOSTIC_SYSTEM_PROMPT, f"prompt 缺少工具说明: {tool_name}"


def test_prompt_distinguishes_auto_vs_manual_tools():
    """prompt 必须区分自主执行 vs 人工执行工具"""
    # 自主工具
    assert "search_code" in DIAGNOSTIC_SYSTEM_PROMPT
    # 人工工具
    assert "query_db" in DIAGNOSTIC_SYSTEM_PROMPT
    assert "search_log" in DIAGNOSTIC_SYSTEM_PROMPT
    # 必须明确说明 Agent 不直接执行 DB/日志查询
    assert "不直接" in DIAGNOSTIC_SYSTEM_PROMPT or "不执行" in DIAGNOSTIC_SYSTEM_PROMPT


def test_prompt_specifies_max_8_rounds():
    """prompt 必须包含 8 轮循环硬约束"""
    assert "8" in DIAGNOSTIC_SYSTEM_PROMPT
    # 必须含"轮"或"步"或"tool_calls"
    assert "轮" in DIAGNOSTIC_SYSTEM_PROMPT or "步" in DIAGNOSTIC_SYSTEM_PROMPT


def test_prompt_forbids_fabrication():
    """prompt 必须禁止编造代码行号/表名"""
    assert "编造" in DIAGNOSTIC_SYSTEM_PROMPT or "不得" in DIAGNOSTIC_SYSTEM_PROMPT


def test_prompt_requires_unverified_field():
    """prompt 必须强制未取证项字段（防幻觉）"""
    assert "未取证" in DIAGNOSTIC_SYSTEM_PROMPT


def test_prompt_contains_l1_l4_report_templates():
    """prompt 必须含 L1-L4 报告模板标识"""
    for level in ["L1", "L2", "L3", "L4"]:
        assert level in DIAGNOSTIC_SYSTEM_PROMPT, f"prompt 缺少报告等级: {level}"


def test_prompt_mentions_repo_list():
    """prompt 必须含代码仓库清单"""
    assert "beijingRoastDuck" in DIAGNOSTIC_SYSTEM_PROMPT
    assert "stinkyTofu" in DIAGNOSTIC_SYSTEM_PROMPT


def test_prompt_mentions_safety_constraints():
    """prompt 必须含 PII 脱敏 + 写操作禁止的安全说明"""
    assert "PII" in DIAGNOSTIC_SYSTEM_PROMPT or "脱敏" in DIAGNOSTIC_SYSTEM_PROMPT
    assert "写操作" in DIAGNOSTIC_SYSTEM_PROMPT or "审批" in DIAGNOSTIC_SYSTEM_PROMPT


# ============================================================
# T3.2 5 条黄金样本摘要
# ============================================================

def test_5_sample_cases_present():
    """5 条样本摘要必须完整"""
    assert len(SAMPLE_CASES) == 5


def test_sample_1_email_missing():
    """样本1: 大地未传邮箱（代码+DB 双源）"""
    s = SAMPLE_CASES[0]
    assert "邮箱" in s["title"] or "ApiDt" in s["title"]
    assert "ApiDt" in s["code_evidence"]
    assert "setMobile" in s["code_evidence"] or "setMobile" in s["code_evidence"]
    assert "t_policy_person" in s["db_evidence"]
    assert "NULL" in s["db_evidence"]


def test_sample_2_null_pointer():
    """样本2: 云筑空指针（代码+DB）"""
    s = SAMPLE_CASES[1]
    assert "空指针" in s["title"] or "ePolicyId" in s["code_evidence"]
    assert "policySuccessPushV2" in s["code_evidence"]


def test_sample_3_case_no_duplicate():
    """样本3: 报案号重复（代码+DB 双源，典型绕校验）"""
    s = SAMPLE_CASES[2]
    assert "报案号" in s["title"] or "ClaimCase" in s["title"]
    assert "ClaimCaseController" in s["code_evidence"]
    assert "SequenceServiceImpl" in s["code_evidence"]
    assert "绕过" in s["root_cause"] or "校验" in s["root_cause"]


def test_sample_4_message_lost_with_unverified_log():
    """样本4: 京东家政保单丢失（日志缺失，必须有 unverified）"""
    s = SAMPLE_CASES[3]
    assert "丢失" in s["title"] or "保单" in s["title"]
    assert "MQ" in s["code_evidence"] or "Listener" in s["code_evidence"]
    assert "日志" in s["unverified"]
    assert "过期" in s["unverified"] or "无法" in s["unverified"]


def test_sample_5_schedule_callback():
    """样本5: @错客服（时序错位）"""
    s = SAMPLE_CASES[4]
    assert "客服" in s["title"] or "排班" in s["title"]
    assert "EnterpriseWechatServiceImpl" in s["code_evidence"]


# ============================================================
# T3.3 代码仓库清单
# ============================================================

def test_repo_inventory_contains_key_repos():
    """仓库清单必须包含 Top 仓库"""
    # key 改为归一化短名（beijingRoastDuck-ms 而非原始 beijingRoastDuck）
    assert "beijingRoastDuck-ms" in REPO_INVENTORY
    assert "stinkyTofu" in REPO_INVENTORY
    assert "common" in REPO_INVENTORY


def test_repo_inventory_normalized_aliases():
    """仓库清单必须含归一化映射（点号/连字符）"""
    # beijingRoastDuck 应有 ms 变体
    beijing_keys = [k for k in REPO_INVENTORY.keys() if "beijing" in k.lower()]
    assert any("ms" in k for k in beijing_keys), "应含 beijingRoastDuck-ms 归一化映射"


# ============================================================
# T3.4 prompt 长度合理（1M 上下文远没到，但应紧凑）
# ============================================================

def test_prompt_size_reasonable():
    """prompt 不应过大（应紧凑，避免浪费 LLM 注意力）"""
    size = len(DIAGNOSTIC_SYSTEM_PROMPT)
    # 经验值：完整诊断 prompt 应在 8K tokens 以内（约 30K 字符）
    assert size < 30000, f"prompt 过大 ({size} 字符)，应 < 30000"
    assert size > 2000, f"prompt 太小 ({size} 字符)，可能缺少关键章节"
