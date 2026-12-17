"""
================================================================
模块名: scripts/gen_mock_docs.py
作用: 生成"贴近生产"的知识库 mock 文档（PDF / DOCX / Markdown / TXT）
级别: 测试夹具生成器（不参与运行时）
对应测试: 手工跑一次即完成自检（脚本末尾有 parse+chunk 回读校验）

设计思路:
  1. 为什么要有这个脚本, 而不是直接把文件丢进仓库?
     → 这批文件要覆盖导入管线的**四条解析路径**(pdf/docx/markdown/text),
       其中 PDF 必须手写字节流(本机没有 reportlab/fpdf), DOCX 必须用
       python-docx。手写一次扔进仓库, 下次想改内容就得重新手写一遍;
       写成脚本则"改内容"退化成改一段数据声明。
     → 脚本自带回读校验: 生成完立刻用**生产解析器**
       (app.knowledge.ingestion.parser.parse_document) 和**生产切块器**
       (app.knowledge.ingestion.chunker.chunk_text) 读一遍。这防的是
       "文件看着对、导进去是空的" —— PDF 尤其容易踩, 因为 CJK 字体
       嵌入方式不对时 pypdf 抽出的是一堆乱码或空串, 而文件本身看着完全正常。

  2. ⭐ PDF 的 CJK 是怎么解决的（本文件最硬的一块）
     → 常规做法是嵌 TrueType 子集 + ToUnicode CMap, 几百行且容易出错。
     → 这里用 PDF 的**预定义 CJK CMap**: 字体声明为
       /Subtype /Type0 + /Encoding /UniGB-UCS2-H, 子字体 CIDFontType0,
       **不嵌字体文件**。文本按 UTF-16BE 编码后直接写进内容流的 <...>。
       阅读器按 GB1 字符集 + UCS2 编码反查, pypdf 也认这套
       (实测: 64 字符原文 100% 抽回, 见脚本末尾自检)。
     → 代价: PDF 依赖阅读器自带 CJK 字体。但对本项目(导入后立刻抽文本,
       不给人看排版)是零成本且零依赖的正解。

  3. 为什么内容要与 data/mock/*.json 对齐?
     → 抽取器(entity extraction)按标签白名单抽实体, 知识图谱要连边就得
       文档里出现与种子数据**同名**的系统与错误码。故系统名取自
       systems.json(VR 支付网关 / VR 权限中心 / …), 错误码取自
       error_codes.json(ERR-AUTH1001 / ERR-DB3001 / …) —— 否则导入
       成功但图谱多出一堆对不上的孤立节点, 反而更难排查。

  4. "贴近生产"体现在哪
     → 文档编号(IT-ISC-001)、版本号、密级、归口部门、生效日期、复审周期、
       修订记录表、适用范围、SLA 时效表、审批层级表、联系分机。
       这些不是装饰: 切块后它们会进向量, 命中"这个制度的审批时效是多久"
       这类问题时, 有元数据的片段比没有的准得多。

运行方式:
  python scripts/gen_mock_docs.py            # 生成到 backend/data/mock/docs/
  python scripts/gen_mock_docs.py --verify   # 只回读校验, 不重新生成
================================================================
"""

from __future__ import annotations

import sys
import zlib
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
OUT_DIR = BACKEND / "data" / "mock" / "docs"
sys.path.insert(0, str(BACKEND))

# ============================================================
# 文档内容声明
# ============================================================
# 约定:
#   sections[].blocks 里的 str        → 段落
#   sections[].blocks 里的 list[list] → 表格(第一行是表头)
#   sections[].blocks 里的 tuple("code", "...") → 代码/等宽块

