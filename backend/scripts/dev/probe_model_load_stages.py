"""
================================================================
probe_model_load_stages.py — 把"加载模型"这件事拆成几段分别计时
================================================================

为什么要有这个探针:
  probe_retrieval_latency.py 卡在 `_get_embedder()` 里**十分钟不动** ——
  0 CPU、0 磁盘 I/O、0 网络连接、30 个线程全在 Wait/UserRequest。
  这是**阻塞**, 不是"慢"。而慢与阻塞的下一步完全不同:
    · 慢   → 缩超时/换机器
    · 阻塞 → 找出它到底卡在哪一段(导入 torch? 建线程池? 读权重?)
  所以这里把一段黑盒拆成三个可单独观察的阶段, 每段打完立刻 flush。

阶段:
  1. import torch                      —— 只导库, 不建任何东西
  2. from sentence_transformers import —— 重量级导入(torch 后端、tokenizers…)
  3. SentenceTransformer(<本地路径>)   —— 真正读 2.27GB 权重并建模

用法:
  cd backend && .venv/Scripts/python.exe -u scripts/dev/probe_model_load_stages.py
================================================================
"""

import os
import sys
import time
from pathlib import Path

# ⚠️ 必须在 import torch **之前**设好: 离线模式让 HF 任何一次"要不要去网上
#   取个 metadata"的询问都直接失败返回, 而不是挂在一个没有超时的 socket 上。
#   这正是"无网络机器上加载模型卡死"最常见的成因。
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def mark(label: str, t0: float) -> float:
    now = time.perf_counter()
    print(f"[{label}] {now - t0:7.2f}s", flush=True)
    return now


def main() -> int:
    t = time.perf_counter()
    print(f"起点 HF_HUB_OFFLINE={os.environ['HF_HUB_OFFLINE']}", flush=True)

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    t = mark("import app.config", t)

    from pathlib import Path as _P

    from app.config import settings

    model_path = str(_P(settings.MODELS_DIR) / _P(settings.EMBEDDING_MODEL_NAME).name)
    t = mark("读 settings", t)
    print(f"    模型路径={model_path}  存在={_P(model_path).exists()}", flush=True)

    import torch

    t = mark("import torch", t)
    print(f"    torch={torch.__version__} threads={torch.get_num_threads()}", flush=True)

    from sentence_transformers import SentenceTransformer

    t = mark("import sentence_transformers", t)

    st = SentenceTransformer(model_path, device="cpu")
    t = mark("SentenceTransformer(...)", t)
    print(f"    维度={st.get_sentence_embedding_dimension()}", flush=True)

    vec = st.encode(["报销流程是怎样的?"], normalize_embeddings=True)
    t = mark("首次 encode", t)
    print(f"    向量维度={len(vec[0])}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
