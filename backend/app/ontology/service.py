"""
================================================================
模块名: app/ontology/service.py
作用: 本体业务层 —— 状态聚合 / 生成单飞 / 重建闸门 / 快照兜底
级别: 知识库 · 本体
================================================================

设计思路:
  1. ⭐ **业务层只管「有副作用的那几件事」**。纯读接口（术语 / 属性 /
     图 / rules / tags …）在 `app/api/ontology.py` 里直接转发给
     `AoClient` —— 给它们各包一层 service 只会多出「两处都能改」的面。
  2. ⭐ **生成前必先快照**（Q10）: 「重新编译是否覆盖人工编辑」至今
     **未核实**（AO 的 `docs/architecture.md` 抓取超时）⇒ 在核实之前,
     触发生成是一个**可能毁掉人工编辑且没有任何报错**的动作 ⇒
     没有快照就不许生成。
  3. ⭐ **全量重建要二次确认 + 强制先导出**: 增量生成是日常操作,
     重建是"把语义层整个删掉重来" ⇒ 两者的闸门不该一样。
  4. ⭐ **单飞**: 同一进程里两次触发生成会把 AO 的后台任务叠起来,
     而 AO 的 reset 只有一个 `_reset_lock`、ingest 却是裸线程 ⇒
     叠加的结果是"删到一半又开始写"。这里用进程内锁 + AO 的
     `running` 双重判据。

⚠️⚠️ 已知的上游限制（**不要在代码里假装解决**）
----------------------------------------------
  AO 的 `POST /ingest` / `/ingest/delete` / `/semantic/reset` 全部是
  **非阻塞**的（各自起后台线程 / task）。VRstaff 只能保证**按顺序发出**,
  **不能保证 AO 侧按顺序执行**。其中 `/semantic/reset` 自己做了
  「停 → 等停 → 删 → 重建」的严格排序（AO 的 `_reset_lock`），
  而 `ingest` 与 `reset` 之间**没有**互斥。
  ⇒ 重建的语义层是否被并发 ingest 污染, **必须在首次人工验收时专门验**
  （见实施计划的待核实项）。本模块不掩盖这一点。

抽象映射:
  `OntologyService` ──▶ `AoClient`（传输）+ `SnapshotStore`（文件）
  `get_service()` / `set_service()` —— 进程级装配点（测试注入桩）

运行方式: 无独立入口。
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from app.ontology.client import AoClient, AoNotConfigured, AoResponse, AoUpstreamError
from app.ontology.snapshots import FORMATS, Snapshot, SnapshotStore

logger = logging.getLogger(__name__)


class GenerationBusy(RuntimeError):
    """已经有一次生成在跑（VRstaff 侧锁 / AO 侧 `running`）。"""


class GenerationFailed(RuntimeError):
    """触发生成失败 —— **快照没落盘就不许生成**，所以这类失败必须阻断。"""


class RebuildRejected(RuntimeError):
    """全量重建被闸门拦下。

    `code` 是给前端用的机器可读原因:
      · `rebuild_requires_confirm`  —— 没做二次确认
      · `rebuild_requires_snapshot` —— 没给快照 id / 快照不存在
      · `rebuild_snapshot_expired`  —— 快照超出新鲜度窗口
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class OntologyService:
    """本体业务层。

    :param client: AO 传输层
    :param store: 快照文件层
    :param rebuild_snapshot_ttl_s: 重建要求的快照新鲜度窗口
    :param snapshot_keep: 快照保留份数
    """

    def __init__(
        self,
        *,
        client: AoClient,
        store: SnapshotStore,
        rebuild_snapshot_ttl_s: float = 3600.0,
        snapshot_keep: int = 20,
    ) -> None:
        self._client = client
        self._store = store
        self._rebuild_ttl = float(rebuild_snapshot_ttl_s)
        self._snapshot_keep = int(snapshot_keep)
        self._generate_lock = threading.Lock()

    # ------------------------------------------------------------------
    # 只读属性
    # ------------------------------------------------------------------

    @property
    def client(self) -> AoClient:
        return self._client

    @property
    def store(self) -> SnapshotStore:
        return self._store

    # ------------------------------------------------------------------
    # 状态
    # ------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """`GET /api/ontology/status` 的负载。

        ⭐ **永远 200**（除非鉴权失败）: 「没配」「不可达」都是**状态**,
          不是错误 —— 让前端能如实画出来, 而不是靠 503 的形状猜。
        """
        pack = _active_pack()
        spec = pack.ontology
        configured = self._client.configured
        reachable = False
        reason = ""

        if not spec.enabled:
            reason = "当前领域包没有声明本体（pack.ontology.enabled = false）"
        elif not configured:
            reason = "AO 未配置（AO_BASE_URL / AO_API_TOKEN 至少缺一个）"
        else:
            try:
                resp = self._client.get("/api/semantic-compilation/status", timeout=5.0)
                reachable = resp.ok
                if not resp.ok:
                    reason = f"AO 返回 {resp.status}"
            except AoUpstreamError as exc:
                reason = f"AO 不可达: {exc}"
            except AoNotConfigured as exc:  # pragma: no cover - configured 已判过
                reason = str(exc)

        return {
            "enabled": bool(spec.enabled),
            "configured": bool(configured),
            "reachable": bool(reachable),
            "base_url": self._client.base_url,
            "default_connection": spec.connection,
            "pack_id": pack.id,
            "reason": reason,
        }

    def generation_status(self) -> dict[str, Any]:
        """AO 的语义编译状态（`running` / `last_success_at` / `last_failure_at`）。

        ⚠️ 读的是 **ingestion** 服务的 `/semantic/status` —— AO 的 API 服务
          会转发它, 但直接问 owner 更少一跳。
        """
        resp = self._client.get("/semantic/status", base="ingestion")
        if not resp.ok:
            raise AoUpstreamError(f"AO 生成状态返回 {resp.status}", status=resp.status)
        body = resp.json()
        return {
            "running": bool(body.get("running")),
            "last_success_at": body.get("last_success_at"),
            "last_failure_at": body.get("last_failure_at"),
            "source": "ao",
        }

    # ------------------------------------------------------------------
    # 快照
    # ------------------------------------------------------------------

    def list_snapshots(self) -> dict[str, Any]:
        snapshots = self._store.list()
        return {
            "snapshots": [s.to_dict() for s in snapshots],
            "count": len(snapshots),
        }

    def export_model(
        self,
        *,
        databases: list[str],
        fmt: str = "auto_ontology",
        include_ontology: bool = True,
        snapshot: bool = False,
    ) -> tuple[AoResponse, Snapshot | None]:
        """导出模型；`snapshot=True` 时**顺手落一份快照**。

        :raises ValueError: `fmt` 不是已知格式（快照落不下去 ⇒ 拒绝,
            否则会出现"界面说存了、盘上没有"的静默不一致）。
        """
        if fmt not in FORMATS:
            raise ValueError(f"未知的导出格式 {fmt!r}（已知: {list(FORMATS)}）")
        resp = self._client.post(
            "/api/model/export",
            json_body={
                "databases": list(databases or []),
                "format": fmt,
                "include_ontology": bool(include_ontology),
            },
        )
        if not resp.ok or not snapshot:
            return resp, None
        saved = self._store.write(
            resp.content,
            kind="export",
            database_name=",".join(databases or []) or "<all>",
            fmt=fmt,
        )
        self._store.prune(self._snapshot_keep)
        return resp, saved

    # ------------------------------------------------------------------
    # 生成
    # ------------------------------------------------------------------

    def _guard_can_generate(self) -> None:
        """生成前的两道闸: 进程内单飞 + AO 侧 `running`。"""
        if not self._generate_lock.acquire(blocking=False):
            raise GenerationBusy("本进程已经发起过一次生成")
        try:
            state = self.generation_status()
        except Exception:
            self._generate_lock.release()
            raise
        if state["running"]:
            self._generate_lock.release()
            raise GenerationBusy("AO 正在编译语义层")

    def start_generation(self, database_name: str) -> dict[str, Any]:
        """增量生成: **先快照** → ingest → 编译。

        :raises GenerationBusy: 已有一趟在跑
        :raises GenerationFailed: 快照没落盘（**不许**继续生成）
        """
        self._guard_can_generate()
        try:
            snapshot = self._snapshot_before_generate(database_name, kind="pre-generate")
            self._trigger_ingest(database_name)
            self._trigger_compile()
            return {
                "accepted": True,
                "database_name": database_name,
                "snapshot": snapshot.to_dict(),
            }
        finally:
            self._generate_lock.release()

    def rebuild(
        self,
        database_name: str,
        *,
        confirm: bool,
        snapshot_id: str,
    ) -> dict[str, Any]:
        """全量重建: **必须有新鲜的人工快照** → 删 catalog → ingest → 重置语义层。

        :raises RebuildRejected: 三种闸门（见 `RebuildRejected.code`）
        :raises GenerationBusy: 已有一趟在跑
        :raises GenerationFailed: 快照没落盘
        """
        if not confirm:
            raise RebuildRejected("rebuild_requires_confirm", "全量重建需要二次确认")
        snapshot = self._store.get(snapshot_id or "")
        if snapshot is None:
            raise RebuildRejected(
                "rebuild_requires_snapshot",
                "全量重建前必须先导出快照（Ossie / Auto Ontology 均可）",
            )
        if snapshot.age_seconds > self._rebuild_ttl:
            raise RebuildRejected(
                "rebuild_snapshot_expired",
                f"快照已超过 {int(self._rebuild_ttl)} 秒, 不足以兜底重建",
            )
        # ⭐ 2026-12-16 评审修复: 快照必须**属于要重建的库** (或 <all> 全库快照) ——
        #   此前只验"存在且新鲜" ⇒ 库 A 的快照能给库 B 的破坏性重建背书 (兜底无效)。
        snap_dbs = {d.strip() for d in (snapshot.database_name or "").split(",") if d.strip()}
        if snapshot.database_name != "<all>" and database_name not in snap_dbs:
            raise RebuildRejected(
                "rebuild_snapshot_database_mismatch",
                f"快照属于库 {snapshot.database_name!r}, 不能为 {database_name!r} 的重建兜底",
            )

        self._guard_can_generate()
        try:
            fresh = self._snapshot_before_generate(database_name, kind="pre-rebuild")
            # ⭐ 2026-12-16 评审修复: 检查 /ingest/delete 的响应 —— 删除失败继续
            #   ingest/reset 会把"没清干净"当成功报 202 (其余触发点都检查了)。
            delete_resp = self._client.post(
                "/ingest/delete",
                params={"database_name": database_name},
                base="ingestion",
            )
            if not delete_resp.ok:
                raise AoUpstreamError(
                    f"删除 catalog 失败（AO 返回 {delete_resp.status}）",
                    status=delete_resp.status,
                )
            self._trigger_ingest(database_name)
            self._trigger_reset(database_name)
            return {
                "accepted": True,
                "database_name": database_name,
                "snapshot": fresh.to_dict(),
                "backing_snapshot": snapshot.to_dict(),
            }
        finally:
            self._generate_lock.release()

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _snapshot_before_generate(self, database_name: str, *, kind: str) -> Snapshot:
        """生成前落一份快照；**失败即阻断**（`GenerationFailed`）。"""
        try:
            resp, saved = self.export_model(
                databases=[database_name],
                fmt="auto_ontology",
                include_ontology=True,
                snapshot=True,
            )
        except (AoNotConfigured, AoUpstreamError) as exc:
            raise GenerationFailed(f"生成前导出快照失败, 已中止生成: {exc}") from exc
        if not resp.ok:
            raise GenerationFailed(
                f"生成前导出快照失败（AO 返回 {resp.status}）, 已中止生成"
            )
        if saved is None:  # pragma: no cover - snapshot=True 时不会为 None
            raise GenerationFailed("生成前快照没有落盘, 已中止生成")
        logger.info("[ontology.service] %s 前已落快照 %s", kind, saved.id)
        return saved

    def _trigger_ingest(self, database_name: str) -> None:
        """触发一次 ingest。

        ⚠️ AO 的 `trigger_ingest` **只用 body 里的 `database` 字段**去已加载的
          connector 里找（凭据不回传）⇒ 这里只发 `{"database": ...}`。
          找不到 connector 时 AO 只会打一条 error 日志并**静默跳过** ——
          那种情况下 `accepted: true` 是**假成功**, 首次人工验收必须确认。
        """
        resp = self._client.post(
            "/ingest",
            json_body={"database": database_name},
            base="ingestion",
        )
        if not resp.ok:
            raise AoUpstreamError(f"触发 ingest 失败（AO 返回 {resp.status}）", status=resp.status)

    def _trigger_compile(self) -> None:
        resp = self._client.post("/semantic/compile", base="ingestion")
        if not resp.ok:
            raise AoUpstreamError(
                f"触发语义编译失败（AO 返回 {resp.status}）", status=resp.status
            )

    def _trigger_reset(self, database_name: str) -> None:
        resp = self._client.post(
            "/semantic/reset",
            params={"database_name": database_name},
            base="ingestion",
        )
        if not resp.ok:
            raise AoUpstreamError(
                f"重置语义层失败（AO 返回 {resp.status}）", status=resp.status
            )


# ============================================================
# 进程级装配点
# ============================================================

_SERVICE: OntologyService | None = None
_SERVICE_LOCK = threading.Lock()


def _active_pack():
    from app.packs.runtime import get_active_pack

    return get_active_pack()


def _build_default_service() -> OntologyService:
    """按 `settings` 装配（**延迟**到第一次用 —— 不在 import 期读配置）。"""
    from app.config import settings

    client = AoClient(
        base_url=settings.AO_BASE_URL,
        ingestion_url=settings.AO_INGESTION_URL,
        api_token=settings.AO_API_TOKEN,
        user_id=settings.AO_USER_ID,
        timeout_s=settings.AO_TIMEOUT_S,
    )
    store = SnapshotStore(_snapshot_root(settings.VRSTAFF_DATA_DIR))
    return OntologyService(
        client=client,
        store=store,
        rebuild_snapshot_ttl_s=settings.AO_REBUILD_SNAPSHOT_TTL_S,
        snapshot_keep=settings.AO_SNAPSHOT_KEEP,
    )


def _snapshot_root(data_root: str) -> str:
    """快照根 = `<数据根>/ontology/snapshots`。

    ⚠️ **不新增派生配置字段**: config 的 `_derive_runtime_paths` 有一条
      「根被显式设置 ⇒ 整棵树按根重算」的规则, 新增派生字段要同时改那棵树
      与它的守卫; 而快照根只有这一个读者 ⇒ 在这里现算更省, 也更好测。
    """
    # ⚠️ 反斜杠不能写在 f-string 表达式里（Python 3.11 语法禁止）⇒ 先算好再拼。
    trimmed = str(data_root).rstrip("/" + chr(92))
    return f"{trimmed}/ontology/snapshots"


def get_service() -> OntologyService:
    """进程级单例（第一次调用时按 settings 装配）。"""
    global _SERVICE
    if _SERVICE is None:
        with _SERVICE_LOCK:
            if _SERVICE is None:
                _SERVICE = _build_default_service()
    return _SERVICE


def set_service(service: OntologyService | None) -> None:
    """注入/清空进程级服务（**测试用**; 传 None 恢复按 settings 装配）。"""
    global _SERVICE
    with _SERVICE_LOCK:
        _SERVICE = service