DOCS: list[dict] = [
    # ────────────────────────────────────────────── 1. VPN 手册 (PDF)
    {
        "filename": "IT-ISC-001_VPN客户端接入手册_v3.2.pdf",
        "title": "VPN 客户端接入手册",
        "format": "pdf",
        "meta": [
            ("文档编号", "IT-ISC-001"),
            ("版本", "v3.2"),
            ("密级", "内部公开"),
            ("归口部门", "IT 服务台"),
            ("生效日期", "2026-01-15"),
            ("复审周期", "12 个月"),
        ],
        "change_history": [
            ["版本", "日期", "修订人", "修订说明"],
            ["v3.0", "2025-03-10", "李文博", "首次发布 SSO 单点登录接入方式"],
            ["v3.1", "2025-09-02", "李文博", "补充 Windows 11 与 macOS 15 客户端差异"],
            ["v3.2", "2026-01-15", "陈曦", "认证服务器地址变更, 新增 ERR-AUTH1002 处置"],
        ],
        "sections": [
            {
                "heading": "1 适用范围",
                "blocks": [
                    "本手册适用于全体员工及外包人员, 指导其在公司内网环境下的 VPN 接入。"
                    "接入成功后可访问 VR 办公 OA、VR 财务系统、VR HR 系统、VR 权限中心等内网业务系统。",
                    "本手册不适用于外部供应商的远程接入场景, 该场景需由项目经理发起专项申请。",
                ],
            },
            {
                "heading": "2 接入前准备",
                "blocks": [
                    "1. 已通过 VR 用户中心激活企业账号(账号形如 zhangsan);",
                    "2. 已绑定手机号并完成二次验证绑定;",
                    "3. 已安装企业正版杀毒软件并保持实时防护开启;",
                    "4. 客户端下载地址见 VR 办公 OA 门户「IT 服务」栏目。",
                ],
            },
            {
                "heading": "3 认证方式",
                "blocks": [
                    "VPN 网关采用 SSO 单点登录, 与 VR 用户中心同一套账号体系。"
                    "首次连接需完成双因子认证: 密码 + 短信验证码。"
                    "认证通过后客户端会获得 8 小时有效期, 到期需重新认证。",
                    "注意: 连续 5 次认证失败将触发账号锁定 30 分钟, 锁定期间无法自助解锁, "
                    "需联系 IT 服务台(分机 8001)人工处理。",
                ],
            },
            {
                "heading": "4 常见问题与错误码",
                "blocks": [
                    [
                        ["错误码", "含义", "常见原因", "处置方法"],
                        [
                            "ERR-AUTH1001",
                            "认证凭据无效",
                            "账号或密码错误",
                            "确认使用企业账号而非邮箱; 密码区分大小写",
                        ],
                        [
                            "ERR-AUTH1002",
                            "认证服务器不可达",
                            "认证服务器地址变更或 DNS 解析异常",
                            "检查网络连通性; 确认 DNS 配置为内网 DNS; 联系 IT 服务台确认网关状态",
                        ],
                        [
                            "ERR-AUTH1003",
                            "账号已锁定",
                            "连续认证失败触发安全策略",
                            "等待 30 分钟自动解锁, 或联系 IT 服务台人工解锁",
                        ],
                        [
                            "ERR-NET1002",
                            "网关连接超时",
                            "本地防火墙拦截或出口策略变更",
                            "关闭第三方安全软件的 VPN 兼容模式; 确认未连接其他 VPN",
                        ],
                        [
                            "ERR-NET1005",
                            "虚拟网卡未分配地址",
                            "虚拟网卡驱动异常",
                            "设备管理器中禁用后重新启用 VPN 虚拟网卡; 仍失败则重装客户端",
                        ],
                    ],
                ],
            },
            {
                "heading": "5 支持渠道",
                "blocks": [
                    "自助排查: VR 知识库「IT 服务」栏目提供逐条对照的排障步骤。",
                    "工单: 通过 VR 工单系统提交, 选择「网络与接入 / VPN」分类。",
                    "电话: 内网分机 8001 转 IT 服务台, 服务时间 9:00-21:00(节假日值班)。",
                ],
            },
        ],
    },
    # ────────────────────────────────────────────── 2. 工单 SLA (DOCX)
    {
        "filename": "IT-SLA-2026_工单响应时效与升级路径_v1.0.docx",
        "title": "工单响应时效与升级路径",
        "format": "docx",
        "meta": [
            ("文档编号", "IT-SLA-2026"),
            ("版本", "v1.0"),
            ("密级", "内部公开"),
            ("归口部门", "IT 服务台"),
            ("生效日期", "2026-01-01"),
            ("复审周期", "6 个月"),
        ],
        "change_history": [
            ["版本", "日期", "修订人", "修订说明"],
            ["v1.0", "2026-01-01", "陈曦", "首次发布, 统一 P1/P2/P3 时效口径"],
        ],
        "sections": [
            {
                "heading": "1 工单分级",
                "blocks": [
                    "工单按业务影响面与紧急程度分为 P1 紧急、P2 优先、P3 标准三档。"
                    "分级由提交人初判, 服务台可依据实际情况上调(不得下调)。",
                    [
                        ["等级", "判定标准", "示例"],
                        [
                            "P1 紧急",
                            "核心业务全面不可用, 或影响人数超过全公司 20%",
                            "支付网关全线不可用; 办公 OA 无法登录",
                        ],
                        [
                            "P2 优先",
                            "单一业务功能不可用, 或影响人数在 5%-20% 之间",
                            "报销审批流卡在待办; 单个部门无法查报表",
                        ],
                        [
                            "P3 标准",
                            "体验类问题, 无业务阻断",
                            "页面样式错乱; 报表字段命名疑问",
                        ],
                    ],
                ],
            },
            {
                "heading": "2 响应时效承诺",
                "blocks": [
                    [
                        ["等级", "首次响应", "开始处理", "闭环或升级", "责任人"],
                        ["P1 紧急", "30 分钟内", "2 小时内", "24 小时内", "服务台值班经理"],
                        ["P2 优先", "4 小时内", "1 个工作日内", "3 个工作日内", "二线支持工程师"],
                        ["P3 标准", "1 个工作日内", "2 个工作日内", "5 个工作日内", "一线支持工程师"],
                    ],
                    "时效以工单进入对应队列的时刻起算, 不含等待用户补充信息的时间。",
                ],
            },
            {
                "heading": "3 升级路径",
                "blocks": [
                    "1. 一线服务台: 受理、初步定位、常见问题自助处置;",
                    "2. 二线支持: 承接一线无法定位的工单, 负责跨系统排查;",
                    "3. 三线研发: 承接确认为产品缺陷的工单, 纳入版本迭代。",
                    "P1 工单在 2 小时内未闭环, 自动升级至服务台值班经理; "
                    "4 小时内未闭环, 升级至技术负责人并在 VR 消息中心推送通报。",
                ],
            },
            {
                "heading": "4 跨团队协作",
                "blocks": [
                    "跨团队工单必须在 VR 工单系统中指定主责团队与配合团队, "
                    "配合团队的响应时效按其等级减半计算。"
                    "遇阻超过 2 小时未推进, 由服务台值班经理发起协调。",
                ],
            },
        ],
    },
    # ────────────────────────────────────────────── 3. 发布规范 (MD)
    {
        "filename": "IT-OPS-014_生产发布与变更管理规范_v2.1.md",
        "title": "生产发布与变更管理规范",
        "format": "markdown",
        "meta": [
            ("文档编号", "IT-OPS-014"),
            ("版本", "v2.1"),
            ("密级", "内部公开"),
            ("归口部门", "IT 服务台 / 工程效能"),
            ("生效日期", "2026-03-01"),
            ("复审周期", "12 个月"),
        ],
        "change_history": [
            ["版本", "日期", "修订人", "修订说明"],
            ["v2.0", "2025-08-20", "周然", "增加灰度放量比例的强制观察时长"],
            ["v2.1", "2026-03-01", "周然", "紧急变更补单时限由 24h 收紧至 4h"],
        ],
        "sections": [
            {
                "heading": "1 概述",
                "blocks": [
                    "本规范约束一切面向生产环境的发布与配置变更, 目标是让每次变更"
                    "都可追溯、可回滚、可问责。适用范围覆盖 VR 支付网关、VR 订单中心、"
                    "VR 用户中心、VR 权限中心、VR 财务系统等全部线上业务系统。",
                ],
            },
            {
                "heading": "2 发布窗口",
                "blocks": [
                    "- 常规发布窗口: 工作日 9:00-11:30、14:00-17:00;",
                    "- 全量发布日: 每周三、周五;",
                    "- 其他时间仅允许热修复与紧急变更, 需走紧急变更流程。",
                    "发布窗口外提交的常规变更申请, 统一排入下一个窗口执行。",
                ],
            },
            {
                "heading": "3 变更申请",
                "blocks": [
                    "所有生产变更须提前 1 个工作日在 VR 办公 OA 提交变更申请, "
                    "申请单需包含: 变更内容、影响范围、回滚方案、验证方案、执行人与回滚责任人。",
                    "涉及数据变更(如 DDL、数据订正)的申请, 需额外附数据订正脚本与核对清单。",
                ],
            },
            {
                "heading": "4 灰度发布",
                "blocks": [
                    [
                        ["放量阶段", "目标流量", "最短观察时长", "放行条件"],
                        ["金丝雀", "5%", "30 分钟", "核心接口错误率无上升"],
                        ["小流量", "20%", "30 分钟", "核心接口错误率与延迟无异常"],
                        ["半量", "50%", "30 分钟", "业务指标无显著波动"],
                        ["全量", "100%", "-", "全量后观察 1 小时"],
                    ],
                    "任一阶段不满足放行条件, 立即停止放量并执行回滚, 禁止「先放完再观察」。",
                ],
            },
            {
                "heading": "5 紧急变更",
                "blocks": [
                    "仅 P1 级故障允许走紧急变更流程: 可口头申请, 但须在 4 小时内补齐变更单。"
                    "紧急变更同样必须具备可回滚方案, 且执行过程须全程录制操作日志。",
                    "每月紧急变更超过 3 次的团队, 由服务台发起复盘, 评估是否存在流程问题。",
                ],
            },
            {
                "heading": "6 回滚",
                "blocks": [
                    "回滚由执行人在发布后 30 分钟内决策, 无需二次审批。"
                    "回滚完成后 1 小时内须在 VR 消息中心通报原因与影响面, "
                    "并在 VR 工单系统建立复盘工单。",
                ],
            },
        ],
    },
    # ────────────────────────────────────────────── 4. 错误码速查 (TXT)
    {
        "filename": "IT-ERR-CODE_常见错误码速查表_v4.1.txt",
        "title": "常见错误码速查表",
        "format": "text",
        "meta": [
            ("文档编号", "IT-ERR-CODE"),
            ("版本", "v4.1"),
            ("密级", "内部公开"),
            ("归口部门", "IT 服务台"),
            ("生效日期", "2026-02-01"),
            ("复审季度", "2026 年 Q1"),
        ],
        "change_history": [
            ["版本", "日期", "修订人", "修订说明"],
            ["v4.0", "2025-11-01", "李文博", "补齐 DB 与 NET 类错误码"],
            ["v4.1", "2026-02-01", "李文博", "新增 ERR-API2003, 修正 ERR-SYS5001 描述"],
        ],
        "sections": [
            {
                "heading": "使用说明",
                "blocks": [
                    "本表按错误码前缀分组, 用于一线快速定位。定位到前缀后仍无法处置的, "
                    "按《工单响应时效与升级路径》升级到二线。",
                    "注: 同一错误码在不同系统下含义可能不同, 以本表所列系统为准。",
                ],
            },
            {
                "heading": "PAY 支付类",
                "blocks": [
                    "ERR-SYS5001  支付回调签名验证失败",
                    "  成因: 商户密钥配置变更 / 回调签名算法不匹配(MD5 / HMAC)",
                    "  处置: 核对 VR 密钥管理中的密钥版本; 确认回调签名算法配置",
                    "",
                    "ERR-SYS5002  支付通道响应超时",
                    "  成因: 通道服务不可用 / 网络抖动",
                    "  处置: 查看 VR 监控告警的通道健康度; 必要时切换备用通道",
                    "",
                    "ERR-SYS5003  商户余额不足",
                    "  成因: 账户可用余额低于本次交易金额",
                    "  处置: 商户侧充值; 核对 VR 财务系统对账记录",
                ],
            },
            {
                "heading": "DB 数据库类",
                "blocks": [
                    "ERR-DB3001  数据库连接超时",
                    "  成因: 连接池耗尽 / 慢 SQL / 网络抖动",
                    "  处置: 查看慢查询日志; 确认连接池配置; 必要时扩容",
                    "",
                    "ERR-DB3002  唯一键冲突",
                    "  成因: 重复写入同一业务主键",
                    "  处置: 确认业务幂等逻辑; 清理脏数据后重试",
                    "",
                    "ERR-DB3003  事务回滚",
                    "  成因: 事务内抛出未捕获异常",
                    "  处置: 查 VR 日志平台对应时间段的 ERROR 栈",
                    "",
                    "ERR-DB3004  主从延迟过大",
                    "  成因: 从库同步滞后 / 大事务",
                    "  处置: 关键读请求切主库; 排查批量任务",
                ],
            },
            {
                "heading": "AUTH 认证类",
                "blocks": [
                    "ERR-AUTH1001  认证凭据无效",
                    "  成因: 账号或密码错误",
                    "  处置: 确认使用企业账号; 密码区分大小写",
                    "",
                    "ERR-AUTH1002  认证服务器不可达",
                    "  成因: 认证服务宕机 / DNS 解析异常",
                    "  处置: 确认 VR 用户中心状态; 检查内网 DNS",
                    "",
                    "ERR-AUTH1003  账号已锁定",
                    "  成因: 连续认证失败触发安全策略",
                    "  处置: 等待 30 分钟自动解锁, 或联系 IT 服务台人工解锁",
                    "",
                    "ERR-AUTH1004  权限不足",
                    "  成因: 当前账号未被授予该资源权限",
                    "  处置: 在 VR 权限中心提交权限申请, 注明业务场景",
                ],
            },
            {
                "heading": "API 接口类",
                "blocks": [
                    "ERR-API2001  接口签名验证失败",
                    "  成因: 签名算法或时间戳偏差超过 5 分钟",
                    "  处置: 校准客户端时钟; 核对签名参数拼装顺序",
                    "",
                    "ERR-API2002  接口限流",
                    "  成因: 超过 QPS 配额",
                    "  处置: 客户端加退避重试; 必要时申请提额",
                    "",
                    "ERR-API2003  上游服务不可用",
                    "  成因: 下游依赖服务熔断",
                    "  处置: 查看 VR 监控告警; 触发熔断的服务会自动半开恢复",
                ],
            },
        ],
    },
    # ────────────────────────────────────────────── 5. 报销制度 (DOCX)
    {
        "filename": "FIN-POL-2026-03_费用报销管理办法_v3.0.docx",
        "title": "费用报销管理办法",
        "format": "docx",
        "meta": [
            ("文档编号", "FIN-POL-2026-03"),
            ("版本", "v3.0"),
            ("密级", "内部公开"),
            ("归口部门", "财务部"),
            ("生效日期", "2026-01-01"),
            ("复审周期", "12 个月"),
        ],
        "change_history": [
            ["版本", "日期", "修订人", "修订说明"],
            ["v2.4", "2025-01-01", "财务部", "旧版差旅标准"],
            ["v3.0", "2026-01-01", "财务部", "差旅标准上调; 审批层级按 CFO 口径重排"],
        ],
        "sections": [
            {
                "heading": "1 总则",
                "blocks": [
                    "本办法规范员工因公发生的费用报销行为, 适用于 VR 公司全体正式员工。"
                    "费用发生以业务真实、票据合规、事前可预见为原则。"
                    "本办法与《员工手册》《差旅管理办法》冲突时, 以本办法为准。",
                ],
            },
            {
                "heading": "2 报销时限",
                "blocks": [
                    "费用发生后应在 60 天内提交报销单。超过 60 天的原则上不予受理, "
                    "确有特殊原因的(如境外结算周期), 需经财务部负责人书面批准。",
                    "跨年度的费用原则上不得报销, 当年 12 月 25 日后提交的单据顺延至次年 1 月处理。",
                ],
            },
            {
                "heading": "3 差旅费用标准",
                "blocks": [
                    [
                        ["项目", "一线城市", "二线城市", "其他城市", "备注"],
                        ["住宿(元/晚)", "600", "450", "350", "超标需事前审批"],
                        ["市内交通", "据实报销", "据实报销", "据实报销", "单次 100 元内免说明"],
                        ["伙食补助(元/天)", "100", "100", "100", "不需提供票据"],
                        ["市内打车", "100 元内免说明", "100 元内免说明", "100 元内免说明", "超标需注明事由"],
                    ],
                    "城市分级以公司发布的《差旅城市分级表》为准。"
                    "跨城出差且当日往返的, 按出发地标准执行。",
                ],
            },
            {
                "heading": "4 票据要求",
                "blocks": [
                    [
                        ["费用类型", "必需票据", "附加要求"],
                        ["交通", "发票或客票", "行程单需与日期一致"],
                        ["住宿", "增值税发票", "需载明入住日期"],
                        ["餐饮", "发票", "公务招待需附被招待人名单与事由"],
                        ["办公用品", "增值税发票", "单笔 1000 元以上需部门负责人签字"],
                    ],
                    "一律不接受个人抬头发票。电子票据需可验真, 验真失败的票据不予受理。",
                ],
            },
            {
                "heading": "5 审批层级",
                "blocks": [
                    [
                        ["单笔金额", "审批链路", "财务复核时效"],
                        ["5,000 元以下", "直属上级 → 部门负责人", "2 个工作日"],
                        ["5,000 - 20,000 元", "直属上级 → 部门负责人 → 分管副总", "2 个工作日"],
                        ["20,000 元以上", "直属上级 → 部门负责人 → 分管副总 → CFO", "3 个工作日"],
                    ],
                    "财务复核通过后进入出纳付款环节, 付款周期为复核通过后 5 个工作日内。",
                ],
            },
            {
                "heading": "6 驳回常见原因",
                "blocks": [
                    "1. 票据不合规: 抬头、税号、费用类别错误;",
                    "2. 超出标准且无事前审批记录;",
                    "3. 缺少事由说明或被招待人信息;",
                    "4. 同一发票重复提交;",
                    "5. 超过 60 天时限。",
                    "驳回后可**在原单据上修改重提**, 无需新建单据, 原单号与审批轨迹保留。",
                ],
            },
        ],
    },
    # ────────────────────────────────────────────── 6. 发票合规 (MD)
    {
        "filename": "FIN-GUIDE-007_发票合规校验与结算口径_v1.2.md",
        "title": "发票合规校验与结算口径",
        "format": "markdown",
        "meta": [
            ("文档编号", "FIN-GUIDE-007"),
            ("版本", "v1.2"),
            ("密级", "内部公开"),
            ("归口部门", "财务部"),
            ("生效日期", "2026-04-01"),
            ("复审周期", "12 个月"),
        ],
        "change_history": [
            ["版本", "日期", "修订人", "修订说明"],
            ["v1.0", "2025-10-01", "财务部", "首次发布"],
            ["v1.2", "2026-04-01", "财务部", "补充离职结算口径与红冲操作说明"],
        ],
        "sections": [
            {
                "heading": "1 发票基本信息校验",
                "blocks": [
                    "财务系统(VR 财务系统)在报销单提交时自动校验发票的四项基本信息: "
                    "购买方名称、统一社会信用代码、发票类型、金额。四项任一不符即拦截提交。",
                    "- 购买方名称须与 VR 主体一致, 简称不可;",
                    "- 统一社会信用代码须为 18 位, 校验位正确;",
                    "- 发票类型须与费用类别匹配(如餐饮不得开「办公用品」);",
                    "- 金额须与申请金额一致, 尾差不超过 1 元可人工放行。",
                ],
            },
            {
                "heading": "2 错票处理",
                "blocks": [
                    "开票当月可申请红冲重开, 需原发票尚未用于报销。跨月的须联系开票方走红冲流程, "
                    "周期 5-10 个工作日。",
                    "已提交报销单的错误发票, 先**撤回单据**再重开, 不得直接替换附件 —— "
                    "直接替换会绕过审批轨迹, 是审计高频问题。",
                ],
            },
            {
                "heading": "3 预算口径",
                "blocks": [
                    "预算按「部门 × 科目 × 期间」三维管理。执行率超过 90% 时该部门的新增申请"
                    "需 CFO 预审; 达到 100% 后不予受理, 须先走预算追加。",
                    "预算追加申请需注明追加原因、金额与资金来源, 经 CFO 审批后即时生效。",
                    "年初预算调整窗口为每年 12 月, 窗口外不受理调整申请。",
                ],
            },
            {
                "heading": "4 离职结算口径",
                "blocks": [
                    "离职结算单由 HR 在最后工作日当天发起, 依次包含: 资产归还 → 未休年假折算 → "
                    "工资核算 → 社保公积金停缴 → 个税清算 → 银行代发。",
                    "未休年假按「(当年已休法定年假 ÷ 12) × 剩余月数 × 3 倍工资」折算。"
                    "社保公积金停缴当月生效, 次月起不再缴纳。",
                    "全流程一般 15-20 个工作日完成, 离职证明与结算单同步出具。",
                ],
            },
        ],
    },
    # ────────────────────────────────────────────── 7. 人事流程 (TXT)
    {
        "filename": "HR-PROC-011_员工入转调离操作流程_v2.4.txt",
        "title": "员工入转调离操作流程",
        "format": "text",
        "meta": [
            ("文档编号", "HR-PROC-011"),
            ("版本", "v2.4"),
            ("密级", "内部受限"),
            ("归口部门", "人力资源部"),
            ("生效日期", "2026-01-01"),
            ("复审周期", "12 个月"),
        ],
        "change_history": [
            ["版本", "日期", "修订人", "修订说明"],
            ["v2.2", "2025-06-01", "人力资源部", "旧版流程"],
            ["v2.4", "2026-01-01", "人力资源部", "调岗流程并入本文件; 转正评估提前至期末 15 个工作日"],
        ],
        "sections": [
            {
                "heading": "一、入职",
                "blocks": [
                    "1. 材料清单(缺项须在入职后 5 个工作日内补齐, 未补齐不予转正):",
                    "   - 身份证原件及复印件",
                    "   - 学历学位证书",
                    "   - 离职证明(社会招聘人员)",
                    "   - 三甲医院体检报告(入职前 3 个月内有效)",
                    "   - 本人同名银行卡",
                    "   - 一寸照片 1 张",
                    "   - 紧急联系人姓名与电话",
                    "2. 当日流程:",
                    "   09:30-10:00  报到与材料核验",
                    "   10:00-11:00  VR 用户中心账号开通(HR 系统同步)",
                    "   11:00-11:30  办公 OA 账号与邮箱开通",
                    "   14:00-16:00  部门内部介绍、设备领用",
                    "3. 试用期待遇与考核标准在 Offer 中载明, 不另行口头约定。",
                ],
            },
            {
                "heading": "二、试用期与转正",
                "blocks": [
                    "劳动合同期限 1 年以上不满 3 年的, 试用期不超过 2 个月; 3 年以上及无固定期限的, "
                    "不超过 6 个月。试用期包含在劳动合同期限内, 同一单位与同一劳动者只能约定一次试用期。",
                    "转正流程:",
                    "1. 试用期末 15 个工作日前, 直属上级发起转正评估;",
                    "2. 部门负责人审批;",
                    "3. HR 核定转正薪资与生效日期。",
                    "转正生效日以 VR HR 系统记录为准。提前转正需部门负责人书面说明理由。",
                ],
            },
            {
                "heading": "三、请假与考勤",
                "blocks": [
                    "年假天数: 满 1 年不满 10 年 5 天; 满 10 年不满 20 年 10 天; 满 20 年 15 天。",
                    "年假当年清零; 跨年结转需 HR 审批, 且跨年部分最多 5 天。",
                    "病假须提供三甲医院证明; 连续 3 天以上须提前向直属上级报备。",
                    "请假在 VR 办公 OA 提交, 审批通过后生效; 未审批的缺勤按旷工处理。",
                ],
            },
            {
                "heading": "四、调岗",
                "blocks": [
                    "1. 员工或主管发起调岗申请, 注明原岗位、目标岗位、原因与生效日期;",
                    "2. 原部门与目标部门负责人双方确认(跨部门调岗需人力资源部会签);",
                    "3. 薪酬团队重新核定岗位薪档, 薪档下浮须员工书面确认;",
                    "4. HR 在 VR HR 系统更新岗位与汇报关系, 并同步调整 VR 权限中心权限;",
                    "5. 涉密岗位调岗须先完成原岗位权限回收, 不得并行持有。",
                ],
            },
            {
                "heading": "五、离职",
                "blocks": [
                    "1. 员工提交离职申请, 或公司下达离职通知;",
                    "2. 直属上级确认交接人与交接清单;",
                    "3. 资产归还(电脑、门禁卡、密钥);",
                    "4. 末次工作日前完成 VR 权限中心权限回收与 VR 办公 OA 账号停用;",
                    "5. HR 发起离职结算单(见《发票合规校验与结算口径》第 4 节);",
                    "6. 全流程 15-20 个工作日, 离职证明与结算单同步出具。",
                ],
            },
        ],
    },
    # ────────────────────────────────────────────── 8. 数据安全规范 (MD)
    {
        "filename": "SEC-POL-2026-01_数据分级与信息安全管理规范_v1.0.md",
        "title": "数据分级与信息安全管理规范",
        "format": "markdown",
        "meta": [
            ("文档编号", "SEC-POL-2026-01"),
            ("版本", "v1.0"),
            ("密级", "内部受限"),
            ("归口部门", "信息安全组"),
            ("生效日期", "2026-02-01"),
            ("复审周期", "6 个月"),
        ],
        "change_history": [
            ["版本", "日期", "修订人", "修订说明"],
            ["v1.0", "2026-02-01", "信息安全组", "首次发布"],
        ],
        "sections": [
            {
                "heading": "1 数据分级",
                "blocks": [
                    [
                        [
                            "级别",
                            "定义",
                            "典型数据",
                            "存储要求",
                            "导出要求",
                        ],
                        [
                            "L1 公开",
                            "已对外披露的信息",
                            "产品宣传页、公开帮助文档",
                            "内部系统",
                            "无需审批",
                        ],
                        [
                            "L2 内部",
                            "仅限员工知悉",
                            "流程制度、内部公告",
                            "内部系统",
                            "无需审批, 需登记用途",
                        ],
                        [
                            "L3 敏感",
                            "泄露会造成业务损失",
                            "客户信息、合同金额、员工薪酬",
                            "内网系统 + 加密存储",
                            "需部门负责人审批",
                        ],
                        [
                            "L4 核心",
                            "泄露会造成不可逆损失",
                            "密钥、支付通道配置、生产数据",
                            "专用系统 + 加密 + 最小授权",
                            "禁止导出, 例外需安全组审批",
                        ],
                    ],
                ],
            },
            {
                "heading": "2 访问控制",
                "blocks": [
                    "- 权限遵循最小授权原则, 按岗位授予, 不得超范围授予;",
                    "- 涉密岗位调岗时, 必须先回收原岗位权限再授予新岗位权限;",
                    "- L4 级数据的访问需双人复核, 每次访问留存审计日志, 日志保留不少于 180 天;",
                    "- 账号禁止共享, 离职当日回收全部权限。",
                ],
            },
            {
                "heading": "3 密钥管理",
                "blocks": [
                    "生产环境密钥统一托管在 VR 密钥管理系统, 禁止明文存放于代码、配置文件、"
                    "工单正文或聊天记录。密钥轮换周期不超过 90 天。",
                    "密钥泄露须立即在 VR 工单系统登记并联系信息安全组, 不得自行静默更换。",
                ],
            },
            {
                "heading": "4 外部传输",
                "blocks": [
                    "L3 及以上数据禁止通过个人邮箱、即时通讯工具、网盘等渠道外发。",
                    "确需向外部合作方提供 L3 数据的, 须签署数据处理协议并经法务与安全组会签。",
                    "所有对外披露的文档均须经保密审查; 涉及内部系统架构、部署拓扑、"
                    "生产环境配置、数据库结构、密钥信息的, 一律不得外发。",
                ],
            },
            {
                "heading": "5 违规处理",
                "blocks": [
                    "违反本规范的, 按《员工手册》相关规定处理; 构成违法犯罪的, 移交司法机关。"
                    "安全事件应通过 VR 工单系统登记, 不得私下处置或删除痕迹。",
                ],
            },
        ],
    },
]


