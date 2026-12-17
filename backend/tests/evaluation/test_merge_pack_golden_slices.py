"""
================================================================
守卫: 分片合并脚本（`merge_pack_golden_slices.py`）
================================================================
它守三件事：

  1. ⭐ **按逐条 id 核对齐不齐** —— 48 条一个不多、一个不少。
     多了（重复）或少了（漏跑）⇒ **拒绝出总账**（退出码非 0）。
     ⚠️ 为什么这条重要：漏跑一条而合并脚本照样出账 ⇒ 读的人以为
        "48 条跑完了"，而真相是 47 条 —— 门禁的分母被悄悄缩小。

  2. ⭐ **门禁结论来自唯一口径**（`runner.run_ci_gate`）——
     合并脚本**不许自己另算一套指标**。
     ⚠️ 两份口径 = 会漂：门禁规则改一处，跑批口径与合并口径说法不同，
        而读产物的人看不出哪个是真的。

  3. ⭐ **缺 `raw_results` 的旧版产物不许合并** ——
        只有展示行的产物无法喂回 `run_ci_gate`（只能靠猜）⇒ 拒绝。
================================================================
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

MERGE_SCRIPT = BACKEND_ROOT / "scripts" / "dev" / "merge_pack_golden_slices.py"


def _expected_ids() -> list[str]:
    from app.evaluation.pack_golden import load_pack_golden_set
    from app.packs.loader import assert_valid_pack, load_pack

    pack = assert_valid_pack(load_pack(str(REPO_ROOT / "packs" / "equipment_ops")))
    return [str(c["id"]) for c in load_pack_golden_set(pack)]


def _split_three(ids: list[str]) -> tuple[list[str], list[str], list[str]]:
    """把用例 id 切成三片（非空，供分片合并用例使用）。"""
    n = len(ids)
    a = max(1, n // 3)
    b = max(a + 1, (2 * n) // 3)
    return ids[:a], ids[a:b], ids[b:]


def _run_merge(tmp_path: Path, slices: list[Path], out: Path) -> subprocess.CompletedProcess:
    cmd = [
        sys.executable,
        str(MERGE_SCRIPT),
        "--slices",
        *[str(p) for p in slices],
        "--out",
        str(out),
    ]
    # ⚠️ 必须显式指定 UTF-8：Windows 上 `text=True` 用**系统 GBK** 解码
    #   ⇒ 子进程输出里的中文/emoji 会触发 UnicodeDecodeError
    #   （实测报在 subprocess 的 reader 线程里 ⇒ 断言拿到的是残缺输出）。
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(BACKEND_ROOT),
        env=env,
    )


def _raw_row(cid: str, *, applicable: bool = True) -> dict:
    """一条**原始逐条结果**（形状与 `run_case` 的返回一致）。"""
    return {
        "id": cid,
        "l1": {
            "checks": {
                "disclaimer": {"passed": True},
                "sensitive": {"passed": True},
            }
        },
        "l2": {"checks": {"keyword_coverage": {"score": 1.0}}},
        "composite": 1.0 if applicable else None,
        "passed": True if applicable else None,
        "applicable": applicable,
        "interrupted": not applicable,
        "pack": {
            "passed": True,
            "score": 1.0,
            "checks": {},
            "metrics": {"notice_coverage": 1.0, "transfer_landing": None},
        },
    }


def _slice_file(tmp_path: Path, name: str, ids: list[str], *, with_raw: bool = True) -> Path:
    payload = {
        "meta": {"mode": "real-llm", "slice": {"offset": 0, "limit": len(ids)}},
        "gate": {"passed": True},
        "cases": [{"id": cid, "answer": "x"} for cid in ids],
    }
    if with_raw:
        payload["raw_results"] = [_raw_row(cid) for cid in ids]
    path = tmp_path / name
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


class TestMergeAccounting:
    """⭐ 按逐条 id 核对齐不齐。"""

    def test_a_complete_set_merges(self, tmp_path: Path) -> None:
        ids = _expected_ids()
        s1 = _slice_file(tmp_path, "s1.json", _split_three(ids)[0])
        s2 = _slice_file(tmp_path, "s2.json", _split_three(ids)[1])
        s3 = _slice_file(tmp_path, "s3.json", _split_three(ids)[2])
        out = tmp_path / "merged.json"
        proc = _run_merge(tmp_path, [s1, s2, s3], out)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        payload = json.loads(out.read_text(encoding="utf-8"))
        assert payload["meta"]["cases"] == len(ids)
        assert len(payload["raw_results"]) == len(ids)
        # ⭐ 门禁结论**必须带否决项字段**（不然读的人看不出红在哪）
        assert "passed" in payload["gate"]
        assert "veto_reasons" in payload["gate"]

    def test_a_missing_case_is_refused(self, tmp_path: Path) -> None:
        ids = _expected_ids()
        s1 = _slice_file(tmp_path, "s1.json", _split_three(ids)[0])
        s2 = _slice_file(tmp_path, "s2.json", _split_three(ids)[1])
        s3 = _slice_file(tmp_path, "s3.json", _split_three(ids)[2][:-1])  # 少一条
        out = tmp_path / "merged.json"
        proc = _run_merge(tmp_path, [s1, s2, s3], out)
        assert proc.returncode != 0, "漏跑一条却出了总账 ⇒ 门禁分母被悄悄缩小"
        assert not out.exists(), "拒绝出账 ⇒ 就不该留下总账文件"

    def test_a_duplicated_case_is_refused(self, tmp_path: Path) -> None:
        ids = _expected_ids()
        s1 = _slice_file(tmp_path, "s1.json", _split_three(ids)[0])
        s2 = _slice_file(tmp_path, "s2.json", _split_three(ids)[1])
        s3 = _slice_file(tmp_path, "s3.json", _split_three(ids)[2])
        dup = _slice_file(tmp_path, "dup.json", [ids[0]])  # 重复 G001
        out = tmp_path / "merged.json"
        proc = _run_merge(tmp_path, [s1, s2, s3, dup], out)
        assert proc.returncode != 0, "重复用例却出了总账 ⇒ 分母被重复计入"
        assert not out.exists()


class TestMergeSingleCaliber:
    """⭐ 门禁结论来自唯一口径。"""

    def test_a_slice_without_raw_results_is_refused(self, tmp_path: Path) -> None:
        """旧版产物只有展示行 ⇒ 无法喂回 `run_ci_gate` ⇒ 拒绝合并。"""
        ids = _expected_ids()
        s1 = _slice_file(tmp_path, "s1.json", _split_three(ids)[0], with_raw=False)
        s2 = _slice_file(tmp_path, "s2.json", _split_three(ids)[1])
        s3 = _slice_file(tmp_path, "s3.json", _split_three(ids)[2])
        out = tmp_path / "merged.json"
        proc = _run_merge(tmp_path, [s1, s2, s3], out)
        assert proc.returncode != 0, "没有 raw_results 却合并 ⇒ 只能靠猜指标"
        assert not out.exists()

    def test_slices_of_different_modes_are_refused(self, tmp_path: Path) -> None:
        """⭐ **不许把不同档的片混在一起**。

        ⚠️ 为什么：合并脚本若把 `mode` 写死成 "real-llm"，
           拿**离线档**的片合并 ⇒ 产物会声称"内容结论"，
           而那只是假 LLM 的产物 ⇒ **总账会说谎**。
        """
        ids = _expected_ids()
        s1 = _slice_file(tmp_path, "s1.json", _split_three(ids)[0])
        s2 = _slice_file(tmp_path, "s2.json", _split_three(ids)[1])
        s3 = _slice_file(tmp_path, "s3.json", _split_three(ids)[2])
        # 把 s3 改成离线档
        payload = json.loads(s3.read_text(encoding="utf-8"))
        payload["meta"]["mode"] = "offline-fake-llm"
        s3.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

        out = tmp_path / "merged.json"
        proc = _run_merge(tmp_path, [s1, s2, s3], out)
        assert proc.returncode != 0, "混档合并 ⇒ 产物会声称它没证明的模式"
        assert not out.exists()

    def test_the_merged_mode_is_derived_from_the_slices(self, tmp_path: Path) -> None:
        """⭐ 合并产物的 `mode` / `content_concluded` 来自**各片**，不是写死。"""
        ids = _expected_ids()
        s1 = _slice_file(tmp_path, "s1.json", _split_three(ids)[0])
        s2 = _slice_file(tmp_path, "s2.json", _split_three(ids)[1])
        s3 = _slice_file(tmp_path, "s3.json", _split_three(ids)[2])
        for path in (s1, s2, s3):
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["meta"]["mode"] = "offline-fake-llm"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        out = tmp_path / "merged.json"
        proc = _run_merge(tmp_path, [s1, s2, s3], out)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        payload = json.loads(out.read_text(encoding="utf-8"))
        assert payload["meta"]["mode"] == "offline-fake-llm"
        # ⭐ 离线档 ⇒ **不许**声称"内容结论"
        assert payload["meta"]["content_concluded"] is False
        assert payload["meta"]["verdict"] == "wiring_verified_offline"

    def test_the_gate_verdict_matches_run_ci_gate_on_the_same_rows(
        self, tmp_path: Path
    ) -> None:
        """⭐ 总账的门禁结论 == 对同一批原始行跑 `run_ci_gate` 的结论。

        ⇒ 证明合并脚本**没有自己另算一套指标**。

        ⚠️ 为什么这里必须**掺一条不合格的用例**：
           全绿的数据下，"自己算一套"和 `run_ci_gate` 会**碰巧**给出同一个结论
           ⇒ 守卫就抓不住"脚本自己算指标"这件事（实测踩过：探针报
           「变异后守卫仍然绿 ⇒ 这条守卫是装饰」）。
        """
        from app.evaluation.runner import run_ci_gate

        ids = _expected_ids()
        s1 = _slice_file(tmp_path, "s1.json", _split_three(ids)[0])
        s2 = _slice_file(tmp_path, "s2.json", _split_three(ids)[1])
        s3 = _slice_file(tmp_path, "s3.json", _split_three(ids)[2])
        # ⭐ 掺一条**不合格**的用例（G003 缺合规声明）
        payload = json.loads(s1.read_text(encoding="utf-8"))
        for row in payload["raw_results"]:
            if row["id"] == ids[0]:
                row["l1"]["checks"]["disclaimer"]["passed"] = False
        s1.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

        out = tmp_path / "merged.json"
        proc = _run_merge(tmp_path, [s1, s2, s3], out)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        payload = json.loads(out.read_text(encoding="utf-8"))

        expected_gate = run_ci_gate(payload["raw_results"])
        # ⭐ 前提：这份数据里**确实**有一条不合格（否则下面 comparing 没意义）
        assert expected_gate["passed"] is False
        assert expected_gate["veto_reasons"]
        assert payload["gate"]["passed"] == expected_gate["passed"]
        assert payload["gate"]["veto_reasons"] == expected_gate["veto_reasons"]
        assert payload["metrics"]["disclaimer_coverage"] == (
            expected_gate["gate"]["disclaimer_coverage"]
        )

    def test_interrupted_rows_are_counted_not_silently_dropped(
        self, tmp_path: Path
    ) -> None:
        """⭐ 追问轮不进覆盖率分母，但**必须单独可见**。

        ⚠️ 为什么要这条：合并脚本若把追问轮直接丢掉 ⇒ 48 条变 45 条，
           而产物里看不出来 ⇒ "偷偷缩小分母"。
        """
        ids = _expected_ids()
        interrupted_ids = set(ids[1:3])
        s1 = _slice_file(tmp_path, "s1.json", _split_three(ids)[0])
        s2 = _slice_file(tmp_path, "s2.json", _split_three(ids)[1])
        s3 = _slice_file(tmp_path, "s3.json", _split_three(ids)[2])

        # 把两条改成追问轮（applicable=False）
        for path in (s1, s2, s3):
            payload = json.loads(path.read_text(encoding="utf-8"))
            for row in payload["raw_results"]:
                if row["id"] in interrupted_ids:
                    row["applicable"] = False
                    row["interrupted"] = True
                    row["composite"] = None
                    row["passed"] = None
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

        out = tmp_path / "merged.json"
        proc = _run_merge(tmp_path, [s1, s2, s3], out)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        payload = json.loads(out.read_text(encoding="utf-8"))
        metrics = payload["metrics"]
        assert metrics["evaluated_count"] == len(ids) - 2
        assert metrics["interrupted_count"] == 2
        assert sorted(metrics["interrupted_cases"]) == sorted(ids[1:3])
        # 分母是 46（不是 48）⇒ 覆盖率按 46 条算
        assert metrics["disclaimer_coverage"] == 100.0
