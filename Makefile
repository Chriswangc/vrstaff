# ============================================================
# VRstaff Makefile
# 常用开发命令封装(make help 查看所有)
# ============================================================

.DEFAULT_GOAL := help

# 项目根目录
PROJECT_ROOT := $(shell pwd)
BACKEND_DIR := $(PROJECT_ROOT)/backend
FRONTEND_DIR := $(PROJECT_ROOT)/frontend

# Python 环境(可在 .env 覆盖)
PYTHON ?= python
PIP ?= pip

# ============================================================
# 帮助信息
# ============================================================
.PHONY: help
help: ## 显示所有可用命令
	@echo "VRstaff - 企业级 Agent+RAG 学习项目"
	@echo ""
	@echo "用法: make <target>"
	@echo ""
	@echo "可用 target:"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

# ============================================================
# 基础设施
# ============================================================
.PHONY: start
start: ## 启动全部服务(Neo4j + PostgreSQL + 模型下载 + 迁移 + seed + 后端 + 前端)
	@bash start.sh

.PHONY: stop
stop: ## 停止全部服务
	@bash start.sh stop

.PHONY: status
status: ## 查看服务运行状态
	@bash start.sh status

.PHONY: logs
logs: ## 跟踪后端日志(参数: logs-frontend / logs-neo4j)
	@bash start.sh logs backend

.PHONY: seed
seed: ## 强制重建知识图谱 + 向量数据 + BM25 索引
	@bash start.sh seed

.PHONY: demo-seed
demo-seed: ## 写入幂等的设备运维与客户经营合成演示数据
	@cd $(BACKEND_DIR) && $(PYTHON) scripts/seed_demo.py

.PHONY: site-build
site-build: ## 构建不依赖后端的开源站点到 site/dist
	@node site/build.mjs

# ============================================================
# 后端开发
# ============================================================
.PHONY: install
install: ## 安装后端依赖
	@cd $(BACKEND_DIR) && $(PIP) install -r requirements.txt

.PHONY: install-dev
install-dev: ## 安装后端开发依赖(测试 + lint)
	@cd $(BACKEND_DIR) && $(PIP) install -r requirements.txt
	@$(PIP) install pytest pytest-asyncio pytest-cov ruff

.PHONY: dev-backend
dev-backend: ## 仅启动后端(假设基础设施已就绪)
	@cd $(BACKEND_DIR) && $(PYTHON) -m app.main

.PHONY: test
test: ## 跑全部测试(L0 + L1-L5)
	@cd $(BACKEND_DIR) && pytest tests/ -v

.PHONY: test-l0
test-l0: ## 仅跑 L0 回归测试
	@cd $(BACKEND_DIR) && pytest tests/ \
		--ignore=tests/learn_l1 \
		--ignore=tests/learn_l2 \
		--ignore=tests/learn_l3 \
		--ignore=tests/learn_l4 \
		--ignore=tests/learn_l5 \
		-q

.PHONY: test-learn
test-learn: ## 跑全部 L1-L5 学习测试
	@cd $(BACKEND_DIR) && pytest tests/learn_l1 tests/learn_l2 tests/learn_l3 tests/learn_l4 tests/learn_l5 -v

.PHONY: test-l1
test-l1: ## 仅跑 L1 测试
	@cd $(BACKEND_DIR) && pytest tests/learn_l1 -v

.PHONY: test-l2
test-l2: ## 仅跑 L2 测试
	@cd $(BACKEND_DIR) && pytest tests/learn_l2 -v

.PHONY: test-l3
test-l3: ## 仅跑 L3 测试
	@cd $(BACKEND_DIR) && pytest tests/learn_l3 -v

.PHONY: test-l4
test-l4: ## 仅跑 L4 测试
	@cd $(BACKEND_DIR) && pytest tests/learn_l4 -v

.PHONY: test-l5
test-l5: ## 仅跑 L5 测试(离线,无需 API Key)
	@cd $(BACKEND_DIR) && pytest tests/learn_l5 -v

.PHONY: test-cov
test-cov: ## 跑测试 + 生成覆盖率报告
	@cd $(BACKEND_DIR) && pytest tests/learn_l1 tests/learn_l2 tests/learn_l3 tests/learn_l4 tests/learn_l5 \
		--cov=app/learn \
		--cov-report=html \
		--cov-report=term-missing

