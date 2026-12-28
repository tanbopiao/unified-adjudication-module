"""分级闸门测试。"""

from datetime import datetime

from adjudication import (
    Action,
    ActionClass,
    CriterionHit,
    GateOutcome,
    GatePolicy,
)


def make_action(cls=ActionClass.ORDINARY, **kw):
    return Action(
        actor="bot",
        action_type="deploy",
        action_class=cls,
        occurred_at=datetime(2026, 12, 28, 10, 0),
        **kw,
    )


def test_ordinary_no_hits_auto_approves():
    policy = GatePolicy()
    assert policy.decide(make_action(), []) is GateOutcome.AUTO_APPROVE


def test_financial_always_escalates_even_without_hits():
    policy = GatePolicy()
    assert (
        policy.decide(make_action(ActionClass.FINANCIAL), [])
        is GateOutcome.ESCALATE
    )


def test_all_sensitive_classes_escalate():
    policy = GatePolicy()
    for cls in (ActionClass.IDENTITY, ActionClass.LEGAL, ActionClass.IRREVERSIBLE):
        assert policy.decide(make_action(cls), []) is GateOutcome.ESCALATE


def test_any_criterion_hit_escalates_ordinary_action():
    policy = GatePolicy()
    hits = [CriterionHit(criterion="business_hours", detail="非业务时段")]
    assert policy.decide(make_action(), hits) is GateOutcome.ESCALATE


def test_escalate_classes_fixed_at_deploy_time():
    policy = GatePolicy()
    # 运行期无法通过公开接口把 FINANCIAL 移出硬闸
    assert ActionClass.FINANCIAL in policy.escalate_classes
    snapshot = policy.config_snapshot()
    assert "financial" in snapshot["escalate_classes"]
