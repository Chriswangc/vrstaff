# 本地与演示环境

## 前置条件

- Python 3.11+ 与后端依赖；
- Node.js 20+ 与前端依赖；
- Docker，用于 PostgreSQL 17 + pgvector；图谱查询另需 Neo4j；
- 本地 BGE-M3 与 reranker 模型仅在需要向量检索和重排时必需。

复制 backend/.env.example 为 backend/.env，至少设置 JWT_SECRET_KEY。LLM_API_KEY 只影响真实模型调用；缺少模型文件时，检索会保留 BM25 并在状态中显示降级。

## 启动

~~~bash
bash start.sh
~~~

工作台位于 <http://localhost:3100>，API 文档位于 <http://localhost:18000/docs>。

## 两条主线的演示数据

~~~bash
cd backend
python scripts/seed_demo.py
~~~

该入口写入设备台账、测点、报警、工单、客户、线索、商机、合同、回款与动态记录。记录均为合成演示数据，写入操作幂等，仅用于本地或隔离测试环境。

## 验证边界

动作守门、离线黄金集与单元测试可以在本地运行。真实模型档需要配置供应商凭据，在线模型效果不能由离线桩分数代替。向量模型缺失时，相关能力标为需要额外配置，不把词法检索结果说成混合检索结果。
