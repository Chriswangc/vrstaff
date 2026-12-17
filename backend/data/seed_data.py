"""
================================================================
模块名: seed_data.py
作用: 一键导入 Neo4j 知识图谱 + 向量库(PostgreSQL/pgvector, 本地 bge-m3 嵌入) + BM25 索引
级别: L0 工业基线 + L4 学习场景演示工具
对应 SPEC: 知识库初始化 / L4 Multi-Agent 工具集 / L3/L4 演示场景
对比课程: L1.06 自定义 Document Loader / L4.03 Multi-Agent Supervisor

调用: python -m data.seed_data
入口: cmd_seed() (被 start.sh 调用)

数据来源(优先级 JSON > 内置 fallback):
  - mock/systems.json / faqs.json / error_codes.json / policies.json
  - mock/tools.json (L4 Multi-Agent 演示用)
  - mock/scenarios.json (L3/L4 演示场景)
  - 内置示例（VR 公司常见系统）作为回退

数据流:
  1. seed_neo4j() — 建 schema + 清空旧数据 + 导入 products/features/faqs/error_codes/policies + 建关系
  2. seed_retrieval() — 把 FAQ 文本写入向量库(pgvector, 本地 bge-m3 嵌入) + BM25 内存索引
  3. import_tools() — 写入 Neo4j (:Tool {name, description, args_schema, permission})
  4. import_scenarios() — 写入 SQLite scenarios 表(供前端下拉选择)
================================================================
"""

import json
import os
import sys
from pathlib import Path

# 让 `python -m data.seed_data` 能 import 到 backend.app.*
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.knowledge.kg.builder import get_kg_builder

# ============================================================
# Mock 数据加载(优先 JSON,否则用内置 fallback)
# ============================================================

MOCK_DIR = Path(__file__).parent / "mock"


def _load_json(filename: str, fallback_key: str | None = None) -> list[dict]:
    """
    从 mock/<filename> 加载数据,失败时回退到内置 fallback

    优先使用 JSON 文件,确保数据可被独立维护(学习者可直接编辑 JSON)
    """
    path = MOCK_DIR / filename
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[seed][WARN] {filename} 加载失败,使用 fallback: {e}")
    # Fallback 到内置数据(仅当 JSON 缺失)
    return _FALLBACK_DATA.get(fallback_key or filename.replace(".json", ""), [])


# 内置 fallback(仅在 mock/*.json 缺失时使用;保留向后兼容)
_FALLBACK_DATA = {
    "products": [
        {"name": "VR 支付网关", "category": "支付", "status": "active",
         "description": "公司核心支付通道,对接微信/支付宝/银联"},
        {"name": "VR 订单中心", "category": "订单", "status": "active",
         "description": "统一订单管理服务,支持多渠道聚合"},
        {"name": "VR 用户中心", "category": "账户", "status": "active",
         "description": "统一用户身份与权限管理"},
    ],
    "features": [
        {"name": "支付回调", "module": "支付网关", "description": "异步通知商户支付结果", "tier": "core"},
        {"name": "退款接口", "module": "支付网关", "description": "原路退回,1-3 工作日到账", "tier": "core"},
        {"name": "订单查询", "module": "订单中心", "description": "按订单号/商户号/时间范围查询", "tier": "core"},
        {"name": "用户登录", "module": "用户中心", "description": "手机号+验证码登录,支持 OAuth", "tier": "core"},
    ],
    "faqs": [
        {"question": "支付回调延迟怎么办?",
         "answer": "先检查商户后台回调 URL 配置是否正确,然后用支付订单号调用查询接口确认状态;如确认已扣款但未回调,可手动触发补单接口。",
         "category": "支付", "tags": ["支付回调", "故障"], "priority": 1},
        {"question": "退款多久到账?",
         "answer": "微信/支付宝 1-3 个工作日,银联 3-7 个工作日,节假日顺延。",
         "category": "支付", "tags": ["退款"], "priority": 1},
    ],
    "error_codes": [
        {"code": "PAY_TIMEOUT", "category": "PAY", "severity": "warning",
         "cause": "网络或银行通道响应慢", "solution": "重试或调用查询接口确认最终状态"},
        {"code": "ORDER_NOT_FOUND", "category": "BIZ", "severity": "warning",
         "cause": "订单号错误或超过查询时间范围", "solution": "核对订单号或扩大时间范围"},
    ],
    "policies": [
        {"name": "生产发布窗口", "category": "变更管理", "scope": "全公司",
         "description": "工作日 9:00-11:30、14:00-17:00;每周三/五全量发布"},
    ],
    "departments": [
        {"name": "支付平台组", "responsibility": "维护支付网关、对接第三方通道", "contact": "pay@vr.example"},
        {"name": "订单平台组", "responsibility": "维护订单中心与履约链路", "contact": "order@vr.example"},
        {"name": "用户平台组", "responsibility": "维护用户中心、登录鉴权", "contact": "user@vr.example"},
    ],
    "restrictions": [
        {"name": "支付单笔上限", "value": 50000, "unit": "元",
         "description": "单笔支付金额不超过 5 万元(默认等级)"},
        {"name": "订单查询时间窗", "value": 90, "unit": "天",
         "description": "订单查询接口最多回溯 90 天"},
    ],
    "price_plans": [
        {"name": "标准版", "price": 0, "currency": "CNY", "billing_cycle": "月", "user_range": "0-100"},
        {"name": "企业版", "price": 9800, "currency": "CNY", "billing_cycle": "月", "user_range": "100-1000"},
    ],
}


