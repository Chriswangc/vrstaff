# Pull Request

> 提交前请阅读 [CONTRIBUTING.md](../CONTRIBUTING.md)。所有 L1-L4 demo 必须遵循 **TDD(Red → Green → Refactor)** 流程。

---

## 📋 变更类型(check all that apply)

- [ ] 🐛 Bug 修复(non-breaking change)
- [ ] ✨ 新功能(non-breaking change)
- [ ] 💥 破坏性变更(需要更新文档 + 版本)
- [ ] 📝 文档 / 注释更新
- [ ] ♻️ 重构(无功能变更)
- [ ] ✅ 测试添加 / 修改
- [ ] 🔧 配置文件 / DevOps
- [ ] 🎨 代码风格 / 格式化

---

## 📝 变更摘要

<!-- 简洁说明本次 PR 的目的和内容 -->

### 改动的文件

- 
- 

### 涉及的 L 层

- [ ] L0 工业基线(需架构组评审)
- [ ] L1 LangChain 筑基
- [ ] L2 生产级 RAG
- [ ] L3 LangGraph 单 Agent
- [ ] L4 高阶生产
- [ ] 前端
- [ ] 文档 / 构建

---

## ✅ TDD 纪律(L1-L4 demo 必填)

- [ ] **Seams 登记**:在 `app/learn/l{N}/__init__.py` 添加 public API
- [ ] **RED**:测试写在 `tests/learn_l{N}/test_*.py`,已确认 FAIL
- [ ] **GREEN**:实现写在 `app/learn/l{N}/l{N}_{M}_*.py`,测试通过
- [ ] **REFACTOR**:docstring 含 级别/Spec/设计思路/抽象映射/运行方式
- [ ] **mock 准则**:LLM/Vector/Tool mock 在 conftest.py 集中,不在测试文件重复

---

## 🧪 测试

- [ ] 跑过 `pytest tests/learn_l{N}/ -v`(L 层测试)
- [ ] 跑过 `pytest tests/ --ignore=tests/learn_l{N} -q`(L0 回归)
- [ ] 跑过 `make audit-docs` 或 `python scripts/audit_learn_docs.py`
- [ ] 新增功能有对应的测试(seam 行为断言)

## 📸 截图 / 输出

<!-- 如果是 UI 变更,粘贴截图;否则粘贴测试输出或 demo 输出 -->

```
[示例输出]
```

## 🔗 关联 Issue

<!-- Closes #123 / Fixes #456 / Related #789 -->

---

## ✅ Checklist

- [ ] 我已阅读并遵循 [CONTRIBUTING.md](../CONTRIBUTING.md)
- [ ] 我的改动不破坏现有测试(若破坏,已在 description 解释)
- [ ] 我已更新相关文档(LEARN.md / AGENTS.md / README.md)
- [ ] commit message 符合 Conventional Commits 规范(feat / fix / docs / ...)
- [ ] 我已 self-review 过自己的代码
- [ ] 我已注释关键变更(中文 docstring 符合规范)