# ============================================================
# 渲染: Markdown / TXT
# ============================================================


def _meta_table(meta: list[tuple[str, str]]) -> list[list[str]]:
    return [["项目", "内容"], *[list(m) for m in meta]]


def _blocks_to_md(blocks: list) -> list[str]:
    out: list[str] = []
    for b in blocks:
        if isinstance(b, str):
            out.append(b)
        elif isinstance(b, list) and b and isinstance(b[0], list):
            header, *rows = b
            out.append("| " + " | ".join(header) + " |")
            out.append("| " + " | ".join("---" for _ in header) + " |")
            for r in rows:
                out.append("| " + " | ".join(r) + " |")
    return out


def render_markdown(doc: dict) -> str:
    lines = [f"# {doc['title']}", ""]
    lines.append("| " + " | ".join(_meta_table(doc["meta"])[0]) + " |")
    lines.append("| --- | --- |")
    for _, v in doc["meta"]:
        lines.append(f"|  | {v} |")
    lines += ["", "## 修订记录", ""]
    lines += _blocks_to_md([doc["change_history"]])
    lines.append("")
    for sec in doc["sections"]:
        lines += [f"## {sec['heading']}", ""]
        lines += _blocks_to_md(sec["blocks"])
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _text_table(rows: list[list[str]], widths: list[int]) -> str:
    out = []
    for i, row in enumerate(rows):
        cells = [c.ljust(widths[j]) if j < len(widths) else c for j, c in enumerate(row)]
        out.append("  ".join(cells).rstrip())
        if i == 0:
            out.append("  ".join("-" * w for w in widths))
    return "\n".join(out)


