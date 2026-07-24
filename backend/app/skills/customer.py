from datetime import date
from decimal import Decimal
from typing import Any, Callable

from app.auth.context import AuthContext
from app.schemas.escalation import EscalationSummary
from app.schemas.skill import (
    Customer360Result, CustomerHealthResult, ExecutiveBriefingResult, HealthFactor,
)
from app.skills.base import SkillOutcome


class Customer360Skill:
    name = "customer_360"

    def __init__(self, gateway: Any, llm: Any = None):
        self.gateway = gateway
        self.llm = llm

    async def execute(self, user: AuthContext, customer_name: str) -> SkillOutcome:
        customer = await self.gateway.invoke(user, "customer.lookup", name_or_id=customer_name)
        contacts = await self.gateway.invoke(user, "contacts.lookup", customer_id=customer.id)
        products = await self.gateway.invoke(user, "products.lookup", customer_id=customer.id)
        subscriptions = await self.gateway.invoke(user, "subscription.lookup", customer_id=customer.id)
        issues = await self.gateway.invoke(user, "issues.open", customer_id=customer.id)
        result = Customer360Result(
            customer=customer, contacts=contacts, products=products, subscriptions=subscriptions,
            open_issues=issues, total_arr_usd=sum((item.arr_usd for item in subscriptions), Decimal("0")),
        )
        return SkillOutcome(
            result=result,
            citations=[f"customer:{customer.id}", *[f"issue:{item.id}" for item in issues]],
            tool_calls=["customer.lookup", "contacts.lookup", "products.lookup", "subscription.lookup", "issues.open"],
        )


class CustomerEscalationSummarySkill:
    name = "customer_escalation_summary"

    def __init__(self, gateway: Any, llm: Any = None):
        self.gateway = gateway
        self.llm = llm

    async def execute(self, user: AuthContext, customer_name: str) -> SkillOutcome:
        customer = await self.gateway.invoke(user, "customer.lookup", name_or_id=customer_name)
        issues = await self.gateway.invoke(user, "issues.open", customer_id=customer.id)
        subscriptions = await self.gateway.invoke(user, "subscription.lookup", customer_id=customer.id)
        products = await self.gateway.invoke(user, "customer_products.lookup", customer_id=customer.id)
        contacts = await self.gateway.invoke(user, "contacts.lookup", customer_id=customer.id)
        summaries = [await self.gateway.invoke(user, "issue.summary", issue_id=item.id) for item in issues]
        priorities = {item.priority for item in issues}
        churn = {item.churn_risk for item in subscriptions}
        risk = (
            "critical" if "critical" in priorities else
            "high" if "high" in priorities or "high" in churn else
            "medium" if issues or "medium" in churn else "low"
        )
        arr = sum((item.arr_usd for item in subscriptions), Decimal("0"))
        missing = []
        if not any(item.is_primary for item in contacts):
            missing.append("Primary customer contact")
        if not subscriptions:
            missing.append("Subscription and renewal data")
        if not products:
            missing.append("Product and SLA context")
        latest = "; ".join(item.latest_status for item in summaries[:2]) or "No active issue updates."
        executive_summary = (
            f"{customer.name} is a {customer.account_tier} account with ${arr:,.2f} ARR "
            f"and {len(issues)} active issue(s). Latest status: {latest}"
        )
        result = EscalationSummary(
            executive_summary=executive_summary,
            risk_level=risk,
            recommended_next_action=(
                "Notify the incident owner and schedule an executive customer call within 24 hours."
                if risk in {"critical", "high"} else "Continue standard account follow-up."
            ),
            missing_information=missing,
        )
        calls = ["customer.lookup", "issues.open", "subscription.lookup", "customer_products.lookup", "contacts.lookup"]
        calls.extend("issue.summary" for _ in summaries)
        return SkillOutcome(
            result=result,
            citations=[f"customer:{customer.id}", *[f"issue:{item.id}" for item in issues]],
            tool_calls=calls,
        )