# 默认关系(基于现有 mock 数据,确保 seed 跑通;faqs 关系用 name 精确匹配)
_FALLBACK_RELATIONS = [
    {"from": ("Product", "VR 支付网关"), "to": ("Feature", "支付回调"), "type": "HAS_FEATURE"},
    {"from": ("Product", "VR 支付网关"), "to": ("Feature", "退款接口"), "type": "HAS_FEATURE"},
    {"from": ("Product", "VR 订单中心"), "to": ("Feature", "订单查询"), "type": "HAS_FEATURE"},
    {"from": ("Product", "VR 用户中心"), "to": ("Feature", "用户登录"), "type": "HAS_FEATURE"},
    {"from": ("Feature", "支付回调"), "to": ("ErrorCode", "PAY_TIMEOUT"), "type": "CAUSES_ERROR"},
    {"from": ("Feature", "订单查询"), "to": ("ErrorCode", "ORDER_NOT_FOUND"), "type": "CAUSES_ERROR"},
]


def _build_relations_from_data(faqs: list[dict], error_codes: list[dict], departments: list[dict]) -> list[dict]:
    """
    根据导入的数据自动构建部分关系

    启发式规则:
      - ErrorCode → FAQ (RESOLVES): 通过 tags 关键词匹配
      - Department → FAQ (HANDLES): 通过 category 匹配部门职责
    """
    relations = []
    # ErrorCode → FAQ (按 tags 关键词匹配)
    for ec in error_codes:
        ec_code = ec.get("code", "")
        ec_name = ec.get("name", "")  # 中文描述
        for faq in faqs:
            # (faq_tags 曾在此赋值但从未使用 —— 8-AH 清理; tags 匹配若日后
            #  需要启用, 从 faq.get("tags", []) 重新取)
            faq_text = faq.get("question", "") + faq.get("answer", "")
            # 错误码出现在 FAQ 文本中 → RESOLVES 关系
            if ec_code and ec_code in faq_text:
                relations.append({
                    "from": ("ErrorCode", ec_code),
                    "to": ("FAQ", faq["question"]),
                    "type": "RESOLVES",
                })
            # 错误码中文名出现在 FAQ 中 → RESOLVES 关系
            elif ec_name and ec_name in faq_text:
                relations.append({
                    "from": ("ErrorCode", ec_code),
                    "to": ("FAQ", faq["question"]),
                    "type": "RESOLVES",
                })
    # Department → FAQ (按 category 匹配)
    for dept in departments:
        dept_name = dept.get("name", "")
        dept_resp = dept.get("responsibility", "")
        for faq in faqs:
            faq_category = faq.get("category", "")
            # 部门职责中包含 FAQ 类别关键词 → HANDLES 关系
            if faq_category and (
                faq_category in dept_name
                or faq_category in dept_resp
                or any(kw in dept_resp for kw in [faq_category])
            ):
                relations.append({
                    "from": ("Department", dept_name),
                    "to": ("FAQ", faq["question"]),
                    "type": "HANDLES",
                })
    # FAQ → Policy (按 tags 包含 "SOP"/"制度"/"规范")
    return relations


# ============================================================
# 1. Neo4j 图谱导入
# ============================================================

