# Contributing to VRstaff

感谢你对 VRstaff 项目的关注!这是一个面向 LangChain + LangGraph 技术栈的**企业级 Agent + RAG 学习项目**,欢迎所有形式的贡献。

---

## 🎯 项目定位

- **目标用户**:AI 应用开发 / RAG 工程 / 智能体开发岗位的求职者
- **核心价值**:5 层渐进课程(L0 工业基线 → L4 高阶生产),可直接用于简历项目和面试话术
- **代码风格**:密集中文注释,LangChain/LangGraph 抽象映射,每个 demo 都讲"为什么这样设计"

---

## 🚀 快速开始

### 前置条件

- Python 3.11+
- Node.js 18+
- Docker (Neo4j 5.x + PostgreSQL 17 + pgvector)
- `DEEPSEEK_API_KEY` 环境变量(L1-L5 demo 需真实 LLM 时使用)

### 本地开发

```bash
# 1. 克隆仓库
git clone <repo-url>
cd VRstaff

# 2. 启动基础设施
./start.sh

# 3. 安装 Python 依赖(后端)
cd backend
pip install -r requirements.txt

# 4. 安装前端依赖
cd ../frontend
npm install

# 5. 运行测试
cd ../backend
pytest tests/learn_l{1,2,3,4}/ -v
```

### 选对测试档位（新人最常踩的坑）

本项目有**四档**测试，跑错档位会得到**误导性的结论**：

| 档位 | 命令 | 需要 | 何时用 |
|---|---|---|---|
| **进程内**（默认） | `make test-safe` | 无 | 改 `app/` 下任何逻辑后 |
| **真实进程** | `make test-e2e-offline` | 无 | 改 API / SSE / 状态机 / 审批链后 |
| **浏览器级** | `make test-browser-e2e` | Node | 改前端组件 / 交互 / 渲染后可见的文案 |
| **全真链路** | `make test-e2e-full` | Docker | 改摄取 / 向量库 / 权限下推后 |
| （慢子集） | `make test-e2e-full-slow` | Docker | 改摄取链路后，每条约 10 分钟 |

**为什么必须分层**：本项目反复出现的形态是"某一层全绿、另一层断裂"。
例如 §D 的身份漂移事故 —— API 返回的 `duties` 是对的、纯函数也测对了，
但用户在工作台看到的仍是错的那段文字。只有浏览器级能抓到它。

```bash
# 日常最小闭环（不需要 key / Docker / 浏览器）
make test-e2e-offline
```

⚠️ **切勿并发跑两个 pytest**（同一台机器上）。它们会争抢 Neo4j / PostgreSQL /
stdio MCP 子进程与 CPU，表现是"CPU 几乎不动但任务不结束"，看起来像卡死。
一次只跑一个，长任务放后台并等它自己结束。

⚠️ **守卫必须证明自己能红**。一个永远绿的守卫和一个没有守卫，
安全水位完全等价 —— 而前者更危险，因为它给人虚假的安全感。
新增守卫后跑：

```bash
python scripts/dev/verify_e2e_catches_regressions.py
```

---

## 📐 项目结构

```
VRstaff/
├── backend/                    # Python 后端 (FastAPI + LangGraph)
│   ├── app/                    # 应用代码
│   │   ├── agents/             # L0: 9 个工业 Agent
│   │   ├── graph/              # L0: LangGraph StateGraph
│   │   ├── retrieval/          # L0: 检索基础设施
│   │   ├── api/                # L0: FastAPI 端点
│   │   ├── auth/               # L0: 认证
│   │   ├── permissions/        # L0: 权限
│   │   ├── evaluation/         # L0: 评估
│   │   ├── ingestion/          # L0: 文档导入
│   │   ├── utils/              # L0: 工具
│   │   └── learn/              # L1-L5: 学习课程 (保留为独立目录)
│   │       ├── l1_langchain_basics/   # 6 demos
│   │       ├── l2_rag_pipeline/        # 7 demos
│   │       ├── l3_single_agent/        # 8 demos
│   │       └── l4_advanced/            # 7 demos
│   ├── data/                   # 数据(mock/seed_data.py + BM25 索引)
│   ├── tests/                  # 测试(L0 + learn_l1/2/3/4/)
│   ├── tests_e2e/              # ⭐ E2E 真实进程测试(独立 uvicorn 子进程 + 真实 HTTP)
│   │                           #   marker: e2e / llm / fullstack, 见 docs/e2e-testing.md
│   ├── scripts/dev/            # ⭐ 诊断探针 + fake_llm_server(离线档的假 LLM)
│   │                           #   probe_* 定位问题 / verify_* 验证工具自身有效
│   ├── mcp_servers/            # 领域 demo MCP server(stdio)
│   ├── scripts/                # 运维脚本
│   ├── docs/                   # 后端相关文档
│   └── pyproject.toml          # 后端项目元数据(可选)
├── frontend/                   # React 前端
│   ├── src/                    # 组件 / store / theme
│   ├── tests/                  # vitest 单元与守卫
│   └── e2e/                    # ⭐ 浏览器级回归(Playwright, 真实浏览器 + 隔离后端)
├── docs/                       # 全局文档 (重构后)
│   ├── adr/                    # 架构决策记录(ADR-0001~0004 + 权限 scope 计划)
│   ├── interview/              # 面试篇章(00~06, 数字员工见 06)
│   ├── learning/               # 学习资料(glossary / interview-qa)
│   └── e2e-testing.md          # ⭐ E2E 四档体系详解(用例地图/已知限制/各轮发现)
├── specs/                      # 现有规约(保留,迁移到 docs/specs/)
├── design/                     # 现有设计(保留,迁移到 docs/design/)
├── docker/                     # Docker 配置
├── LEARN.md                    # L 层学习路线总入口
├── AGENTS.md                   # Agent 架构规约
├── README.md
├── CHANGELOG.md
├── LICENSE
├── CONTRIBUTING.md             # 本文件
├── pyproject.toml              # 顶层元数据 + dev tool 配置
├── Makefile                    # 常用命令封装
└── start.sh / start.bat        # 一键启动
```

