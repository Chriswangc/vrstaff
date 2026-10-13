"""
================================================================
脚本名: scripts/dev/probe_fake_llm.py
作用: 验证 fake_llm_server 真的能被**项目自己的 LLM 封装**驱动

设计思路:
  假 LLM 的失败模式非常阴: 手写 httpx 打过去 200, 换成 langchain-openai
  就 401 / JSON 解析失败 / tool_calls 取不到 —— 而这些在 E2E 里表现为
  "任务 FAILED", 极难定位。所以这里用 app.utils.llm 的**真实调用路径**
  (get_llm) 打一遍, 三种形态各验一次:
    1. 普通 invoke          → 拿得到 content
    2. 流式 astream         → 逐 token 增量非空(验证 SSE chunk 形状对)
    3. bind_tools + invoke  → AIMessage.tool_calls 有值(验证派单脚本)
  退出码按退出码判成败, 不看打印 —— 打印全对但非 0 退出仍然是失败。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_fake_llm.py
================================================================
"""

import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(
    os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )
)
sys.path.insert(0, str(BACKEND_ROOT))

from scripts.dev.fake_llm_server import FakeLLMServer  # noqa: E402


def main() -> int:
    # ⭐ 必须在 import app.* **之前**设好 env: settings 是模块级单例,
    #    import 后再改 env 不会生效 (踩过这类"改了没反应"的坑)。
    with FakeLLMServer() as srv:
        import os
        import sys
        from pathlib import Path

        # 复用 e2e 测试桩凭据生成器, 不在源码里写字面量
        sys.path.insert(
            0,
            os.path.dirname(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            ),
        )
        from tests_e2e._test_credentials import fake_llm_key  # noqa: E402

        os.environ["LLM_BASE_URL"] = srv.base_url
        os.environ["LLM_API_KEY"] = fake_llm_key()
        os.environ["LLM_MODEL"] = "fake-llm-e2e"
        os.environ["LLM_PROVIDER"] = "openai"
        os.environ["LLM_PROTOCOL"] = "openai"

        from app.utils.llm import get_llm
        from langchain_core.messages import HumanMessage

        failures: list[str] = []

        # 1) 普通 invoke
        llm = get_llm(temperature=0.0)
        msg = llm.invoke([HumanMessage(content="你好")])
        content = msg.content if isinstance(msg.content, str) else str(msg.content)
        print(f"[probe] invoke content = {content[:60]!r}")
        if not content.strip():
            failures.append("普通 invoke 返回空 content")

        # 2) 流式
        chunks: list[str] = []
        async def _drain():
            async for chunk in llm.astream([HumanMessage(content="流式测试")]):
                if isinstance(chunk.content, str):
                    chunks.append(chunk.content)

        import asyncio

        asyncio.run(_drain())
        joined = "".join(chunks)
        print(f"[probe] astream 收到 {len(chunks)} 个 chunk, 拼出 {len(joined)} 字")
        if not joined.strip():
            failures.append(f"astream 无有效增量 (chunks={len(chunks)})")

        # 3) bind_tools → tool_calls
        from langchain_core.tools import tool

        @tool
        def ask_knowledge(question: str) -> str:
            """检索知识库"""
            return "stub"

        bound = llm.bind_tools([ask_knowledge])
        tool_msg = bound.invoke([HumanMessage(content="报销怎么走?")])
        calls = getattr(tool_msg, "tool_calls", None) or []
        print(f"[probe] tool_calls = {[(c.get('name'), c.get('args')) for c in calls]}")
        if not calls:
            failures.append("bind_tools 未产出 tool_calls (派单脚本没命中)")
        elif calls[0].get("name") != "ask_knowledge":
            failures.append(f"tool_calls 名字不对: {calls[0].get('name')}")

        print(f"[probe] 假 LLM 共收到 {len(srv.calls)} 次请求")

        if failures:
            for f in failures:
                print(f"[probe] FAIL: {f}")
            return 1
        print("[probe] 全部通过")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
