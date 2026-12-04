"""
================================================================
模块名: download_models.py
作用: 从 ModelScope 下载 bge-m3 和 bge-reranker-v2-m3 到本地 models/ 目录

⛔ 本文件是**重复副本, 请删除**。
   真正被执行的那份是 `backend/scripts/download_models.py`（`start.sh:239`
   调用的就是它），内容与本文件**逐字节相同**（忽略空白差异）。

   历史成因: AGENTS.md 的"手动下载"示例曾经指向 `scripts/dev/` 这条路径,
   于是有人复制了一份过去, 两边各改各的。AGENTS.md 现已统一指向
   `scripts/download_models.py`, 本文件再无任何调用方
   （`grep scripts/dev/download_models` 在 tests/ 与 scripts/ 里均为 0 命中）。

   保留原因: 执行环境缺少可回收删除器(mavis-trash 不可用), 无法物理删除。
   **不要修改本文件** —— 改 `scripts/download_models.py` 才是有效的。
================================================================

使用方式（在 backend 目录下）:
    python scripts/download_models.py

为什么用 ModelScope 而不是 HuggingFace？
  → 国内网络环境下载快且稳定
  → 模型完全一致（BAAI 官方镜像）
下载位置: 仓库根目录 models/
  models/bge-m3/              (~2.3GB)
  models/bge-reranker-v2-m3/  (~2.2GB)
docker-compose 的 infinity 服务挂载此目录，离线加载模型
================================================================
"""

from pathlib import Path

# 仓库根目录（backend/scripts/../..）
ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = ROOT / "models"

MODELS = [
    ("BAAI/bge-m3", "bge-m3"),
    ("BAAI/bge-reranker-v2-m3", "bge-reranker-v2-m3"),
]


def main():
    from modelscope import snapshot_download

    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    for model_id, local_name in MODELS:
        target = MODELS_DIR / local_name
        # 已下载（有 config.json）则跳过
        if (target / "config.json").exists():
            print(f"[Download] {model_id} 已存在，跳过: {target}")
            continue

        print(f"[Download] 开始下载 {model_id} → {target} （首次约 2GB+，请耐心等待）")
        snapshot_download(model_id, local_dir=str(target))
        print(f"[Download] 完成: {model_id}")

    print(f"\n[Download] 全部模型就绪: {MODELS_DIR}")


if __name__ == "__main__":
    main()
