"""临时探针: 抓原始 SSE, 确认 transfer 事件 (用完即删)"""
import json
import os
import tempfile

import httpx

BASE = os.environ.get("PROBE_BASE", "http://localhost:3000")
MSG = os.environ.get("PROBE_Q", "订单系统的优惠券能叠加吗？我找不到相关文档")
CID = "raw_tr_%d" % (abs(hash(MSG)) % 99999)

tok = httpx.post(
    BASE + "/api/auth/login",
    json={"username": "admin", "password": "Abc123"},
    timeout=30,
).json()["access_token"]

r = httpx.post(
    BASE + "/api/chat",
    json={"message": MSG, "conversation_id": CID},
    headers={"Authorization": "Bearer " + tok},
    timeout=240,
)

out = ["status=%s len=%d" % (r.status_code, len(r.text))]
for line in r.text.splitlines():
    if not line.startswith("data: "):
        continue
    try:
        d = json.loads(line[6:])
    except Exception:
        continue
    t = d.get("type")
    if t in ("transfer", "role", "error", "done", "interrupt"):
        out.append("EVENT %-10s %s" % (t, json.dumps(d, ensure_ascii=False)[:220]))

p = os.path.join(tempfile.gettempdir(), "vr_raw_sse.txt")
with open(p, "w", encoding="utf-8") as f:
    f.write("\n".join(out))
print("WROTE_RAW", p)
