"""
模块名: app.module_registry
作用: 声明 DocCRM 对齐后的新业务模块路由，main.py 统一挂载。
对应 SPEC: specs/doccrm-alignment-refactor-spec.md · M03
"""

from app.modules.admin.router import router as admin_router
from app.modules.analytics.router import router as analytics_router
from app.modules.approvals.router import router as approvals_router
from app.modules.auth.router import router as auth_router
from app.modules.chat.router import router as chat_router
from app.modules.conversation.router import router as conversation_router
from app.modules.crm.ai_router import router as crm_ai_router
from app.modules.crm.router import router as crm_router
from app.modules.customer_ops.router import router as customer_ops_router
from app.modules.dashboard.router import router as dashboard_router
from app.modules.documents.router import router as documents_router
from app.modules.extensions.router import router as extensions_router
from app.modules.feedback.router import router as feedback_router
from app.modules.finance.router import router as finance_router
from app.modules.graph.legacy_router import router as knowledge_graph_router
from app.modules.graph.router import router as graph_router
from app.modules.logging.router import router as audit_router
from app.modules.notifications.router import router as notifications_router
from app.modules.ontology_contract.router import router as ontology_contract_router
from app.modules.ops.legacy_router import router as operations_router
from app.modules.ops.router import router as ops_router
from app.modules.profile.router import router as profile_router
from app.modules.rbac.router import router as data_scope_router
from app.modules.settings.router import router as settings_router
from app.modules.tasks.router import router as tasks_router
from app.modules.traces.router import router as traces_router
from app.modules.workspace.router import router as workspace_router


def module_routers() -> list:
    """按依赖顺序返回新模块 router。"""
    return [
        workspace_router,
        data_scope_router,
        audit_router,
        crm_router,
        crm_ai_router,
        notifications_router,
        approvals_router,
        finance_router,
        customer_ops_router,
        ops_router,
        operations_router,
        graph_router,
        knowledge_graph_router,
        analytics_router,
        settings_router,
        profile_router,
        feedback_router,
        traces_router,
        auth_router,
        ontology_contract_router,
        extensions_router,
        dashboard_router,
        documents_router,
        tasks_router,
        admin_router,
        conversation_router,
        chat_router,
    ]
