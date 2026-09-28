"""涓存椂鎺㈤拡: 楠岃瘉 conversation_id 鏄惁鐪熺殑闅旂浜嗗浘鐘舵€?(鐢ㄥ畬鍗冲垹)"""
import json
import os
import tempfile

import httpx

out = []
tok = httpx.post(
    "http://localhost:18000/api/auth/login",
    json={"username": "admin", "password": "Abc123"},
    timeout=30,
).json()["access_token"]


def ask(cid, msg):
    r = httpx.post(
        "http://localhost:18000/api/chat",
        json={"message": msg, "conversation_id": cid},
        headers={"Authorization": "Bearer " + tok},
        timeout=220,
    )
    role = step = err = ""
    for line in r.text.splitlines():
        if not line.startswith("data: "):
            continue
        try:
            d = json.loads(line[6:])
        except Exception:
            continue
        if d.get("type") == "role":
            role = d.get("role")
        if d.get("type") == "error":
            err = d.get("message", "")[:60]
        if d.get("type") == "step" and d.get("step") == "intent_recognition":
            step = json.dumps(d.get("data", {}), ensure_ascii=False)[:100]
    return role, step, err


# 1) 鍏ㄦ柊 conversation_id
r1 = ask("iso_A", "浣犲ソ")
out.append("iso_A  鍏ㄦ柊 cid  role=%-8s %s %s" % (r1[0], r1[1], r1[2]))
# 2) 鍚屼竴 cid 鍐嶉棶涓嶅悓闂 鈥斺€?鑻ョ姸鎬佽澶嶇敤浼氫覆
r2 = ask("iso_A", "鏀粯缃戝叧鐨?API 闄愭祦鏄灏戯紵")
out.append("iso_A  绗簩闂? role=%-8s %s %s" % (r2[0], r2[1], r2[2]))
# 3) 鍙︿竴涓叏鏂?cid
r3 = ask("iso_B", "ERR-DB3002 鎬庝箞瑙ｅ喅锛?)
out.append("iso_B  鍏ㄦ柊 cid  role=%-8s %s %s" % (r3[0], r3[1], r3[2]))

p = os.path.join(tempfile.gettempdir(), "vr_iso.txt")
with open(p, "w", encoding="utf-8") as f:
    f.write("\n".join(out))
print("WROTE", p)