---

## 🎯 贡献类型

### 1. 报告 Bug
- 用 GitHub Issues 提交
- 描述:复现步骤 / 期望行为 / 实际行为 / 截图 / 环境(L0 / L1-L5?)

### 2. 修复 Bug
- Fork → 创建 fix branch → 提 PR
- 测试:在对应 `tests/` 目录加回归测试
- 注释:遵循"级别 / 对应 SPEC / 设计思路 / 抽象映射"规范

### 3. 新增 L 层 Demo
- 仅 L1-L5 可新增(L0 工业基线代码需经架构组评审)
- 流程:
  1. 在 `app/learn/l{N}/` 下创建 `l{N}_{M}_{topic}.py`
  2. 在 `tests/learn_l{N}/` 下创建 `test_l{N}_{M}_{topic}.py`
  3. 在 `app/learn/l{N}/__init__.py` 的 seams 索引添加条目
  4. 在 LEARN.md 同步添加 demo 详情
- 严格遵循 **TDD(RED → GREEN → REFACTOR, vertical slicing)**

### 4. 改进现有 demo
- 注释加密 / 错误修正 / 新增测试
- 不得破坏公共 API(seam)— refactor 时测试不变

### 5. 改进文档
- LEARN.md / AGENTS.md / README.md 勘误
- 新增教程 / 面试题解析 / 实战案例

---

## 📝 代码风格规范

### Python

- **行长**:100 字符(软限制)
- **类型提示**:所有新代码必须有
- **docstring**:中文,包含"级别 / 对应 SPEC / 设计思路 / 抽象映射 / 运行方式"
- **格式化**:`ruff format` (项目根 `pyproject.toml` 配置)
- **lint**:`ruff check`(可在 CI 中自动启用)

### TypeScript / React

- **缩进**:2 空格
- **组件**:函数组件 + Hooks,无 class 组件
- **类型**:所有 props 必须有 `interface` 定义
- **样式**:Ant Design 5 + `@ant-design/charts`,避免硬编码颜色

### Commit Message

```
<type>(<scope>): <subject>

<body>

<footer>
```

类型:`feat` / `fix` / `docs` / `style` / `refactor` / `test` / `chore`

示例:
```
feat(l3.06): add MemorySaver-based ReAct checkpoint

实现 RecursionLimit + MemorySaver 的 ReAct 断点续跑示例,
用于演示 LangGraph 持久化原理。

Closes #123
```

---

## 🧪 测试规范

每个 L 层 demo 严格遵循 **TDD**:

1. **Seams 签字**:在 `__init__.py` 列出 demo 的 public API
2. **RED**:在 `tests/learn_l{N}/test_*.py` 写一个失败测试
3. **GREEN**:在 `app/learn/l{N}/l{N}_{M}_*.py` 写最少实现
4. **REFACTOR**:加密中文 docstring + 抽公共组件

**Mock 准则**:
- LLM/Vector/Tool mock 集中在 `conftest.py`,**不**在测试文件重复定义
- 不 mock LangChain/LangGraph 内部(信任框架,只测自己的代码)

**覆盖率目标**:
- L1-L5 demos:每个 demo 至少 1 个测试,断言 public seam
- L0 工业基线:不强制覆盖率,但新增功能必须有测试

---

## 🚫 不接受的 PR

- ❌ 大型 import 路径重构(会破坏 L0 生产代码稳定性)
- ❌ 引入新框架(LlamaIndex / Haystack / AutoGen 等)
- ❌ 修改 L0 工业基线逻辑(只允许补注释)
- ❌ 跳过 RED 阶段的"先实现后补测试"

---

## 📞 联系方式

- **Issues**: GitHub Issues
- **Discussions**: GitHub Discussions(架构讨论 / 学习路线反馈)
- **安全漏洞**: 邮件(见 SECURITY.md 如有)

---

## 📜 许可证

本项目使用 [MIT License](LICENSE)。贡献即表示你同意以相同许可证发布你的贡献。