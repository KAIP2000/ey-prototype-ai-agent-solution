from typing import Any

from app.auth.context import AuthContext
from app.schemas.skill import ApprovalSkillResult
from app.skills.base import SkillOutcome
from app.skills.customer import CustomerHealthCheckSkill


class CustomerOutreachApprovalSkill:
    name = "customer_outreach_approval"

    def __init__(self, gateway: Any, llm: Any = None):
        self.gateway = gateway
        self.llm = llm

    async def execute(self, user: AuthContext, customer_name: str, topic: str) -> SkillOutcome:
        customer = await self.gateway.invoke(user, "customer.lookup", name_or_id=customer_name)
        contacts = await self.gateway.invoke(user, "contacts.lookup", customer_id=customer.id)
        issues = await self.gateway.invoke(user, "issues.open", customer_id=customer.id)
        subscriptions = await self.gateway.invoke(user, "subscription.lookup", customer_id=customer.id)
        health = await CustomerHealthCheckSkill(self.gateway).execute(user, customer_name)
        primary = next((item for item in contacts if item.is_primary), contacts[0] if contacts else None)
        greeting = primary.name if primary else customer.name
        arr = sum(item.arr_usd for item in subscriptions)
        renewal = min((item.renewal_date for item in subscriptions), default=None)
        issue_lines = "\n".join(
            f"- #{item.id} {item.title} ({item.priority.title()}, {item.status.replace('_', ' ')})"
            for item in issues
        ) or "- No open support issues"
        recommendation = health.result.recommendation
        deterministic_body = (
            f"Dear {greeting},\n\n"
            f"We are reaching out regarding {topic}.\n\n"
            f"Current account summary:\n"
            f"- Current ARR: ${arr:,.2f}\n"
            f"- Renewal date: {renewal.isoformat() if renewal else 'Not available'}\n"
            f"- Customer health score: {health.result.score}/100 "
            f"({health.result.classification.title()})\n"
            f"- Open issues: {len(issues)}\n"
            f"{issue_lines}\n\n"
            f"Recommended next steps: {recommendation}\n\n"
            f"Regards,\nACME Operations"
        )
        payload = {
            "topic": topic,
            "to": primary.email if primary else None,
            "subject": f"{customer.name}: {topic}",
            "body": deterministic_body,
            "arr_usd": str(arr),
            "renewal_date": renewal.isoformat() if renewal else None,
            "open_issue_count": len(issues),
            "health_score": health.result.score,
            "health_classification": health.result.classification,
            "recommended_next_steps": recommendation,
        }
        approval = await self.gateway.invoke(
            user, "approval.create", kind="customer_outreach",
            customer_id=customer.id, payload=payload,
        )
        result = ApprovalSkillResult(approval=approval, summary="Customer outreach draft is awaiting human approval.")
        return SkillOutcome(
            result=result, citations=[f"customer:{customer.id}", *[f"issue:{item.id}" for item in issues]],
            tool_calls=[
                "customer.lookup", "contacts.lookup", "issues.open", "subscription.lookup",
                *health.tool_calls, "approval.create",
            ],
        )


class EscalationApprovalSkill:
    name = "escalation_approval"

    def __init__(self, gateway: Any, llm: Any = None):
        self.gateway = gateway
        self.llm = llm

    async def execute(self, user: AuthContext, customer_name: str) -> SkillOutcome:
        customer = await self.gateway.invoke(user, "customer.lookup", name_or_id=customer_name)
        issues = await self.gateway.invoke(user, "issues.open", customer_id=customer.id)
        subscriptions = await self.gateway.invoke(user, "subscription.lookup", customer_id=customer.id)
        summaries = [await self.gateway.invoke(user, "issue.summary", issue_id=item.id) for item in issues]
        priorities = {item.priority for item in issues}
        risk = "critical" if "critical" in priorities else "high" if "high" in priorities else "medium" if issues else "low"
        payload = {
            "risk_level": risk,
            "plan": [
                "Notify VP Support and the account owner.",
                "Schedule an executive customer call within 24 hours.",
                "Assign a dedicated technical owner to each critical or high-priority issue.",
            ] if risk in {"critical", "high"} else [
                "Continue the standard support cadence.",
                "Confirm ownership of outstanding actions.",
            ],
            "active_issue_ids": [item.id for item in issues],
            "arr_usd": str(sum(item.arr_usd for item in subscriptions)),
            "latest_updates": [item.latest_status for item in summaries],
        }
        approval = await self.gateway.invoke(
            user, "approval.create", kind="escalation", customer_id=customer.id, payload=payload,
        )
        result = ApprovalSkillResult(approval=approval, summary="Escalation plan is awaiting managerial approval.")
        calls = ["customer.lookup", "issues.open", "subscription.lookup"]
        calls.extend("issue.summary" for _ in summaries)
        calls.append("approval.create")
        return SkillOutcome(
            result=result, citations=[f"customer:{customer.id}", *[f"issue:{item.id}" for item in issues]],
            tool_calls=calls,
        )
