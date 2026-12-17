"""
================================================================
probe_retrieval_latency.py — 量一次真实检索到底要多久
================================================================

为什么要有这个探针:
  浏览器级对话用例卡在「知识检索」这一步超过 150s。这有两种完全不同的解释,
  而**症状看起来一模一样**:

    (A) 环境容量问题: 本机可用内存 ~2GB, 而 bge-m3(嵌入) + bge-reranker-v2-m3(重排)
        是**两个进程内模型**。重排模型加载时开始换页 → 单次请求几分钟起步。
        → 这是环境约束, 该做的是给用例一个诚实的超时/降级, 而不是改产品。
    (B) 产品缺陷: 检索路径上某一步**真的卡死**(例如 Milvus 查询通道停摆、
        或某处没有超时导致永远不返回) → 这是要修的产品问题。

  区分它们只能靠**分别计时**: 加载慢就是 (A), 加载完还慢/不返回就是 (B)。
  读代码推不出来 —— 本项目已经因为"从属性推算约束"栽过一次。

用法:
  cd backend && .venv/Scripts/python.exe scripts/dev/probe_retrieval_latency.py
================================================================
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def rss_mb() -> int:
    """当前进程常驻内存(MB)。Windows 上 psutil 不一定装了, 走 ctypes 兜底。"""
    try:
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        c = PMC()
        c.cb = ctypes.sizeof(PMC)
        ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb
        )
        return int(c.WorkingSetSize / 1024 / 1024)
    except Exception:
        try:
            import resource

            return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
        except Exception:
            return -1


def free_ram_mb() -> int:
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        return int(st.ullAvailPhys / 1024 / 1024)
    except Exception:
        return -1


def step(label: str, fn):
    t0 = time.perf_counter()
    try:
        result = fn()
    except Exception as exc:  # noqa: BLE001 —— 探针要把失败原样报出来
        print(
            f"[{label}] 失败于 {time.perf_counter() - t0:6.2f}s  "
            f"{type(exc).__name__}: {exc}"
        )
        return None
    print(
        f"[{label}] {time.perf_counter() - t0:6.2f}s  "
        f"rss={rss_mb()}MB  free={free_ram_mb()}MB"
    )
    return result


def main() -> int:
    print(f"起始: rss={rss_mb()}MB  系统可用内存={free_ram_mb()}MB")

    # ---- 1) 嵌入模型 ----
    from app.utils import embedding_client

    t0 = time.perf_counter()
    emb = embedding_client._get_embedder()
    print(f"[embedder 加载] {time.perf_counter() - t0:6.2f}s  rss={rss_mb()}MB  free={free_ram_mb()}MB")

    t0 = time.perf_counter()
    vec = embedding_client.embed(["报销流程是怎样的?"]) if emb is not None else None
    print(f"[embedder 首查] {time.perf_counter() - t0:6.2f}s  dim={len(vec[0]) if vec else 'n/a'}")

    # ---- 2) 重排模型(第二个进程内模型, ~2.3GB) ----
    rr = step("reranker 加载", lambda: embedding_client._get_reranker())

    # ---- 3) 真实检索 ----
    from app.knowledge.retrieval.graph_rag import hybrid_retrieve

    # permitted_doc_ids=[] 表示"谁都看不到用户文档", 与 E2E 后端一致
    # (它的 documents 表是空的)。faqs 按 FAQ_SCOPE_POLICY 豁免, 应仍有结果。
    out = step(
        "hybrid_retrieve",
        lambda: hybrid_retrieve(
            "报销流程是怎样的?",
            [],
            5,
            permitted_doc_ids=[],
            user_id="probe",
            user_roles=["admin"],
        ),
    )
    if out is not None:
        print(f"  merged={len(out.get('merged', []))}  reranked={len(out.get('reranked', []))}")
        ctx = out.get("context_text", "")
        print(f"  context_text 长度={len(ctx)}")
        for item in out.get("merged", [])[:3]:
            print(f"   - {str(item)[:120]}")

    print(f"结束: rss={rss_mb()}MB  free={free_ram_mb()}MB  reranker={'有' if rr else '无'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