def seed_neo4j() -> bool:
    """建 schema + 清空旧数据 + 导入全部 mock 数据 + 建关系。返回是否成功。"""
    try:
        # 从 JSON 加载(优先)或 fallback
        products = _load_json("systems.json", "products")
        features = _FALLBACK_DATA["features"]  # features 暂未单独建 JSON
        faqs = _load_json("faqs.json", "faqs")
        error_codes = _load_json("error_codes.json", "error_codes")
        policies = _load_json("policies.json", "policies")
        departments = _FALLBACK_DATA["departments"]

        # 自动构建关系(faq 数量从 4 → 100+,手工维护不现实)
        auto_relations = _build_relations_from_data(faqs, error_codes, departments)

        builder = get_kg_builder()
        try:
            builder.create_schema()
            builder.clear_all()
            builder.import_products(products)
            builder.import_features(features)
            builder.import_faqs(faqs)
            builder.import_error_codes(error_codes)
            builder.import_departments(departments)
            builder.import_restrictions(_FALLBACK_DATA["restrictions"])
            builder.import_price_plans(_FALLBACK_DATA["price_plans"])
            # 关系: fallback 基础关系 + 自动构建的关系
            all_relations = _FALLBACK_RELATIONS + auto_relations
            builder.create_relations(all_relations)
            print("[seed] Neo4j 图谱导入完成:")
            print(f"  - products: {len(products)}")
            print(f"  - features: {len(features)}")
            print(f"  - faqs: {len(faqs)}")
            print(f"  - error_codes: {len(error_codes)}")
            print(f"  - policies: {len(policies)}")
            print(f"  - relations: {len(all_relations)}")
            return True
        finally:
            builder.close()
    except Exception as e:
        print(f"[seed][ERROR] Neo4j 导入失败: {e}", file=sys.stderr)
        return False


# ============================================================
# 2. 向量库(pgvector) + BM25 索引
# ============================================================