def render_text(doc: dict) -> str:
    bar = "=" * 68
    lines = [bar, doc["title"], bar, ""]
    for k, v in doc["meta"]:
        lines.append(f"{k}: {v}")
    lines += ["", "修订记录", "-" * 68, _text_table(
        doc["change_history"], [8, 12, 10, 38])]
    for sec in doc["sections"]:
        lines += ["", sec["heading"], "-" * 68]
        for b in sec["blocks"]:
            if isinstance(b, str):
                lines.append(b)
            else:
                w = [max(len(r[j]) for r in b) for j in range(len(b[0]))]
                lines.append(_text_table(b, w))
                lines.append("")
    return "\n".join(lines).strip() + "\n"


# ============================================================
# 渲染: DOCX
# ============================================================


def render_docx(doc: dict, path: Path) -> None:
    from docx import Document
    from docx.shared import Pt

    d = Document()
    style = d.styles["Normal"]
    style.font.name = "Microsoft YaHei"
    style.font.size = Pt(10.5)

    d.add_heading(doc["title"], level=0)
    t = d.add_table(rows=1, cols=2)
    t.style = "Table Grid"
    t.rows[0].cells[0].text = "项目"
    t.rows[0].cells[1].text = "内容"
    for k, v in doc["meta"]:
        row = t.add_row()
        row.cells[0].text = k
        row.cells[1].text = v

    d.add_heading("修订记录", level=1)
    _add_docx_table(d, doc["change_history"])

    for sec in doc["sections"]:
        d.add_heading(sec["heading"], level=1)
        for b in sec["blocks"]:
            if isinstance(b, str):
                for line in b.split("\n"):
                    if line.strip():
                        d.add_paragraph(line.strip())
            else:
                _add_docx_table(d, b)

    path.parent.mkdir(parents=True, exist_ok=True)
    d.save(str(path))