# ------------------------------------------------------------
# E2E (backend/tests_e2e/ — 真实 uvicorn 子进程 + 真实 HTTP)
# ------------------------------------------------------------
.PHONY: test-e2e
test-e2e: ## 跑端到端测试(真实后端进程; llm 用例需 .env 有 LLM key)
	@cd $(BACKEND_DIR) && pytest tests_e2e -m e2e -v

.PHONY: test-e2e-offline
test-e2e-offline: ## 跑端到端测试(llm 用例走假 LLM: 无需 key、结果确定, CI 同款)
	@cd $(BACKEND_DIR) && pytest tests_e2e -m e2e --offline-llm -v

.PHONY: test-e2e-fast
test-e2e-fast: ## 跑端到端测试(跳过依赖真实 LLM 的用例)
	@cd $(BACKEND_DIR) && pytest tests_e2e -m "e2e and not llm" -v

.PHONY: test-e2e-full
test-e2e-full: ## 全真链路档·快子集(需 PostgreSQL + Neo4j + 本地嵌入模型; BM25 那条自带一次摄取, 整档约 1~3 分钟)
	@echo "ℹ️ 需 PostgreSQL+Neo4j 在环(docker compose -f docker/docker-compose.yml up -d postgres neo4j) + 本地 bge-m3(缺失则 BM25 那条会红)"
	@cd $(BACKEND_DIR) && pytest tests_e2e -m "e2e and fullstack" --offline-llm \
		-k "health or unsupported or bm25_keyword" -v

.PHONY: test-e2e-full-slow
test-e2e-full-slow: ## 全真链路档·慢子集(真实摄取, 每条约 10 分钟)
	@echo "⚠️ 慢: 每条要做一次完整摄取(分块+向量化+LLM抽取+BM25重建)"
	@cd $(BACKEND_DIR) && pytest tests_e2e -m "e2e and fullstack" --offline-llm \
		-k "ingests_and_becomes_retrievable or delete_actually or failed_ingest or confidential or graph_metadata" -v

.PHONY: test-browser-e2e
test-browser-e2e: ## 浏览器级回归(Playwright: 真实浏览器 + 隔离后端 + 假 LLM)
	@cd $(FRONTEND_DIR) && npx playwright test

.PHONY: test-browser-e2e-safe
test-browser-e2e-safe: ## 浏览器级回归**分 3 片**跑(Windows 内存吃紧时用; 每片独立前后端端口)
	@cd $(FRONTEND_DIR) && \
	 E2E_BACKEND_PORT=19001 E2E_FRONTEND_PORT=13101 npx playwright test --shard=1/3 && \
	 E2E_BACKEND_PORT=19002 E2E_FRONTEND_PORT=13102 npx playwright test --shard=2/3 && \
	 E2E_BACKEND_PORT=19003 E2E_FRONTEND_PORT=13103 npx playwright test --shard=3/3

.PHONY: test-browser-e2e-headed
test-browser-e2e-headed: ## 同上但可见浏览器(排障用)
	@cd $(FRONTEND_DIR) && npx playwright test --headed

.PHONY: test-safe
test-safe: ## 分 4 个进程顺序跑全量测试(规避 Windows 全量内存崩溃, 见 README)
	@cd $(BACKEND_DIR) && pytest tests/ --ignore=tests/learn_l1 --ignore=tests/learn_l2 --ignore=tests/learn_l3 --ignore=tests/learn_l4 --ignore=tests/learn_l5 --ignore=tests/evaluation -q; \
	pytest tests/evaluation -q; \
	pytest tests/learn_l1 tests/learn_l2 -q; \
	pytest tests/learn_l3 tests/learn_l4 tests/learn_l5 -q

.PHONY: lint
lint: ## 用 ruff 检查代码
	@cd $(BACKEND_DIR) && ruff check app/ tests/

.PHONY: mypy
mypy: ## 后端类型检查 (non-strict 起步, 见 pyproject [tool.mypy]; 必须在 backend/ 跑)
	@cd $(BACKEND_DIR) && python -m mypy

