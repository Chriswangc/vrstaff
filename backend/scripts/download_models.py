"""
============================================================
作用: 从 ModelScope 下载 bge-m3 和 bge-reranker-v2-m3 到本地 models/ 目录

使用方式（在 backend 目录下）:
    python scripts/download_models.py                    # 两个都下
    python scripts/download_models.py --only embedder    # 只下 bge-m3(2.3GB)
    python scripts/download_models.py --dir /tmp/models   # 下到别处

为什么用 ModelScope 而不是 HuggingFace？
  → 国内网络环境下载快且稳定
  → 模型完全一致（BAAI 官方镜像）
下载位置: 默认 仓库根目录 models/
    models/bge-m3/              (~2.3GB)
    models/bge-reranker-v2-m3/  (~2.2GB)
docker-compose 的 infinity 服务挂载此目录，离线加载模型

⭐⭐ 为什么加 --only / --dir（2026-11-19 批次 B0-4 的 CI 接线）:
  「全真链路」那条 E2E 只用得上**嵌入模型**（重排被 e2e conftest 显式关掉:
  RERANK_ENABLED=false ⇒ 冷加载 2.2GB cross-encoder 会独占 GIL, 把事件循环
  饿死, 实测把请求冻了 42 分钟）⇒ CI 里下 2.2GB 的重排模型是**纯浪费**。
  ⇒ --only embedder 只下必需的那一份; --dir 让 CI 下到临时目录（不污染仓库根）。
============================================================
"""

import argparse
import sys
from pathlib import Path

# 仓库根目录（backend/scripts/../..）
ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = ROOT / "models"

MODELS = [
    ("BAAI/bge-m3", "bge-m3"),
    ("BAAI/bge-reranker-v2-m3", "bge-reranker-v2-m3"),
]

#: --only 的取值 → 该档要下的模型（本地名）
_ONLY_SETS = {
    "all": {"bge-m3", "bge-reranker-v2-m3"},
    "embedder": {"bge-m3"},
    "reranker": {"bge-reranker-v2-m3"},
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="download_models.py",
        description="从 ModelScope 下载本地模型（bge-m3 / bge-reranker-v2-m3）",
    )
    parser.add_argument(
        "--only",
        choices=sorted(_ONLY_SETS),
        default="all",
        help="只下哪一份（默认 all）",
    )
    parser.add_argument(
        "--dir",
        default=None,
        help="下载目录（默认: 仓库根 models/）",
    )
    args = parser.parse_args(argv)

    try:
        from modelscope import snapshot_download
    except ImportError:
        print(
            "❌ 缺少 modelscope —— 先装它: pip install modelscope",
            file=sys.stderr,
        )
        return 2

    target_dir = Path(args.dir).resolve() if args.dir else MODELS_DIR
    wanted = _ONLY_SETS[args.only]
    target_dir.mkdir(parents=True, exist_ok=True)

    for model_id, local_name in MODELS:
        if local_name not in wanted:
            continue
        target = target_dir / local_name
        # 已下载（有 config.json）则跳过
        if (target / "config.json").exists():
            print(f"[Download] {model_id} 已存在，跳过: {target}")
            continue

        print(f"[Download] 开始下载 {model_id} → {target} （首次约 2GB+，请耐心等待）")
        snapshot_download(model_id, local_dir=str(target))
        print(f"[Download] 完成: {model_id}")

    print(f"\n[Download] 模型就绪: {target_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