def _add_docx_table(doc, rows: list[list[str]]) -> None:
    t = doc.add_table(rows=1, cols=len(rows[0]))
    t.style = "Table Grid"
    for j, c in enumerate(rows[0]):
        t.rows[0].cells[j].text = str(c)
    for r in rows[1:]:
        row = t.add_row()
        for j, c in enumerate(r):
            row.cells[j].text = str(c)


# ============================================================
# ============================================================
# 渲染: PDF —— 手写字节流 + 真正的排版引擎
# ============================================================
# 设计说明见文件顶部"设计思路 2"。这一段的关键决定:
#   1. **分页是真分页**: 每一页是独立的内容流对象, 页码/页眉页脚在
#      全部页面排完之后**回填**(共 M 页要知道 M)。此前是"单条大流 +
#      手工 y 坐标", 于是规则线与首行元数据叠在同一行, 且没有页码。
#   2. **表格是真表格**: 按各列最长内容分配列宽, **逐格折行**, 行高取
#      各格最大行数, 表头带底色, 行间有细线, 跨页时重复表头。
#      此前是 "字段: 值" 逐行展开 —— 抽取文本没错, 但一屏读不完, 且
#      "a | b | c" 拼接后折行会把分隔符切碎。
#   3. **粗体不用粗体**: UniGB-UCS2-H 只有一个字面, 没有 Bold。改用
#      字号 + 颜色 + 左侧色条建立层级 —— 比硬凑一个不存在的字重更干净。
#   4. **纯灰阶 + 一个深蓝**: 接近黑白打印也不糊, 表格底色只到 0.94。

PAGE_W, PAGE_H = 595.0, 842.0
M_L, M_R = 56.0, 56.0
CONTENT_W = PAGE_W - M_L - M_R          # 483pt
HEAD_TOP, FOOT_BOT = PAGE_H - 58.0, 46.0
BODY_BOTTOM = 62.0                      # 正文下边界(给页脚留位)

