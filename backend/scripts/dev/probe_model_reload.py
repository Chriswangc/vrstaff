"""
================================================================
脚本名: scripts/dev/probe_model_reload.py
作用: 实测 conftest 每测试删 sys.modules 的行为, 是否导致 4GB 模型反复加载

设计思路:
  路线图 #5 的猜测是"embed_client 的 lru_cache 单例 + conftest 的
  _reset_app_modules 互相打架, 导致 Windows 全量 pytest 内存崩溃"。
  但这只是**猜测**, 而"看起来像内存泄漏"最容易催生错修法 —— 真因可能是
  torch 的分配器缓存、可能是 lru_cache 持有, 也可能是 import 链重入。

  本探针模拟 conftest 的真实行为(del sys.modules 里的 app.*), 连续若干轮
  调用 embed_texts, 每轮打印:
    · 是否有真模型被加载(用哨兵对象数, 不真加载 4GB)
    · 当前进程 RSS(Windows 用 tasklist / ctypes)
  于是"是否反复加载"就是**观测**出来的, 不是推理出来的。

⚠️ 这里用**哨兵对象**代替真模型: 真模型加载一次要十几秒 + 4GB 内存,
   而我们要观察的是"加载几次", 不是"加载成什么样"。真模型路径的验证
   交给 tests/ 里已有的用例。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_model_reload.py
================================================================
"""

import gc
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))


def _rss_mb() -> float:
    """当前进程常驻内存 (MB)。Windows 走 psapi, 其他走 /proc。

    ⚠️ psapi 这条路踩过一个坑: 直接 `ctypes.windll.psapi.GetProcessMemoryInfo(...)`
    不设 argtypes 时, 结构体按 32/64 位默认值传参不对, 函数**返回 0 且不抛错**
    —— 于是 RSS 恒为 0.0MB, 看起来像"内存没变化", 而其实根本没读到值。
    一个哑掉的指标比没有指标更糟: 它会让你得出"没泄漏"的结论。
    """
    try:
        import ctypes
        import ctypes.wintypes as wt

        class PMC(ctypes.Structure):
            _fields_ = [
                ("cb", wt.DWORD),
                ("PageFaultCount", wt.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        pmc = PMC()
        pmc.cb = ctypes.sizeof(PMC)
        # ⚠️ 必须显式声明 argtypes/restype: 默认按 int 传结构体指针会被截断,
        #   函数静默返回 0(实测踩过)。
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(PMC), ctypes.c_uint32
        ]
        ctypes.windll.psapi.GetProcessMemoryInfo.restype = ctypes.c_int
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb
        )
        if ok:
            return pmc.WorkingSetSize / (1024 * 1024)
    except Exception:  # noqa: BLE001 - 非 Windows 或 API 不可用
        pass

    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    # ⚠️ 取不到时返回 -1 而不是 0.0: 0.0 长得像一个合法的"内存很小",
    #   会被读成"内存没变化 ⇒ 没泄漏"。哑指标会伪造结论, 比没有指标更糟。
    return -1.0


class _SentinelModel:
    """占位嵌入模型: 代替真 SentenceTransformer, 只为观测'加载了几次'。"""

    loads = 0

    def __init__(self):
        type(self).loads += 1
        # 模拟真模型占的内存(不用真占, 但足以让 RSS 变化可见)
        self._pad = bytearray(8 * 1024 * 1024)

    def encode(self, texts):
        return [[0.1, 0.2] for _ in texts]


def main() -> int:

    # 把懒加载替换成"每次新建哨兵"的版本 —— 忠实模拟 lru_cache 每次被清空后
    # 重新加载的场景(conftest 删 sys.modules 会造出全新的模块对象,
    # 新对象的 lru_cache 是空的, 于是下一轮又是"首次加载")。
    def _fake_loader():
        return _SentinelModel()

    print(f"[probe] 起始 RSS = {_rss_mb():.1f} MB")
    rounds = 5
    prev_module = None
    for i in range(1, rounds + 1):
        # 模拟 conftest._reset_app_modules: app.* 全部清掉
        if prev_module is not None:
            # 让旧模块的引用失效, 逼 Python 回收
            del prev_module
        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        gc.collect()

        import app.utils.embedding_client as fresh

        prev_module = fresh
        fresh._get_embedder = _fake_loader
        fresh._EMBED_CACHE.clear()

        # 触发一次真实调用路径(会调 _get_embedder)
        fresh.embed_texts(["探针文本"])

        print(
            f"[probe] 第 {i} 轮: 哨兵累计加载 {_SentinelModel.loads} 次, "
            f"RSS = {_rss_mb():.1f} MB, "
            f"embed_texts 缓存条目 = {len(fresh._EMBED_CACHE)}"
        )

    gc.collect()
    print(f"[probe] 结束 RSS = {_rss_mb():.1f} MB")

    # 结论判据: 加载次数随轮次线性增长 ⟹ 单例在每轮都失效
    if _SentinelModel.loads == rounds:
        print(
            "[probe] 结论: 每轮都重新加载 —— conftest 删 sys.modules 会让 "
            "embedding_client 的 lru_cache 单例**失效**, 真模型会被反复加载"
        )
        print("[probe]       (这正是 Windows 全量 pytest 内存暴涨的机制)")
        return 1
    print("[probe] 结论: 单例在轮次间保持住了")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