def seed_retrieval() -> bool:
    """把 FAQ 文本写入向量库(pgvector, 本地 bge-m3 嵌入) + BM25 内存索引。失败不致命。"""
    try:
        from app.config import settings
        from app.knowledge.retrieval.bm25 import BM25Index

        # ⚠️ derive_source_name **必须在使用它之前**导入(它在下面的 FAQ 循环里
        #   就要用)。导入语句若留在循环之后, Python 会把整个函数作用域的同名
        #   名字判成**局部变量** -> 循环里第一次调用就抛
        #   UnboundLocalError("cannot access local variable 'derive_source_name'
        #   where it is not associated with a value")。
        #   后果不是"少一个名字": 异常发生在写向量库 **和** 建 BM25 之前,
        #   两路检索一起废掉, 而外层只打印一句 "retrieval 导入失败"。
        from app.knowledge.retrieval.source_names import derive_source_name

        # 集合常量（取代 Milvus 的集合名拼接）：faqs = seed 写入的问答对。
        from app.storage.ports import COLLECTION_FAQS
    except Exception as e:
        print(f"[seed][WARN] retrieval 依赖未就绪,跳过 ({e})")
        return False

    try:
        faqs = _load_json("faqs.json", "faqs")
        docs = []
        metadatas = []
        ids = []
        entries = []
        for i, faq in enumerate(faqs):
            text = f"问题: {faq['question']}\n答案: {faq['answer']}"
            docs.append(text)
            metadatas.append({
                "question": faq["question"],
                "category": faq.get("category", ""),
                "tags": ",".join(faq.get("tags", [])),
                "priority": faq.get("priority", 3),
                # ⭐ 显式声明"公开" (P2)。此前这条元数据里**没有任何权限字段**,
                # 而检索侧只在 source_tag == "doc" 时过滤, 于是 faqs 在
                # permitted_doc_ids=[] 下照常返回 —— 行为是公开, 声明却是空白。
                # AGENTS.md §8.1 那句 "[] = 过滤掉全部" 因此长期是假的。
                # 现在生效与声明一致: 豁免是**有意的**。
                # ⚠️ 若将来 faqs 要承载团队专属内容, 必须给每条 FAQ 真正的 doc_id +
                # 权限字段, 并去掉检索侧的 faqs 豁免 —— 那时它是"私有"而非"公开"。
                "is_public": True,
                "security_level": "public",
            })
            ids.append(f"faq-{i}")
            # ⭐ 引用展示名与向量路**必须同名**: 两路都从同一份
            # metadatas[i] 调 derive_source_name, 而不是各自写一份规则。
            #   FAQ 的 metadata 没有 doc_name, 派生会落到 question ——
            #   也就是"用问题本身当标题", 这正是 FAQ 唯一的可读标题。
            #   漏了它, FAQ 依据在来源面板会显示成 "bm25"/"vector" 技术标签
            #   (见 source_names.py docstring 的事故说明)。
            entries.append({
                "id": f"faq-{i}",
                "text": text,
                "name": derive_source_name(metadatas[i]),
            })

        # ⚠️ 必须写 faqs 集合: 检索路的向量分支读的是 faqs/documents,
        # 写进别的集合等于数据落在没人查的地方 —— seed 报成功, 检索恒空。
        # (collection 常量来自 app.storage.ports, 与检索侧同源)
        #
        # ⭐ 向量路**单独 try**: BM25 自己就标着"纯内存, 无需任何外部服务",
        #   却被向量库的成败绑架 —— 容器一停, 关键词路跟着一起不建,
        #   检索从"降级"直接掉成"全灭", 而外层只打印一句
        #   "retrieval 导入失败", 看不出是哪一路废的(成功日志掩盖失败的老毛病)。
        vector_failed = False
        try:
            # ⚠️⚠️ 向量路要嵌入模型，而**请求路径按设计不加载模型**（批次 7-I，
            #   app/utils/embedding_client.py 的状态机：not_started → pending → ready/failed）。
            #   种子是**启动期脚本**、不是请求路径 ⇒ 这里必须走**唯一合法的加载入口**
            #   warmup_models()（= 后端 lifespan 里那次预加载），而不是打开
            #   MODEL_LOAD_ON_REQUEST（那个开关的**出厂默认必须是关的**，
            #   见 tests/test_model_preload_gate_guard.py::test_shipped_defaults_are_preload_on_request_off）。
            #
            #   实测症状（2026-11-24）：不预加载 ⇒ 报「嵌入模型未预加载(not_started)」
            #   ⇒ 向量路静默只剩 BM25（启动只打一条 WARN 就继续）⇒ **开发实况里向量检索
            #   长期不可用**，而日志看起来"种子完成"——成功日志掩盖失败的老毛病。
            #   （预加载闸门是 2026-10-23 落的，种子脚本此后仍没适配 ⇒ 坏了整整一个月。）
            from app.utils.embedding_client import warmup_models

            _pre = warmup_models()
            if not _pre.get("embed_ok"):
                raise RuntimeError(f"嵌入模型预加载失败: {_pre}")
            print(f"[seed] 嵌入模型已预加载 (embed_ok=True, {_pre.get('embed_ms')}ms)")

            # ⭐ 定位单位是 (pack_id, collection) —— 不再有"集合名拼接"。
            #   pack_id 取**当前激活包** ⇒ 同一份语料在多包之间天然隔离,
            #   迁到单库后不需要再靠集合名前缀防串味。
            #
            #   ⚠️ 向量库的 import 放在**这里**（而不是函数头的 try 块里）:
            #     向量库模块在 import 期就要读配置（PG DSN 等）, 一旦配置缺失
            #     就抛 —— 放在外层会把 BM25 路一起带走, 而 BM25 是"纯内存,
            #     无需任何外部服务"的那一路。它必须能独立活下来。
            from app.packs.runtime import active_pack_id
            from app.knowledge.retrieval.vector_store import get_vector_store

            pack_id = active_pack_id()
            store = get_vector_store()
            # ⚠️⚠️ 必须**先清空再灌**: seed 的语义是"全量重导"。
            #   现在 clear_collection 只清**当前包**的 faqs(不再误伤别的包,
            #   这正是迁到单库后的好处); 但同包的旧 id 仍要清掉,
            #   否则"源数据里删掉的 FAQ"会永远留在库里 —— 重导之后库里
            #   仍是旧的那一份, 而 seed 打印的是"已写入 N 条", 一切看起来正常。
            store.clear_collection(pack_id, COLLECTION_FAQS)
            store.add_documents(
                pack_id,
                COLLECTION_FAQS,
                ids,
                docs,
                metadatas,
            )
            print(f"[seed] 向量库 'faqs' 已写入 {len(docs)} 条 FAQ(本地 bge-m3 嵌入)")
            # ⭐ 写完立刻回读行数校验 (2026-11-06 批次 8-AH, AGENTS §210 留的尾巴):
            #   BM25 路在下方有同款"写完立刻回读校验", 向量路此前没有 ——
            #   嵌入模型未预加载时 add_documents 抛异常被 except 吞成 WARN,
            #   汇总照样打 "向量路:✓" 而 faqs 集合实际为 0 (2026-11-04 实测一晚,
            #   多跳套件 5/6 失败才暴露)。
            #
            #   ⭐ 回读口径是**行式**(切片 5): 新实现返回 list[dict]
            #   ({"id","document","distance","metadata"}), 不再是 Chroma 那种
            #   双层列表 ⇒ 不能再按 `ids[0][0]` 那种形状解析,
            #   只能按"行数 + 每行是不是带 id 的行对象"来数。
            #   ⭐ 为什么还要多看一眼行形状: 端口契约变了(行式),
            #   若调用方还按旧形状解析, 拿到的条数会是 0 或 1 ——
            #   "条数对得上但内容全是空的"那种静默失效最难看。
            rows = store.get_all(pack_id, COLLECTION_FAQS)
            read_count = len(rows)
            malformed = sum(
                1 for r in rows if not isinstance(r, dict) or not r.get("id")
            )
            if read_count != len(docs) or malformed:
                print(f"[seed][ERROR] faqs 回读 {read_count} 条 != 写入 {len(docs)} 条 "
                      f"(其中 {malformed} 行形状异常) "
                      "—— 向量路不完整, 向量检索将降级/失效 (原因见上方 WARN/日志)",
                      file=sys.stderr)
                vector_failed = True
        except Exception as e:
            print(f"[seed][WARN] 向量路失败, BM25 关键词路继续构建: {e}")
            vector_failed = True

        # BM25(纯内存,无需任何外部服务)
        #
        # ⚠️ 路径必须取 settings.BM25_INDEX_PATH, 不能自己拼:
        #   曾经硬编码写到 backend/data/bm25_index.pkl, 而运行时读的是
        #   settings.BM25_INDEX_PATH (D:/vrstaff-data/sqlite/) —— 写 A 读 B,
        #   读到的永远是一个旧的空文件。seed 打印"已保存"但检索恒为 0 条,
        #   是典型的**成功日志掩盖失败**。
        bm25 = BM25Index()
        bm25.build(entries)
        bm25_path = settings.BM25_INDEX_PATH
        os.makedirs(os.path.dirname(bm25_path) or ".", exist_ok=True)
        bm25.save(bm25_path)

        # 写完立刻回读校验 —— 索引"保存成功"不等于"内容非空"。
        # entries 为空时 rank_bm25 建不出索引, 文件能写出来但是空的,
        # 运行时表现同样是"BM25 无命中", 极易误判成检索问题。
        if len(entries) == 0:
            print("[seed][ERROR] FAQ 源数据为空, BM25 索引已写入但无内容 "
                  "(关键词路会完全失效)", file=sys.stderr)
            return False
        reloaded = BM25Index.load(bm25_path)
        if not getattr(reloaded, "ids", None):
            print(f"[seed][ERROR] BM25 索引回读为空: {bm25_path}", file=sys.stderr)
            return False
        print(f"[seed] BM25 索引已保存并回读校验通过: {bm25_path} ({len(reloaded.ids)} 条)")
        # ⭐ 向量路的结果参与返回值 (8-AH): 之前向量路失败只 WARN 然后 return True,
        #   汇总打 "向量库:✓" 而 faqs 集合为 0 —— 成功日志掩盖失败的同族事故。
        #   返回 False ⇒ main 汇总打向量库:✗ 且退出码 1 ⇒ start.sh 显式 warn
        #   (运行时的 BM25 降级哲学不变 —— 那是"运行", 这里管的是"导入如实汇报")。
        return not vector_failed
    except Exception as e:
        print(f"[seed][WARN] retrieval 导入失败(不影响主链路): {e}")
        return False


