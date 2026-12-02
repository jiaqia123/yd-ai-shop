"""经营分析图的离线单测

只验证「图本身」的行为，不连模型、不连 HTTP 接口：
    · 三路 analyst 是并行 fan-out，不是串行
    · critic 判失败后 retry 只重派失败角色，且只重试一次
    · 重试仍失败时，failed_targets 留着、报告里写明缺失

用法（在 backend 目录）：
    python tests/test_analysis_graph.py
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["ANALYSIS_LLM"] = "off"   # 必须在 import service 之前

from app.db.postgres import SessionLocal  # noqa: E402
from app.service import analysis_agent_service as agent  # noqa: E402
from app.service import analysis_metrics  # noqa: E402

RESULTS = []


def check(name, cond, extra=""):
    RESULTS.append((bool(cond), name, extra))


def _metrics():
    db = SessionLocal()
    try:
        start, end = analysis_metrics.resolve_range(7, None, None)
        return analysis_metrics.collect(db, start, end), start, end
    finally:
        db.close()


def _patch_rule_fail(key_should_fail, times=1):
    """替换规则结论：指定角色前 N 次抛错，模拟"这个角色自己算崩了" """
    origin = agent._rule_report
    state = {"n": 0}

    def fake(key, metrics):
        if key == key_should_fail and state["n"] < times:
            state["n"] += 1
            raise RuntimeError("模拟该角色执行失败")
        return origin(key, metrics)

    agent._rule_report = fake
    return lambda: setattr(agent, "_rule_report", origin)


def main():
    metrics, start, end = _metrics()

    # ---------- 1. 正常一轮 ----------
    events = []
    result = agent.run(metrics, start, end, emit=events.append)
    check("正常一轮跑出三份结论",
          all(result["reports"].get(k) for k in ("sales", "funnel", "goods")))
    check("正常一轮不重试", result["retry_count"] == 0, result["retry_count"])
    check("正常一轮无失败角色", result["failed_targets"] == [], result["failed_targets"])
    check("报告含关键章节", "## 主要发现" in result["report"])
    check("离线运行标记为降级", result["degraded"] is True)

    order = [(e["node"], e["status"]) for e in events]
    critic_at = next(i for i, (n, _) in enumerate(order) if n == "critic")
    running = [i for i, (n, s) in enumerate(order) if s == "running" and n.startswith("analyst_")]
    check("三个分析师都起了", len(running) == 3, str(running))
    check("三个分析师在 critic 之前全部启动（并行 fan-out）",
          all(i < critic_at for i in running), f"{running} vs critic@{critic_at}")

    # ---------- 2. 失败一次 → 重试成功 ----------
    restore = _patch_rule_fail("funnel", times=1)
    try:
        events = []
        result = agent.run(metrics, start, end, emit=events.append)
    finally:
        restore()

    check("失败一次后重试计数为 1", result["retry_count"] == 1, result["retry_count"])
    check("重试后无失败角色", result["failed_targets"] == [], result["failed_targets"])
    check("重试后漏斗结论恢复", bool(result["reports"]["funnel"].get("headline")),
          result["reports"]["funnel"].get("headline", "")[:30])

    # 只看 running 事件：done/error 事件是同一轮里的第二次回调，会重复计数
    second_round = [e["node"] for e in events
                    if e["node"].startswith("analyst_") and e["status"] == "running"]
    check("第二轮只重派失败角色（漏斗）",
          second_round.count("analyst_funnel") == 2
          and second_round.count("analyst_sales") == 1
          and second_round.count("analyst_goods") == 1,
          str(second_round))

    # ---------- 3. 一直失败 → 只重试一次，报告写明缺失 ----------
    restore = _patch_rule_fail("funnel", times=99)
    try:
        result = agent.run(metrics, start, end)
    finally:
        restore()

    check("连续失败也只重试一次", result["retry_count"] == 1, result["retry_count"])
    check("仍失败的角色留在 failed_targets", result["failed_targets"] == ["funnel"],
          str(result["failed_targets"]))
    check("报告写明该部分缺失", "数据缺失" in result["report"],
          result["report"][-200:].replace("\n", " ")[:80])
    check("另一角色结论不受影响", bool(result["reports"]["sales"].get("headline")))

    print()
    for ok, name, extra in RESULTS:
        print(f"  {'✓' if ok else '✗'} {name}" + (f"   [{extra}]" if not ok else ""))
    passed = sum(1 for ok, _, _ in RESULTS if ok)
    print(f"\n经营分析图单测：{passed}/{len(RESULTS)} 通过")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
