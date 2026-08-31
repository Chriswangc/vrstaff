"""
================================================================
测试: 检索与评估模块
================================================================
"""

import pytest
from app.evaluation.reference import evaluate_entity_f1, evaluate_keyword_coverage


def test_entity_f1_perfect():
    """测试实体 F1 完美匹配"""
    f1 = evaluate_entity_f1(["康宁终身重大疾病保险", "ERR-I1001"], ["康宁终身重大疾病保险", "ERR-I1001"])
    assert f1 == 1.0


def test_entity_f1_partial():
    """测试实体 F1 部分匹配"""
    f1 = evaluate_entity_f1(["康宁终身重大疾病保险"], ["康宁终身重大疾病保险", "ERR-I1001"])
    assert 0.4 < f1 < 0.8


def test_entity_f1_empty():
    """测试空实体"""
    f1 = evaluate_entity_f1([], [])
    assert f1 == 1.0


def test_keyword_coverage_full():
    """测试关键词全覆盖"""
    cov = evaluate_keyword_coverage("康宁重疾险覆盖120种重大疾病", ["重疾", "康宁"])
    assert cov == 1.0


def test_keyword_coverage_partial():
    """测试关键词部分覆盖"""
    cov = evaluate_keyword_coverage("康宁重疾险覆盖120种重大疾病", ["重疾", "保费"])
    assert cov == 0.5


def test_keyword_coverage_empty():
    """测试空关键词"""
    cov = evaluate_keyword_coverage("康宁重疾险覆盖120种重大疾病", [])
    assert cov == 1.0