"""
================================================================
模块名: app/knowledge/__init__.py
作用: L3 工业知识库包入口（文档入库 · 混合检索 · 图谱 · 机理规则）
级别: L3 · 知识层
对应 SPEC: 工业垂类四层架构重构计划 §2.5 / §2.1
设计思路:
  - 本包由原 `app/knowledge/retrieval` / `app/knowledge/kg` / `app/knowledge/ingestion` / `app/knowledge/chunking` 迁移而来；
  - 依赖方向只允许 knowledge → ontology → data → storage（以及共享基础设施）；
  - 机理规则求值在 `app.knowledge.mechanism`（纯函数、确定性）。
================================================================
"""
