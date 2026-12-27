# 参与 VRstaff

感谢你修复问题、补充测试或改进文档。提交前先说明要改变的行为及其影响范围，涉及权限、审批、联锁、审计或数据范围时请同时给出失败路径。

## 开发环境

需要 Python 3.11+、Node.js 20+、Docker，以及 PostgreSQL 17 + pgvector。按 [本地快速开始](docs/quickstart.md) 启动基础服务。

~~~bash
# 后端依赖
python -m pip install -r backend/requirements.txt

# 前端依赖
cd frontend && npm install
~~~

## 修改前后

- 前端类型与样式改动：在 frontend 运行 npm run typecheck、npm test；涉及构建产物时再运行 npm run build。
- API、权限、动作或任务状态改动：在 backend 运行对应单元测试，并补一条真实进程或浏览器回归。
- 领域包改动：运行领域字面量守卫、包加载校验与离线黄金集；不要把设备、报警码或约束编号写进产品代码。
- 新增或修改视觉 token：只改 frontend/src/styles/tokens.css，再运行 npm run gen:tokens；不要手改 tokens.gen.ts。
- 能力状态或首页文案改动：同步检查 README、公开站点和验证边界，避免把未运行的能力写成已验证。

常用入口：

~~~bash
cd frontend && npm run typecheck && npm test
cd backend && python -m app.evaluation.runner --suite task
cd backend && python scripts/dev/run_pack_golden.py --mode offline
cd backend && python -m app.evaluation.review_runner --mode offline --input ../docs/baseline/slice1-pack-golden-offline.json
make test-browser-e2e-safe
~~~

同一台机器不要并发运行多个 pytest 或浏览器回归，它们共享数据库、Neo4j 与 stdio 工具进程。

## 守卫与测试

测试要证明用户可观察的行为、权限边界或失败路径。仅复制当前实现细节的快照不能替代行为断言。仓库里的守卫用于防止权限误放行、领域词污染、错误被显示为零、样式重建等回归。

每条新增或改写的守卫都要能**自证会红**：在 `backend/scripts/dev/probe_<name>_red.py` 里写变异（在隔离副本中改产品代码 → 跑对应守卫 → 必须变红），退出码 `4`（没跑到）判失败。无法用探针覆盖的守卫，也要在隔离夹具里提供一个能证明它会失败的用例。守卫与探针一一对应的总账见 [守卫台账](docs/baseline/guard-ledger.md)。

评测数字与产物（`docs/test-counts.json`、`docs/baseline/slice4-final-baseline.*`、`docs/baseline/*.json`、`frontend/openapi.json`、`frontend/src/api/types.gen.ts`）由脚本生成，不要手改；需要时按 README 的命令重新生成。

## 提交

- 一次提交解决一个可说明的问题，不混入无关格式化或生成产物。
- 提交信息写清动作与对象，例如 fix: 防止经营看板把取数失败显示为零。
- 不提交密钥、令牌、真实客户数据、构建缓存或本地 .env。
- 截图只使用合成演示数据，并按 docs/release-checklist.md 检查。

## 行为与安全

所有参与者遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。漏洞不要公开提交，按 [SECURITY.md](SECURITY.md) 私下报告。一般使用问题见 [SUPPORT.md](SUPPORT.md)。
