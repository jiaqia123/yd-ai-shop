"""只运行新增AI测试；显式启用随机隔离schema，禁止运行旧全量回归。"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def model_smoke():
    from langchain.agents import create_agent
    from langchain.tools import tool
    from langchain_openai import ChatOpenAI

    @tool
    def ping_guide() -> str:
        """检查导购工具调用是否可用。"""
        return "GUIDE_TOOL_OK"

    model = ChatOpenAI(model="qwen-plus", api_key=os.environ["DASHSCOPE_API_KEY"],
        base_url=os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        temperature=0.2, timeout=40, max_retries=1, extra_body={"enable_thinking": False})
    agent = create_agent(model=model, tools=[ping_guide], system_prompt="请先调用ping_guide，再中文报告工具结果。")
    result = agent.invoke({"messages": [{"role": "user", "content": "检查导购工具调用"}]}, config={"recursion_limit": 6})
    assert any(getattr(m, "name", None) == "ping_guide" for m in result["messages"])
    print("真实qwen-plus：工具调用→工具结果→最终回复，验证通过。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--isolated-project-schema", action="store_true", help="在项目DB中新建随机隔离schema，测试后仅删除该schema")
    parser.add_argument("--model-smoke", action="store_true", help="额外执行一次真实模型无业务数据的工具调用")
    args = parser.parse_args()
    from app.db.postgres import SQLALCHEMY_DATABASE_URL  # 加载后端本机配置，不输出凭证
    if args.isolated_project_schema:
        os.environ["AI_GUIDE_TEST_DATABASE_URL"] = SQLALCHEMY_DATABASE_URL
        os.environ["AI_GUIDE_TEST_ALLOW_SCHEMA"] = "1"
    import pytest
    status = pytest.main([str(ROOT / "tests/test_ai_guide.py"), str(ROOT / "tests/test_ai_checkout.py"), str(ROOT / "tests/test_ai_schema.py"), "-q", "--tb=short"])
    if status:
        raise SystemExit(status)
    if args.model_smoke:
        model_smoke()