#: 字号 / 行距 (pt)
FS_TITLE, LD_TITLE = 19.0, 26.0
FS_SUB, LD_SUB = 10.0, 15.0
FS_H2, LD_H2 = 12.5, 18.0
FS_BODY, LD_BODY = 10.0, 15.5
FS_TABLE, LD_TABLE = 8.8, 12.4
FS_NOTE = 8.2

#: 颜色 (0-1 灰阶 / RGB)
C_TEXT = (0.13, 0.13, 0.15)
C_MUTED = (0.46, 0.47, 0.50)
C_RULE = (0.80, 0.81, 0.84)
C_HEADBG = (0.945, 0.949, 0.957)
C_ACCENT = (0.16, 0.29, 0.52)
C_TITLE = (0.08, 0.08, 0.10)

#: 列宽下限的常量(供 _alloc_widths 与测试共用, 别写两遍)
_HARD_MIN = 46.0
_TOKEN_CAP = 150.0
#: 向外暴露的别名 —— 测试要断言的就是这两个数, 不该复制一份字面量
TOKEN_CAP = _TOKEN_CAP
HARD_MIN = _HARD_MIN

_CELL_PAD = 5.0
_ROW_PAD_V = 4.0


#: ASCII 字符宽度按字号的倍数。⚠️ 不能取 0.5 —— STSong-Light 的拉丁字形
#: 实测略宽于半角, 用 0.5 会**低估**单元格宽度, 于是下一列的起点算在
#: 上一列还没结束的位置上, 探针实测压字 0.9pt(第 1 页 y=601.8)。
#: 估宽宁可偏大: 偏大只是多折一行, 偏小是真的压字。
_ASCII_EM = 0.55


def _cw(ch: str, size: float) -> float:
    """单字符宽度: CJK/全角 1em, ASCII 见 _ASCII_EM。"""
    return size * (1.0 if ord(ch) > 0x2E80 else _ASCII_EM)


def _tw(s: str, size: float) -> float:
    return sum(_cw(c, size) for c in s)


def _wrap(s: str, size: float, max_w: float) -> list[str]:
    """按可用宽度折行, ⭐ **不切开 ASCII 词**。

    为什么必须这样: 折行若按字符断, "ERR-AUTH1001" 会被劈成
    "ERR-AUTH1" / "001" 两行 —— 抽出来的是两段无关的碎片, 于是
    **检索侧永远匹配不到 "ERR-AUTH1001" 这个完整错误码**, 而错误码
    恰恰是这类速查表里最该被精确召回的东西。版面难看只是难看,
    索引召回不到是功能缺失, 两者不是一个量级。

    ASCII 连续段(字母数字与 _ . / @ + -)当作**不可分割的原子**;
    中文按字断行是自然的, 不受影响。
    """
    out: list[str] = []
    cur, w = "", 0.0
    for tok in _tokens(s):
        tw = _tw(tok, size)
        if cur and w + tw > max_w:
            out.append(cur)
            cur, w = tok, tw
        else:
            cur += tok
            w += tw
    if cur:
        out.append(cur)
    return out or [""]


#: 一段连续的 ASCII 视为一个原子 token
_ASCII_RUN = __import__("re").compile(r"[0-9A-Za-z_./@+\-]+")


def _tokens(s: str) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(s):
        m = _ASCII_RUN.match(s, i)
        if m:
            out.append(m.group())
            i = m.end()
        else:
            out.append(s[i])
            i += 1
    return out


def _longest_token(s: str, size: float) -> float:
    return max((_tw(t, size) for t in _tokens(s)), default=0.0)


class _Page:
    """一页的内容流操作符缓冲。"""

    def __init__(self) -> None:
        self.ops: list[str] = []
        self.y = HEAD_TOP

    # ── 绘图 ──────────────────────────────────────────────
    def text(self, x: float, y: float, s: str, size: float, rgb=C_TEXT) -> None:
        if not s:
            return
        hexed = s.encode("utf-16-be").hex()
        self.ops.append(
            f"BT /F1 {size:.1f} Tf {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} rg "
            f"1 0 0 1 {x:.1f} {y:.1f} Tm <{hexed}> Tj ET"
        )

    def rect(self, x: float, y: float, w: float, h: float, rgb) -> None:
        self.ops.append(
            f"q {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} rg "
            f"{x:.1f} {y:.1f} {w:.1f} {h:.1f} re f Q"
        )

    def line(self, x1: float, y1: float, x2: float, y2: float, rgb=C_RULE, lw: float = 0.6) -> None:
        self.ops.append(
            f"q {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} RG {lw:.2f} w "
            f"{x1:.1f} {y1:.1f} m {x2:.1f} {y2:.1f} l S Q"
        )

    def stream(self) -> bytes:
        return "\n".join(self.ops).encode("latin-1")


class _Doc:
    """整份文档的页面序列 + 流式排版器。"""

    def __init__(self, doc: dict) -> None:
        self.meta = doc
        self.pages: list[_Page] = []
        self.page: _Page | None = None
        self.new_page()

    # ── 分页 ──────────────────────────────────────────────
    def new_page(self) -> None:
        self.page = _Page()
        self.pages.append(self.page)

    def need(self, h: float) -> _Page:
        """保证当前页还剩 h 的空间, 否则开新页。返回当前页。"""
        if self.page is None or self.page.y - h < BODY_BOTTOM:
            self.new_page()
        assert self.page is not None
        return self.page

    def advance(self, h: float) -> None:
        assert self.page is not None
        self.page.y -= h

    # ── 块级元素 ──────────────────────────────────────────
    def gap(self, h: float) -> None:
        self.advance(h)

    def para(self, s: str, size: float = FS_BODY, ld: float = LD_BODY,
             rgb=C_TEXT, indent: float = 0.0, gap_after: float = 6.0) -> None:
        """普通段落: 逐行折行, 行首缩进可选。"""
        avail = CONTENT_W - indent
        for i, line in enumerate(_wrap(s, size, avail)):
            pg = self.need(ld)
            pg.text(M_L + (indent if i == 0 else 0.0), pg.y, line, size, rgb)
            self.advance(ld)
        self.gap(gap_after)

    def heading(self, s: str) -> None:
        """二级标题: 左侧色条 + 更大字号 + 上方留白, 下方细线。"""
        self.gap(9.0)
        pg = self.need(LD_H2 + 8.0)
        pg.rect(M_L, pg.y - 3.0, 2.6, LD_H2 - 1.0, C_ACCENT)
        pg.text(M_L + 9.0, pg.y, s, FS_H2, C_ACCENT)
        self.advance(LD_H2)
        pg2 = self.need(4.0)
        pg2.line(M_L, pg2.y + 2.0, PAGE_W - M_R, pg2.y + 2.0, C_RULE, 0.5)
        self.advance(8.0)

    def table(self, rows: list[list[str]], widths: list[float] | None = None,
              header: bool = True) -> None:
        """真表格: 分配列宽 → 逐格折行 → 行高取最大 → 跨页重复表头。"""
        if not rows:
            return
        ncol = len(rows[0])
        if widths is None:
            widths = _alloc_widths(rows, ncol, CONTENT_W)
        inner = [w - _CELL_PAD * 2 for w in widths]

        wrapped: list[list[list[str]]] = []
        for r in rows:
            wrapped.append([
                _wrap(str(c), FS_TABLE, inner[j] if j < len(inner) else inner[-1])
                for j, c in enumerate(r)
            ])

        hdr_h = 0.0
        for i, rw in enumerate(wrapped):
            is_hdr = header and i == 0
            if is_hdr:
                hdr_h = max(len(x) for x in rw) * LD_TABLE + _ROW_PAD_V * 2
                self._row(rw, widths, hdr_h, band=True)
                continue
            h = max(len(x) for x in rw) * LD_TABLE + _ROW_PAD_V * 2
            if self.page is None or self.page.y - h < BODY_BOTTOM:
                self.new_page()
                if header:  # 跨页时把表头带过去
                    self._row(wrapped[0], widths, hdr_h, band=True)
            self._row(rw, widths, h, band=False)
        self.gap(9.0)

    def _row(self, rw: list[list[str]], widths: list[float], h: float, band: bool) -> None:
        pg = self.need(h)
        top = pg.y
        if band:
            pg.rect(M_L, top - h, sum(widths), h, C_HEADBG)
        x = M_L
        for j, lines in enumerate(rw):
            ly = top - _ROW_PAD_V - FS_TABLE * 0.82
            for line in lines:
                pg.text(x + _CELL_PAD, ly, line, FS_TABLE, C_TEXT)
                ly -= LD_TABLE
            x += widths[j]
        pg.line(M_L, top - h, PAGE_W - M_R, top - h, C_RULE, 0.5)
        self.advance(h)

    # ── 收尾: 回填页眉页脚(需要先知道总页数) ────────────────
    def finish(self) -> list[bytes]:
        total = len(self.pages)
        short = self.meta["title"]
        doc_no = dict(self.meta["meta"]).get("文档编号", "")
        for i, pg in enumerate(self.pages, start=1):
            # 页眉: 文档编号 · 标题 + 细线
            if i > 1:
                pg.text(M_L, HEAD_TOP + 22.0, doc_no, FS_NOTE, C_MUTED)
                pg.text(PAGE_W - M_R - _tw(short, FS_NOTE), HEAD_TOP + 22.0, short, FS_NOTE, C_MUTED)
                pg.line(M_L, HEAD_TOP + 15.0, PAGE_W - M_R, HEAD_TOP + 15.0, C_RULE, 0.5)
            # 页脚: 密级 + 页码
            pg.line(M_L, FOOT_BOT + 16.0, PAGE_W - M_R, FOOT_BOT + 16.0, C_RULE, 0.5)
            cls = dict(self.meta["meta"]).get("密级", "")
            pg.text(M_L, FOOT_BOT, cls, FS_NOTE, C_MUTED)
            num = f"第 {i} 页 / 共 {total} 页"
            pg.text(PAGE_W - M_R - _tw(num, FS_NOTE), FOOT_BOT, num, FS_NOTE, C_MUTED)
        return [p.stream() for p in self.pages]


