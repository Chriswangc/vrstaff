"""Snapshot the Milvus collection state via pymilvus (read-only).

Used by the D-1 acceptance test (ops/verify_milvus_heal.sh) to prove the
self-heal did NOT wipe the collection metadata, and to record the corpus size.
"""
from __future__ import annotations

import json
import sys

from pymilvus import MilvusClient


def main() -> None:
    uri = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:19530"
    try:
        client = MilvusClient(uri=uri)
        cols = client.list_collections()
        print(f"collections = {json.dumps(cols, ensure_ascii=False)}")
        for name in cols:
            try:
                stats = client.get_collection_stats(name)
                print(f"  {name}: {json.dumps(stats, ensure_ascii=False)}")
            except Exception as exc:  # noqa: BLE001
                print(f"  {name}: stats failed: {exc}")
    except Exception as exc:  # noqa: BLE001
        print(f"FAILED: {exc}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