# ============================================================
# 3. Tools 导入(L4 Multi-Agent 演示用)
# ============================================================

def import_tools() -> bool:
    """把 tools.json 写入 Neo4j (:Tool {name, description, args_schema, permission})

    用途: L4 Multi-Agent Supervisor 演示时查询可用工具集
    """
    tools = _load_json("tools.json")
    if not tools:
        print("[seed][WARN] tools.json 为空或缺失,跳过工具导入")
        return False
    try:
        from app.knowledge.kg.queries import get_neo4j_driver

        driver = get_neo4j_driver()
        with driver.session() as session:
            # 清空旧 Tools
            session.run("MATCH (n:Tool) DETACH DELETE n")
            # 导入 Tools
            for tool in tools:
                session.run(
                    """
                    CREATE (t:Tool {
                        name: $name,
                        description: $description,
                        args_schema: $args_schema,
                        permission: $permission,
                        category: $category
                    })
                    """,
                    name=tool["name"],
                    description=tool["description"],
                    args_schema=json.dumps(tool.get("args_schema", {}), ensure_ascii=False),
                    permission=tool.get("permission", "user"),
                    category=tool.get("category", ""),
                )
        print(f"[seed] Tools 已写入 Neo4j: {len(tools)} 个")
        return True
    except Exception as e:
        print(f"[seed][WARN] Tools 导入失败(不影响主链路): {e}")
        return False


