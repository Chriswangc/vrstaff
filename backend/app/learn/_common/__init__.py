"""
================================================================
模块名: _common/__init__.py
作用: L0-L4 课程共享工具(LLM 工厂、示例数据加载器、mock fixtures)
级别: ⭐ L0-L4 共享基础
对应 SPEC: 所有 L 层的依赖复用层

设计思路:
  1. LLM 工厂函数: 复用 L0 现有 get_llm() (provider 无关工厂, 见 app/utils/llm.py)
     → 学习者可专心学 LangChain 抽象,无需重复配置
  2. mock fixtures 集中管理:
     → tests/learn_lN/conftest.py 共享 mock_llm / mock_embedder
     → 不在每个测试文件重复定义,符合 TDD 反模式检查清单
  3. 示例数据加载器:
     → L1-L4 demo 用同一个 mock 知识库样本,确保跨层一致性

注意:
  → 这是 _common/,名字带下划线表示"内部共享模块,非独立 demo"
  → L 层 demo 不应直接 import 此处内部函数,只通过公共 API
================================================================
"""