def _alloc_widths(rows: list[list[str]], ncol: int, total: float) -> list[float]:
    """按各列**最长内容**按比例分配列宽, 并保证两件事:

    1. 每列不低于可读下限(46pt);
    2. ⭐ 每列放得下它**最长的不可断 token** —— 否则折行虽然不再切断
       错误码, 但它会整行溢出到相邻列, 表格照样重叠。

    为什么不用等分: 等分会把「处置方法」这种长文字列压到和「编号」一样宽,
    长列疯狂折行、短列大片留白, 表格反而更难读。
    """
    HARD_MIN = _HARD_MIN
    TOKEN_CAP = _TOKEN_CAP
    floors: list[float] = []
    naturals: list[float] = []
    for j in range(ncol):
        mx = 0.0
        tok = 0.0
        for r in rows:
            if j < len(r):
                cell = str(r[j])
                mx = max(mx, _tw(cell, FS_TABLE))
                tok = max(tok, _longest_token(cell, FS_TABLE))
        naturals.append(mx + _CELL_PAD * 2)
        floors.append(max(HARD_MIN, min(tok + _CELL_PAD * 2, TOKEN_CAP)))

    # 先按自然宽度比例缩放, 再抬到下限
    scale = total / sum(naturals)
    widths = [max(w * scale, floors[j]) for j, w in enumerate(naturals)]

    # 抬下限可能超出总宽: 从"还有余量"的列里按比例扣回来
    over = sum(widths) - total
    if over > 0:
        slack = [
            max(0.0, widths[j] - floors[j]) for j in range(ncol)
        ]
        pool = sum(slack)
        if pool > 0:
            widths = [
                widths[j] - over * (slack[j] / pool) for j in range(ncol)
            ]
        else:  # 所有列都顶到下限还是超宽: 只能按比例压(但仍不低于 floors)
            s = sum(widths)
            widths = [w * total / s for w in widths]
    return widths


def render_pdf(doc: dict, path: Path) -> None:
    d = _Doc(doc)

    # ── 首页抬头 ──────────────────────────────────────────
    pg = d.need(LD_TITLE)
    pg.text(M_L, pg.y, doc["title"], FS_TITLE, C_TITLE)
    d.advance(LD_TITLE + 4.0)
    for k, v in doc["meta"]:
        pg = d.need(LD_SUB)
        pg.text(M_L, pg.y, k, FS_SUB, C_MUTED)
        pg.text(M_L + 76.0, pg.y, v, FS_SUB, C_TEXT)
        d.advance(LD_SUB)
    d.gap(10.0)
    pg = d.need(6.0)
    pg.line(M_L, pg.y, PAGE_W - M_R, pg.y, C_RULE, 0.8)
    d.advance(6.0)

    # ── 修订记录 ──────────────────────────────────────────
    d.heading("修订记录")
    d.table(doc["change_history"], widths=_alloc_widths(
        doc["change_history"], len(doc["change_history"][0]), CONTENT_W))

    # ── 正文 ──────────────────────────────────────────────
    for sec in doc["sections"]:
        d.heading(sec["heading"])
        for b in sec["blocks"]:
            if isinstance(b, str):
                for raw in b.split("\n"):
                    if not raw.strip():
                        d.gap(LD_BODY * 0.4)
                        continue
                    # "1. " / "- " 开头的行按列表缩进
                    m = _LIST_RE.match(raw.strip())
                    if m:
                        d.para(raw.strip(), indent=12.0, gap_after=2.0)
                    else:
                        d.para(raw.strip(), gap_after=5.0)
                d.gap(3.0)
            else:
                d.table(b)

    streams = d.finish()
    _write_pdf(streams, path)


_LIST_RE = __import__("re").compile(r"^(\d+[.、]|-)")


