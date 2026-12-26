"""
================================================================
模块名: app/ontology/snapshots.py
作用: 本体快照的**文件层**（生成前的兜底, 落数据根, **不落库**）
级别: 知识库 · 本体
================================================================

为什么要有它
------------
  ⭐ 契约修订管线（`ontology/service.py::save_yaml`）在写盘前会先导出**旧版本
  快照**（Q10 决策）。保存失败或版本被并发改掉时, 快照是人工修订的唯一兜底
  —— 覆盖写没有任何报错, 只会表现为"我改的内容不见了"。

  ⇒ 快照存在 `VRSTAFF_DATA_DIR/ontology/snapshots/` 下, 是**文件**不是库表 ——
    契约真相源是包内 `ontology.yaml`（文件）, 不落库, 也就不需要 Alembic 迁移。
    导出格式 `auto_ontology` / `ossie` 沿用 AO 的 `format` 口径（离线初稿导入兼容）。

设计思路:
  1. ⭐ **每个快照 = 一份数据 + 一份 sidecar json**。元数据不塞进文件名
     （文件名里的字段会随需求增加而变得不可解析）。
  2. ⭐ **`SnapshotStore` 显式吃 root**: 不在 import 期读 `settings` ——
     测试注入临时目录即可, 不必动全局配置（避免"测试写的是生产目录"那类事故）。
  3. ⚠️ **保留份数有上限**（`AO_SNAPSHOT_KEEP`）: 快照是导出产物,
     不设上限会把数据盘撑爆, 而撑爆那天正好是需要快照的那天。

抽象映射:
  `SnapshotStore.write()` ──▶ `<root>/<id>.<ext>` + `<root>/<id>.json`
  `SnapshotStore.list()` ──▶ `list[Snapshot]`（按时间倒序）

运行方式: 无独立入口。
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

#: 快照 id 形态（`snap_20261211T101500_ab12cd34`）
_ID_PATTERN = re.compile(r"^snap_[0-9]{8}T[0-9]{6}_[0-9a-f]{8}$")

#: 允许的导出格式（沿用 AO 的 `format` 口径；当前契约快照只用 `auto_ontology`）
FORMATS = ("auto_ontology", "ossie")

#: 格式 → 文件扩展名
_EXTENSIONS = {"auto_ontology": "yaml", "ossie": "zip"}


@dataclass(frozen=True)
class Snapshot:
    """一份快照的元数据（sidecar 的内存形态）。"""

    id: str
    created_at: float
    kind: str
    database_name: str
    fmt: str
    size: int
    filename: str

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "created_at": self.created_at,
            "kind": self.kind,
            "database_name": self.database_name,
            "format": self.fmt,
            "size": self.size,
            "filename": self.filename,
        }

    @property
    def age_seconds(self) -> float:
        return max(0.0, time.time() - self.created_at)


class SnapshotStore:
    """快照的落盘与列举（**纯文件操作**, 不碰 DB、不出网）。"""

    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    @property
    def root(self) -> Path:
        return self._root

    def _ensure_root(self) -> Path:
        self._root.mkdir(parents=True, exist_ok=True)
        return self._root

    # ------------------------------------------------------------------
    # 写
    # ------------------------------------------------------------------

    def write(
        self,
        content: bytes,
        *,
        kind: str,
        database_name: str,
        fmt: str,
    ) -> Snapshot:
        """落一份快照并返回它的元数据。

        :raises ValueError: `fmt` 不是已知格式（**fail-closed**: 未知格式的
            快照将来没法导入回去, 等于没备份）。
        """
        if fmt not in FORMATS:
            raise ValueError(f"未知的导出格式 {fmt!r}（已知: {list(FORMATS)}）")
        root = self._ensure_root()
        stamp = time.strftime("%Y%m%dT%H%M%S", time.localtime())
        snapshot_id = f"snap_{stamp}_{uuid.uuid4().hex[:8]}"
        filename = f"{snapshot_id}.{_EXTENSIONS[fmt]}"
        data_path = root / filename
        data_path.write_bytes(content)

        snapshot = Snapshot(
            id=snapshot_id,
            created_at=time.time(),
            kind=kind,
            database_name=database_name,
            fmt=fmt,
            size=len(content),
            filename=filename,
        )
        (root / f"{snapshot_id}.json").write_text(
            json.dumps(snapshot.to_dict(), ensure_ascii=False),
            encoding="utf-8",
        )
        logger.info(
            "[ontology.snapshots] 已落快照 %s（kind=%s, db=%s, %d 字节）",
            snapshot_id,
            kind,
            database_name,
            len(content),
        )
        return snapshot

    # ------------------------------------------------------------------
    # 读
    # ------------------------------------------------------------------

    def list(self) -> list[Snapshot]:
        """全部快照（**按创建时间倒序** —— 最新的在前）。

        ⚠️ sidecar 读不出来（损坏 / 被手改）⇒ **跳过并记账**, 不让一个坏文件
          让整个列表 500 —— 但要打日志, 因为"跳过"等于那份备份不可见。
        """
        if not self._root.is_dir():
            return []
        out: list[Snapshot] = []
        for meta_path in sorted(self._root.glob("snap_*.json")):
            try:
                raw = json.loads(meta_path.read_text(encoding="utf-8"))
                out.append(
                    Snapshot(
                        id=str(raw["id"]),
                        created_at=float(raw["created_at"]),
                        kind=str(raw.get("kind") or ""),
                        database_name=str(raw.get("database_name") or ""),
                        fmt=str(raw.get("format") or ""),
                        size=int(raw.get("size") or 0),
                        filename=str(raw.get("filename") or ""),
                    )
                )
            except (OSError, ValueError, KeyError, TypeError) as exc:
                logger.warning(
                    "[ontology.snapshots] 快照元数据读不出来, 已跳过: %s (%s)",
                    meta_path.name,
                    type(exc).__name__,
                )
        out.sort(key=lambda s: s.created_at, reverse=True)
        return out

    def get(self, snapshot_id: str) -> Snapshot | None:
        """按 id 取一份快照（不存在 / id 形态不合法 ⇒ None）。"""
        if not _ID_PATTERN.fullmatch(snapshot_id or ""):
            return None
        for snapshot in self.list():
            if snapshot.id == snapshot_id:
                return snapshot
        return None

    def read_bytes(self, snapshot_id: str) -> bytes | None:
        """取快照内容（不存在 ⇒ None）。"""
        snapshot = self.get(snapshot_id)
        if snapshot is None:
            return None
        path = self._root / snapshot.filename
        if not path.is_file():
            logger.warning("[ontology.snapshots] 快照元数据在但数据文件不在: %s", path.name)
            return None
        try:
            return path.read_bytes()
        except OSError as exc:
            logger.warning("[ontology.snapshots] 读快照失败 %s: %s", path.name, type(exc).__name__)
            return None

    # ------------------------------------------------------------------
    # 清理
    # ------------------------------------------------------------------

    def prune(self, keep: int) -> int:
        """只保留最新的 `keep` 份, 返回删掉的份数。

        ⚠️ `keep <= 0` ⇒ **一份都不删**（当成"关掉清理", 而不是"全删"）——
          写反一个符号就把所有兜底删掉, 这种错不该有机会发生。
        """
        if keep <= 0:
            return 0
        snapshots = self.list()
        doomed = snapshots[keep:]
        removed = 0
        for snapshot in doomed:
            for path in (self._root / snapshot.filename, self._root / f"{snapshot.id}.json"):
                try:
                    path.unlink(missing_ok=True)
                    removed += 1
                except OSError as exc:  # pragma: no cover - 权限/占用问题
                    logger.warning(
                        "[ontology.snapshots] 删旧快照失败 %s: %s", path.name, type(exc).__name__
                    )
        return removed