class ExecutiveBriefingSkill:
    name = "executive_briefing"

    def __init__(self, gateway: Any, llm: Any = None):
        self.gateway = gateway
        self.llm = llm

    async def execute(self, user: AuthContext, customer_name: str) -> SkillOutcome:
        customer = await self.gateway.invoke(user, "customer.lookup", name_or_id=customer_name)
        issues = await self.gateway.invoke(user, "issues.open", customer_id=customer.id)
        contacts = await self.gateway.invoke(user, "contacts.lookup", customer_id=customer.id)
        subscriptions = await self.gateway.invoke(user, "subscription.lookup", customer_id=customer.id)
        summaries = [await self.gateway.invoke(user, "issue.summary", issue_id=item.id) for item in issues]
        talking_points = [f"Review issue #{item.id}: {item.title} ({item.status})." for item in issues]
        talking_points.extend(
            f"Confirm renewal plans for {item.renewal_date.isoformat()}." for item in subscriptions
        )
        risks = [f"{item.priority.title()} priority: {item.title}" for item in issues if item.priority in {"high", "critical"}]
        risks.extend(f"{item.churn_risk.title()} churn risk" for item in subscriptions if item.churn_risk != "low")
        result = ExecutiveBriefingResult(
            customer=customer,
            talking_points=talking_points or ["Confirm current priorities and desired outcomes."],
            risks=risks or ["No elevated risks in current records."],
            key_contacts=[item for item in contacts if item.is_primary] or contacts[:2],
            recommended_topics=[
                *[item.latest_status for item in summaries[:2]],
                "Confirm owners and dates for agreed follow-up actions.",
            ],
        )
        calls = ["customer.lookup", "issues.open", "contacts.lookup", "subscription.lookup"]
        calls.extend("issue.summary" for _ in summaries)
        return SkillOutcome(
            result=result,
            citations=[f"customer:{customer.id}", *[f"issue:{item.id}" for item in issues]],
            tool_calls=calls,
        )


class CustomerHealthCheckSkill:
    name = "customer_health_check"

    def __init__(self, gateway: Any, llm: Any = None, today: Callable[[], date] = date.today):
        self.gateway = gateway
        self.llm = llm
        self.today = today

    @staticmethod
    def classify(score: int) -> str:
        return "green" if score >= 90 else "amber" if score >= 70 else "red"

    async def execute(self, user: AuthContext, customer_name: str) -> SkillOutcome:
        customer = await self.gateway.invoke(user, "customer.lookup", name_or_id=customer_name)
        issues = await self.gateway.invoke(user, "issues.open", customer_id=customer.id)
        subscriptions = await self.gateway.invoke(user, "subscription.lookup", customer_id=customer.id)
        products = await self.gateway.invoke(user, "customer_products.lookup", customer_id=customer.id)
        contacts = await self.gateway.invoke(user, "contacts.lookup", customer_id=customer.id)
        factors: list[HealthFactor] = []
        churn = max((item.churn_risk for item in subscriptions), key={"low": 0, "medium": 1, "high": 2}.get, default="low")
        churn_penalty = {"low": 0, "medium": 15, "high": 30}[churn]
        if churn_penalty:
            factors.append(HealthFactor(factor="churn_risk", penalty=churn_penalty, detail=f"{churn.title()} churn risk"))
        if any((item.renewal_date - self.today()).days <= 30 for item in subscriptions):
            factors.append(HealthFactor(factor="renewal_within_30_days", penalty=20, detail="Renewal is due or overdue within 30 days"))
        if any(item.priority == "critical" for item in issues):
            factors.append(HealthFactor(factor="critical_issue", penalty=20, detail="At least one active critical issue"))
        if not any(item.is_primary for item in contacts):
            factors.append(HealthFactor(factor="missing_primary_contact", penalty=10, detail="No primary customer contact"))
        if not products:
            factors.append(HealthFactor(factor="missing_sla", penalty=10, detail="No customer-product SLA assignment"))
        if len(issues) >= 2:
            factors.append(HealthFactor(factor="multiple_open_issues", penalty=10, detail=f"{len(issues)} active issues"))
        score = max(0, min(100, 100 - sum(item.penalty for item in factors)))
        classification = self.classify(score)
        result = CustomerHealthResult(
            customer=customer, score=score, classification=classification, factors=factors,
            recommendation={
                "green": "Continue the standard success cadence.",
                "amber": "Schedule a customer success review and address the highest-impact factor.",
                "red": "Open an executive recovery plan and assign owners within 24 hours.",
            }[classification],
        )
        return SkillOutcome(
            result=result,
            citations=[f"customer:{customer.id}", *[f"issue:{item.id}" for item in issues]],
            tool_calls=["customer.lookup", "issues.open", "subscription.lookup", "customer_products.lookup", "contacts.lookup"],
        )
