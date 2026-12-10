# Security Policy

> 感谢你关注 VRstaff 的安全问题。本文档说明如何报告漏洞与我们的处理承诺。

---

## Supported Versions

下表列出**当前接受安全更新**的版本:

| Version | Supported          |
| ------- | ------------------ |
| 0.5.x (latest) | ✅ Active |
| 0.4.x         | ⚠️ Critical fixes only |
| < 0.4.0       | ❌ End of life |

L1-L4 课程 demo 代码仅用于学习,**不属于生产支持范围**。生产部署请使用 L0 工业基线代码。

---

## Reporting a Vulnerability

### 🚨 请勿在公开 Issue 中报告安全漏洞

公开 Issue 会让攻击者也能看到漏洞细节,加剧风险。

### 📧 私密报告渠道

请通过以下方式之一**私密**报告:

1. **GitHub Security Advisories** (推荐)
   - 进入仓库 → Security tab → "Advisories" → "New draft security advisory"
   - 私密提交,只有维护者可见

2. **Email**: `security@vrstaff.example`(示例邮箱,请替换为真实地址)

### 报告内容模板

请尽可能包含以下信息:

```markdown
## 漏洞摘要
[一句话描述]

## 严重程度评估
[Critical / High / Medium / Low]

## 复现步骤
1. 
2. 
3. 

## 影响范围
- 受影响版本:
- 受影响组件: (L0 / L1-L4 / 前端 / 数据层)
- 潜在影响: (数据泄露 / RCE / 权限绕过 / DoS / 信息泄露)

## 概念验证 (PoC)
[代码 / curl 命令]

## 建议修复方案
[可选]

## 披露时间表
- 是否已有公开 PoC: 
- 是否已被利用: 
- 是否愿意协助修复:
```

---

## 处理流程

我们承诺:

| 阶段 | 时间承诺 |
|------|---------|
| **确认收到** | 48 小时内 |
| **初步评估** | 7 个工作日内 |
| **修复发布** | Critical: 7d / High: 30d / Medium: 90d / Low: 下次版本 |
| **公开致谢** | 修复发布后,在 CHANGELOG 与 GitHub Advisory 中致谢(可选) |

---

## 已修复漏洞

参见 [GitHub Security Advisories](https://github.com/your-org/VRstaff/security/advisories)

历史修复会保留在 [CHANGELOG.md](./CHANGELOG.md) 的 `Security` 章节。

---

## 安全最佳实践(部署 VRstaff 时)

VRstaff 默认配置适合本地开发。生产部署请检查:

### 必做项

- [ ] **API Key 注入环境变量**,不要硬编码
  ```bash
  export DEEPSEEK_API_KEY="sk-..."
  export JWT_SECRET_KEY="$(openssl rand -base64 32)"
  ```
- [ ] **修改 Neo4j / PostgreSQL 默认密码**(PG 的 `POSTGRES_PASSWORD`,与 `PG_DSN` 保持一致)
- [ ] **生产环境关闭 debug 模式**(`DEBUG=False`)
- [ ] **启用 HTTPS**(FastAPI reverse proxy + Nginx / Caddy)
- [ ] **限制 CORS 域**(`CORS_ALLOWED_ORIGINS`)
- [ ] **文档上传限速 + 文件类型白名单**(防 DoS)
- [ ] **定期备份 PostgreSQL / Neo4j 数据**(PG 一个实例里装下业务表 + 向量表 + checkpointer ⇒ 备份它等于备份全部)

### 推荐项

- [ ] **启用 LangSmith / OpenTelemetry trace**(生产可观测)
- [ ] **Prometheus + Grafana 监控**(节点耗时 / 工具成功率)
- [ ] **Rate Limiting + Circuit Breaker**(防 LLM API 过载)
  → 参考 L4.05 实现
- [ ] **Prompt Injection 防御**(检索内容包裹 + 注入检测)
  → 参考 L4.07 实现

### 加分项

- [ ] **Audit log**(所有 LLM 调用 + 工具调用 + 权限变更)
- [ ] **PII 检测与脱敏**(生产环境强制)
- [ ] **红队测试**(Prompt Injection / 数据外泄)

---

## 安全相关 demo (L4.07)

VRstaff L4 课程包含企业级安全防御模式:

- **`l4_07_security_prompt_injection.py`** — Prompt 注入检测 + 检索内容包裹 + 工具权限隔离
- **`l4_05_rate_limit_circuit_breaker.py`** — 限流 + 熔断(防 LLM API 过载)
- **`l3_05_tool_engineering.py`** — 工具工程化(`@tool` + Pydantic args_schema + 权限校验)

详见 [docs/learning/interview-qa.md](./docs/learning/interview-qa.md)。

---

## 安全研究致谢

感谢以下安全研究者的贡献(可在报告者同意后加入):

<!-- 新研究者会被加入此列表,作为致谢 -->

*暂无报告者*

---

## 联系

- **GitHub Security Advisory**: https://github.com/your-org/VRstaff/security/advisories/new
- **Email**: security@vrstaff.example
- **响应时间**: 48 小时内(工作日)

---

## 版本

- 当前 SECURITY.md 版本:v1.0(2026-09-22)
- 上次更新:见 CHANGELOG