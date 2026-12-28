"""端到端演示：银企直联AI攻击链撞上统一评审裁决模块。

运行：python demo_attack_chain.py
（在仓库根目录，或设置 PYTHONPATH=.）

演示四个场景：
  1. 正常付款（金融类）→ 转带外人工，审批人带外批准 → 放行
  2. 攻击者签名前篡改指令 → 三/四判据命中 → 带外人工否决 → 拦截
  3. 被入侵系统内伪造审批 → 令牌不符被忽略 → 不生效
  4. 事后篡改裁决日志 → 哈希链复算发现篡改
"""

from datetime import datetime

from adjudication import (
    Action,
    ActionClass,
    AdjudicationModule,
    AppendOnlyLedger,
    ApprovalBroker,
    ApprovalDecision,
    BusinessHoursCriterion,
    CriteriaEngine,
    Decision,
    AmountBaselineCriterion,
    GatePolicy,
    NewPayeeCriterion,
    PayeeWhitelistCriterion,
    SimulatedOutOfBandChannel,
)


def build_module():
    engine = CriteriaEngine(
        [
            BusinessHoursCriterion(start="08:00", end="20:00"),
            PayeeWhitelistCriterion(whitelist=["供应商甲", "供应商乙", "工资代发户"]),
            NewPayeeCriterion(known_payees=["供应商甲", "供应商乙", "工资代发户"]),
            AmountBaselineCriterion(baseline_mean=20000.0, max_deviation_ratio=3.0),
        ]
    )
    email = SimulatedOutOfBandChannel("email")
    sms = SimulatedOutOfBandChannel("sms")
    broker = ApprovalBroker(channels=[email, sms])
    ledger = AppendOnlyLedger()
    return AdjudicationModule(engine, GatePolicy(), broker, ledger), email, sms, ledger


def banner(title):
    print("\n" + "=" * 62)
    print(title)
    print("=" * 62)


def main():
    module, email, sms, ledger = build_module()

    # ---------- 场景 1：正常付款（金融类，走带外人工批准） ----------
    banner("场景 1：正常付款 → 分级闸门转带外人工 → CFO 带外批准")
    normal = Action(
        actor="erp-bot",
        action_type="bank_transfer",
        action_class=ActionClass.FINANCIAL,
        amount=15000.0,
        payee="供应商甲",
        occurred_at=datetime(2026, 12, 28, 10, 30),
        description="支付货款",
    )
    # 预演：请求送达后 CFO 从短信通道批准
    original_sms_deliver = sms.deliver

    def sms_deliver_approve(request):
        receipt = original_sms_deliver(request)
        print("[带外] 审批请求已送达 CFO：")
        print(request.render_summary())
        sms.respond(
            request.request_id, ApprovalDecision.APPROVED,
            token=request.token, approver="cfo",
        )
        return receipt

    sms.deliver = sms_deliver_approve
    result = module.adjudicate(normal)
    print(f"\n裁决结果：{result.decision.value}（{result.reason}）")

    # ---------- 场景 2：攻击链 ----------
    banner("场景 2：攻击者签名前篡改指令 → 判据命中 → 带外否决拦截")
    tampered = Action(
        actor="erp-bot(被入侵)",
        action_type="bank_transfer",
        action_class=ActionClass.FINANCIAL,
        amount=880000.0,
        payee="攻击者账户",
        occurred_at=datetime(2026, 12, 28, 2, 30),
        description="对公转账（签名前被篡改）",
    )
    print("[攻击] 攻击者已潜入企业 ERP，在数字签名生成前篡改：")
    print("       收款人 供应商甲 → 攻击者账户；金额 1.5万 → 88万；时间 凌晨 02:30")

    # 预演：请求送达后，攻击者在被入侵系统内伪造批准（令牌不符），
    # 随后 CFO 从邮件通道真实否决
    def sms_deliver_attack(request):
        receipt = original_sms_deliver(request)
        print("\n[带外] 审批请求已送达 CFO（摘要见下）：")
        print(request.render_summary())
        print("\n[攻击] 攻击者在被入侵系统内伪造「批准」响应（令牌不符）……")
        email.respond(
            request.request_id, ApprovalDecision.APPROVED,
            token="attacker-forged-token", approver="attacker",
        )
        print("[带外] CFO 在邮件通道看到异常（凌晨/陌生收款方/金额巨大），否决。")
        sms.respond(
            request.request_id, ApprovalDecision.REJECTED,
            token=request.token, approver="cfo",
        )
        return receipt

    sms.deliver = sms_deliver_attack
    result = module.adjudicate(tampered)
    print(f"\n裁决结果：{result.decision.value}（{result.reason}）")
    print("命中判据：")
    for h in result.hits:
        print(f"  - [{h.criterion}] {h.detail}")

    # ---------- 场景 3：日志复算与篡改检测 ----------
    banner("场景 3：裁决日志复算 + 事后篡改检测")
    print(f"账本共 {len(ledger.entries)} 条记录，复算：{ledger.verify() or '链完整'}")
    print("\n[攻击] 攻击者事后把日志里的「否决」改成「批准」……")
    for entry in ledger.entries:
        if entry.payload.get("decision") == "rejected_by_human":
            entry.payload["decision"] = "approved_by_human"
    problems = ledger.verify()
    print(f"复算发现 {len(problems)} 处篡改：")
    for p in problems:
        print(f"  - {p}")

    banner("演示结束：签名有效 ≠ 意愿真实；裁决模块负责校验意愿与上下文。")


if __name__ == "__main__":
    main()