# ============================================================
# 4. Scenarios 导入(L3/L4 演示场景,写入 SQLite)
# ============================================================

def import_scenarios() -> bool:
    """把 scenarios.json 写入 **PostgreSQL** 的 scenarios 表

    ⭐ 切片 5.3 起不再写 SQLite: 原实现写的是**硬编码相对路径**
    （`backend/data/conversations.db`）—— 那个文件早就不是真正的业务库
    （真库在数据根下），所以这张表在 SQLite 时代其实**没有读者**。
    现在它落在 PG（表由 Alembic revision 0002_scenarios 建），
    与其它业务表同库 ⇒ 至少"写在真库里"这件事变成了真的。
    """
    scenarios = _load_json("scenarios.json")
    if not scenarios:
        print("[seed][WARN] scenarios.json 为空或缺失,跳过场景导入")
        return False
    try:
        from app.storage import dbx

        conn = dbx.connect()
        # 清空旧数据(幂等)
        conn.execute("DELETE FROM scenarios")
        for s in scenarios:
            conn.execute(
                """
                INSERT INTO scenarios (id, level, paradigm, title, input, description, expected_tools, expected_steps)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    s["id"],
                    s["level"],
                    s["paradigm"],
                    s["title"],
                    s["input"],
                    s.get("description", ""),
                    json.dumps(s.get("expected_tools", []), ensure_ascii=False),
                    s.get("expected_steps", 0),
                ),
            )
        conn.commit()
        conn.close()
        print(f"[seed] Scenarios 已写入 PostgreSQL: {len(scenarios)} 个")
        return True
    except Exception as e:
        print(f"[seed][WARN] Scenarios 导入失败(不影响主链路): {e}")
        return False


# ============================================================
# 主入口
# ============================================================

def main() -> int:
    # Windows 控制台默认 GBK 编码,编不了 ✓/✗ 这类符号。踩过的坑(2026-09-30):
    # 种子导入其实全部成功(Neo4j/向量库/BM25/Tools/Scenarios 都写完了),
    # 却在最后一行汇总 print 处抛 UnicodeEncodeError —— 于是
    #   * 进程以非 0 退出,start.sh 把一次成功的 seed 判成失败;
    #   * "成功"这个信息永远打不出来,日志停在 Loading weights 那一行,
    #     看起来像卡死,实际早就跑完了。
    # 失败发生在"报告成功"的路上,比导入本身失败更难排查,统一在入口修掉:
    # 按 UTF-8 输出,并对仍无法编码的字符降级替换,保证成功就是成功。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # 非 TextIO(如被替换成测试替身)时跳过
            pass

    print("=" * 60)
    print("  VRstaff — 数据种子导入 (Neo4j + 向量库 + BM25 + Tools + Scenarios)")
    print("=" * 60)
    ok_kg = seed_neo4j()
    ok_rv = seed_retrieval()
    ok_tools = import_tools()
    ok_scenarios = import_scenarios()
    if ok_kg:
        print(f"\n[seed] 完成（Neo4j ✓ 向量库:{'✓' if ok_rv else '✗'} Tools:{'✓' if ok_tools else '✗'} Scenarios:{'✓' if ok_scenarios else '✗'}）")
        if not ok_rv:
            # ⭐ 8-AH: 向量路未建成 ⇒ 退出码 1 (start.sh 会显式 warn 但继续启动)
            #   此前这里返回 0, "向量库:✗" 只活在 stdout 里 —— 与
            #   "失败发生在报告成功的路上"同族 (main docstring 的 GBK 事故)。
            print("[seed][ERROR] 向量路未建成 (faqs 集合不完整) —— 向量检索不可用;"
                  " 排查后强制重导: MODEL_LOAD_ON_REQUEST=true ./start.sh seed",
                  file=sys.stderr)
            return 1
        return 0
    print("\n[seed] 失败：Neo4j 导入未成功,请检查 Neo4j 连接", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