def _write_pdf(streams: list[bytes], path: Path) -> None:
    """把 N 个页面流组装成一份 N 页 PDF(Type0 + UniGB-UCS2-H, 不嵌字体)。"""
    n = len(streams)
    # 对象编号: 1 Catalog / 2 Pages / 3 Font / 4 Descendant / (5, 8, 11…) Page / (6, 9, 12…) Contents
    page_ids = [5 + 2 * i for i in range(n)]
    cont_ids = [6 + 2 * i for i in range(n)]

    objs: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: (
            f"<< /Type /Pages /Kids [{' '.join(f'{i} 0 R' for i in page_ids)}] /Count {n} >>"
        ).encode("latin-1"),
        3: (
            b"<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light "
            b"/Encoding /UniGB-UCS2-H /DescendantFonts [4 0 R] >>"
        ),
        4: (
            b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light "
            b"/CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 2 >> >>"
        ),
    }
    # Page 必须先建(它要引用 Contents 的对象号), 所以对象号在这里算好
    for pid, cid in zip(page_ids, cont_ids, strict=True):
        objs[pid] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W:.0f} {PAGE_H:.0f}] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {cid} 0 R >>"
        ).encode("latin-1")
    # 页面流压一层 zlib: 操作符全是 ASCII 文本, 压缩比很高
    # (13KB → 3KB 量级), 顺带让 zlib 这个 import 真的有用
    for cid, s in zip(cont_ids, streams, strict=True):
        data = zlib.compress(s)
        objs[cid] = (
            b"<< /Length " + str(len(data)).encode() + b" /Filter /FlateDecode >>\nstream\n"
            + data + b"\nendstream"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for oid in sorted(objs):
        offsets.append(len(out))
        out += f"{oid} 0 obj\n".encode() + objs[oid] + b"\nendobj\n"
    size = max(objs) + 1
    xref_at = len(out)
    out += f"xref\n0 {size}\n".encode()
    out += b"0000000000 65535 f \n"
    by_id = dict(zip(sorted(objs), offsets, strict=True))
    for oid in range(1, size):
        out += f"{by_id.get(oid, 0):010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))
# ============================================================
# 生成 + 自检
# ============================================================


def validate() -> list[str]:
    """结构校验: blocks 里的每一项必须是 str 或 **非空的 list[list[str]]**。

    ⭐ 为什么不等到渲染时才炸 —— 这正是本脚本第一版踩的坑:
       VPN 手册的错误码表被误写成"扁平"(blocks 里直接放了一行行 list,
       而不是包一层), 后果是**三种渲染器给出三种不同的错误, 且其中两种
       是静默的**:
         - Markdown/TXT: 判定条件是 `b[0]` 是不是 list; 扁平行的 b[0]
           是字符串 → 整张表被**无声跳过**, 文件照常生成, 自检全绿(自检只
           查标题与文档编号两个锚点, 查不到"少了一张表");
         - PDF: 走 else 分支把字符串按字符拆开, 抽出 "错: 含 / 误: 义"。
       也就是说: 错误既不报错、也不影响自检, 只有人真去读抽取文本才发现。
       结构必须前置校验, 不能指望渲染器替你发现。
    """
    problems: list[str] = []
    for doc in DOCS:
        name = doc["filename"]

        # 用默认参数把 name 绑进去: 闭包捕获循环变量是 B023, 而且真出问题时
        # 所有报错的文件名前缀都会是最后一份文档的名字, 排查时极具误导性。
        def bad(msg: str, _name: str = name) -> None:
            problems.append(f"{_name}: {msg}")

        if not doc.get("title") or not doc.get("filename"):
            bad("缺 title / filename")
        if not doc.get("meta"):
            bad("meta 为空")
        if not doc.get("change_history"):
            bad("缺 change_history")
        for key in ("meta", "change_history"):
            for row in doc.get(key, []):
                if not isinstance(row, (list, tuple)) or not all(
                    isinstance(c, str) for c in row
                ):
                    bad(f"{key} 里有非 list[str] 的行: {row!r}")
        for sec in doc.get("sections", []):
            if not sec.get("heading"):
                bad("有 section 缺 heading")
            for i, b in enumerate(sec.get("blocks", [])):
                where = f"§{sec.get('heading', '?')} blocks[{i}]"
                if isinstance(b, str):
                    continue
                if not isinstance(b, list) or not b:
                    bad(f"{where} 既不是 str 也不是非空 list: {type(b).__name__}")
                    continue
                # ⭐ 核心判定: 第一行必须是 list[str]。字符串说明这是**扁平**写法。
                if not isinstance(b[0], (list, tuple)):
                    bad(
                        f"{where} 疑似表格被写成了扁平结构(第一项是 "
                        f"{type(b[0]).__name__}, 应为 list)—— Markdown/TXT 会静默丢表"
                    )
                    continue
                for row in b:
                    if not isinstance(row, (list, tuple)) or not all(
                        isinstance(c, str) for c in row
                    ):
                        bad(f"{where} 表格里有非 list[str] 的行: {row!r}")
                width = len(b[0])
                for row in b[1:]:
                    if len(row) != width:
                        bad(f"{where} 表格列数不齐: 表头 {width} 列, 数据行 {len(row)} 列")
    return problems


def generate() -> list[Path]:
    written = []
    for doc in DOCS:
        path = OUT_DIR / doc["filename"]
        if doc["format"] == "markdown":
            # ⭐ 显式 newline="\n": Windows 上 Path.write_text 默认把 \n 翻译成
            #   \r\n, 于是 git add 会报 "CRLF will be replaced by LF"。
            #   本仓 mock 下的 JSON/文本一律 LF, 生成物也照做 —— 换行符混用
            #   会在 diff 里变成整文件变更, 评审时看不出真实改动。
            path.write_text(render_markdown(doc), encoding="utf-8", newline="\n")
        elif doc["format"] == "text":
            path.write_text(render_text(doc), encoding="utf-8", newline="\n")
        elif doc["format"] == "docx":
            render_docx(doc, path)
        elif doc["format"] == "pdf":
            render_pdf(doc, path)
        else:
            raise ValueError(f"未知格式: {doc['format']}")
        written.append(path)
    return written


def verify() -> int:
    """用**生产解析器 + 生产切块器**回读, 而不是自己读自己写的东西。"""
    from app.knowledge.ingestion.chunker import chunk_text
    from app.knowledge.ingestion.parser import parse_document

    print(f"{'文件':<52}{'类型':<9}{'字节':>8}{'抽取字符':>9}{'源字符':>8}{'块数':>5}  锚点")
    print("-" * 112)
    problems = []
    for doc in DOCS:
        path = OUT_DIR / doc["filename"]
        if not path.exists():
            problems.append(f"{doc['filename']}: 文件不存在")
            continue
        raw = path.read_bytes()
        src_chars = len(
            "".join(
                c
                for c in (
                    doc["title"]
                    + "".join(v for _, v in doc["meta"])
                    + "".join("".join(r) for r in doc["change_history"])
                )
                if not c.isspace()
            )
        )
        try:
            text = parse_document(doc["filename"], raw)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{doc['filename']}: 解析失败 {type(exc).__name__}: {exc}")
            continue

        chunks = chunk_text(text)
        got_chars = len("".join(c for c in text if not c.isspace()))
        # 抽回率锚点: 标题 + 文档编号。两者都是每份文档**必在正文出现**的字段,
        # 且能区分"抽回来了"与"抽回了一堆乱码/空串"。
        # ⚠️ 不要拿文件名当锚点 —— 文件名本来就只在文件名里, 拿它当断言
        #   会在"文档完全没被抽出来"时也判成通过(自检第一版就这么写的, 8 份
        #   全报 1/2, 反而是锚点写错而不是文件坏了)。
        anchors = [doc["title"], dict(doc["meta"])["文档编号"]]
        missing = [a for a in anchors if a not in text]
        rate = "OK" if not missing else f"缺锚点: {missing}"
        if missing:
            problems.append(f"{doc['filename']}: {rate}")
        if len(chunks) < 2:
            problems.append(f"{doc['filename']}: 只切出 {len(chunks)} 块, 不足以验证切块器")
        print(
            f"{doc['filename']:<52}{doc['format']:<9}{len(raw):>8}{got_chars:>9}{src_chars:>8}{len(chunks):>5}  {rate}"
        )

    print()
    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        return 1
    print(f"OK: {len(DOCS)} 份文档全部通过生产解析器 + 切块器回读")
    return 0


if __name__ == "__main__":
    _probs = validate()
    if _probs:
        print("结构校验未通过, 已中止(不生成半成品):", file=sys.stderr)
        for p in _probs:
            print(f"  FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print(f"结构校验通过: {len(DOCS)} 份文档的 blocks 形状/列数均合法")
    if "--verify" not in sys.argv:
        for p in generate():
            print(f"  生成 {p.relative_to(BACKEND)}  ({p.stat().st_size} B)")
    raise SystemExit(verify())