.PHONY: format
format: ## 用 ruff 自动格式化代码
	@cd $(BACKEND_DIR) && ruff format app/ tests/

# ============================================================
# 单个 demo 运行
# ============================================================
.PHONY: demo-l1
demo-l1: ## 运行 L1 demo(make demo-l1 N=02)
	@cd $(BACKEND_DIR) && $(PYTHON) -m app.learn.l1_langchain_basics.l1_$(N)_$(NAME)

.PHONY: demo-l2
demo-l2: ## 运行 L2 demo
	@cd $(BACKEND_DIR) && $(PYTHON) -m app.learn.l2_rag_pipeline.l2_$(N)_$(NAME)

.PHONY: demo-l3
demo-l3: ## 运行 L3 demo
	@cd $(BACKEND_DIR) && $(PYTHON) -m app.learn.l3_single_agent.l3_$(N)_$(NAME)

.PHONY: demo-l4
demo-l4: ## 运行 L4 demo
	@cd $(BACKEND_DIR) && $(PYTHON) -m app.learn.l4_advanced.l4_$(N)_$(NAME)

.PHONY: demo-l5
demo-l5: ## 运行 L5 demo(离线可跑)
	@cd $(BACKEND_DIR) && $(PYTHON) -m app.learn.l5_typed_judgment.l5_$(N)_$(NAME)

.PHONY: demos
demos: ## 列出全部 L1-L5 demo 模块(make demos 清单)
	@cd $(BACKEND_DIR) && $(PYTHON) -m scripts.list_learn_demos

# ============================================================
# 前端
# ============================================================
.PHONY: install-frontend
install-frontend: ## 安装前端依赖
	@cd $(FRONTEND_DIR) && npm install

.PHONY: dev-frontend
dev-frontend: ## 启动前端开发服务器
	@cd $(FRONTEND_DIR) && npm run dev

.PHONY: build-frontend
build-frontend: ## 构建前端生产包
	@cd $(FRONTEND_DIR) && npm run build

.PHONY: lint-frontend
lint-frontend: ## 前端检查 (类型检查; 项目未配置 eslint, 勿改回 npm run lint)
	@cd $(FRONTEND_DIR) && npx tsc --noEmit

# ============================================================
# 清理
# ============================================================
.PHONY: clean
clean: ## 清理构建产物 + 缓存(不影响数据)
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name ".ruff_cache" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name "htmlcov" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f -name "*.pyc" -delete 2>/dev/null || true
	@find . -type f -name "*.pyo" -delete 2>/dev/null || true
	@find . -type f -name ".coverage" -delete 2>/dev/null || true
	@rm -f $(BACKEND_DIR)/cov*.txt 2>/dev/null || true
	@echo "✓ 清理完成"

.PHONY: clean-data
clean-data: ## 清理数据库(谨慎!会删除所有对话历史)
	@echo "警告:这将删除 ChromaDB / SQLite / BM25 索引数据"
	@read -p "确认删除? [y/N] " REPLY && [ "$$REPLY" = "y" ] && \
		rm -rf $(BACKEND_DIR)/data/chroma_db && \
		rm -f $(BACKEND_DIR)/data/conversations.db $(BACKEND_DIR)/data/vrstaff.db $(BACKEND_DIR)/data/bm25_index.pkl && \
		echo "✓ 数据已清理"

# ============================================================
# 代码审计(注释规范)
# ============================================================
.PHONY: audit-docs
audit-docs: ## 审计 L1-L5 模块的注释规范(级别/SPEC/设计思路/抽象映射/运行方式)
	@cd $(BACKEND_DIR) && $(PYTHON) scripts/audit_learn_docs.py

# ============================================================
# Docker
# ============================================================
.PHONY: docker-build
docker-build: ## 构建后端 Docker 镜像
	@cd $(BACKEND_DIR) && docker build -t vrstaff-backend:latest .

.PHONY: docker-up
docker-up: ## 启动 docker-compose(PostgreSQL + Neo4j)
	@cd $(PROJECT_ROOT)/docker && docker-compose up -d

.PHONY: docker-down
docker-down: ## 停止 docker-compose
	@cd $(PROJECT_ROOT)/docker && docker-compose down
