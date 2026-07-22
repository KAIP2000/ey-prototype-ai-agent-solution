from app.schemas.customer import Customer
from app.schemas.escalation import EscalationSummary
from app.schemas.issue import Issue, IssueSummary


def build_escalation_summary(customer: Customer, issues: list[Issue], summaries: list[IssueSummary]) -> EscalationSummary:
    priorities = {issue.priority for issue in issues}
    risk = "critical" if "critical" in priorities else "high" if "high" in priorities else "medium" if issues else "low"
    latest_updates = "; ".join(summary.latest_status for summary in summaries[:2]) or "No recent issue updates."
    missing = ["Customer impact count"] if risk in {"critical", "high"} else []
    return EscalationSummary(
        executive_summary=f"{customer.name} has {len(issues)} active issue(s). Latest status: {latest_updates}",
        risk_level=risk,
        recommended_next_action="Assign an incident owner and confirm customer impact." if risk in {"critical", "high"} else "Continue standard follow-up.",
        missing_information=missing,
    )
