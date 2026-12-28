"""判据前置引擎测试。"""

from datetime import datetime

import pytest

from adjudication import (
    Action,
    ActionClass,
    AmountBaselineCriterion,
    BusinessHoursCriterion,
    CriteriaEngine,
    NewPayeeCriterion,
    PayeeWhitelistCriterion,
    SensitiveTargetCriterion,
)


def make_action(**kw):
    defaults = dict(
        actor="erp-bot",
        action_type="bank_transfer",
        action_class=ActionClass.FINANCIAL,
        amount=5000.0,
        payee="供应商甲",
        occurred_at=datetime(2026, 12, 28, 10, 30),
    )
    defaults.update(kw)
    return Action(**defaults)


def test_business_hours_hit_outside_window():
    c = BusinessHoursCriterion(start="08:00", end="20:00")
    night = make_action(occurred_at=datetime(2026, 12, 28, 2, 30))
    hit = c.evaluate(night)
    assert hit is not None and hit.criterion == "business_hours"
    assert c.evaluate(make_action()) is None


def test_business_hours_missing_time_hits():
    c = BusinessHoursCriterion()
    hit = c.evaluate(make_action(occurred_at=None))
    assert hit is not None


def test_payee_whitelist():
    c = PayeeWhitelistCriterion(whitelist=["供应商甲", "供应商乙"])
    hit = c.evaluate(make_action(payee="陌生账户"))
    assert hit is not None and "不在白名单" in hit.detail
    assert c.evaluate(make_action(payee="供应商甲")) is None


def test_new_payee():
    c = NewPayeeCriterion(known_payees=["供应商甲"])
    hit = c.evaluate(make_action(payee="新收款方"))
    assert hit is not None and "无历史往来" in hit.detail


def test_amount_baseline_deviation():
    c = AmountBaselineCriterion(baseline_mean=1000.0, max_deviation_ratio=3.0)
    hit = c.evaluate(make_action(amount=9000.0))
    assert hit is not None and "偏离上限" in hit.detail
    assert c.evaluate(make_action(amount=2000.0)) is None


def test_amount_hard_limit():
    c = AmountBaselineCriterion(baseline_mean=1000.0, hard_limit=5000.0)
    hit = c.evaluate(make_action(amount=5001.0))
    assert hit is not None and "硬上限" in hit.detail


def test_sensitive_target():
    c = SensitiveTargetCriterion(sensitive_targets=["payment-gateway"])
    hit = c.evaluate(make_action(target="prod/payment-gateway/transfer"))
    assert hit is not None
    assert c.evaluate(make_action(target="dev/sandbox")) is None


def test_engine_only_evaluates_registered_criteria():
    engine = CriteriaEngine(
        [PayeeWhitelistCriterion(whitelist=["供应商甲"])]
    )
    hits = engine.evaluate(make_action(payee="陌生账户"))
    assert len(hits) == 1
    # 未注册的判据不参与裁决：金额再离谱也不会新增命中
    hits_again = engine.evaluate(make_action(payee="陌生账户", amount=10**9))
    assert [h.criterion for h in hits_again] == ["payee_whitelist"]
    assert engine.registered_names == ["payee_whitelist"]


def test_engine_rejects_duplicate_registration():
    engine = CriteriaEngine()
    c = PayeeWhitelistCriterion(whitelist=[])
    engine.register(c)
    with pytest.raises(ValueError):
        engine.register(c)
