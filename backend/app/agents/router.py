"""Pure, side-effect-free routing for isolated evaluation and runtime use."""

import re
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.dev_config import RuntimeConfiguration


class RouterDecision(BaseModel):
    skill_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    selected_tools: list[str] = Field(default_factory=list)
    reason: str = ""


class SkillRouter:
    PRECEDENCE = (
        "issue_update", "next_action_create", "customer_outreach_approval",
        "escalation_approval", "issue_triage", "customer_360",
        "executive_briefing", "customer_health_check",
        "customer_escalation_summary",
    )

    def __init__(self, configuration: RuntimeConfiguration | None = None):
        self.configuration = configuration

    def route(
        self, message: str, customer_context: str | None = None,
        previous_customer: str | None = None,
    ) -> RouterDecision:
        text = message.lower()
        intent: str | None = None
        if self.configuration is not None:
            ordered_names = [
                *[name for name in self.PRECEDENCE if name in self.configuration.skills],
                *[name for name in self.configuration.skills if name not in self.PRECEDENCE],
            ]
            for name in ordered_names:
                skill = self.configuration.skills[name]
                if skill.enabled and any(
                    re.search(pattern, text, re.IGNORECASE)
                    for pattern in skill.trigger_patterns
                ):
                    intent = name
                    break
        else:
            intent = self._default_intent(text)

        if intent in {"issue_triage", "issue_update", "next_action_create"}:
            issue = self._issue_match(message)
            if issue is None:
                return RouterDecision(
                    skill_name=intent, reason="missing_issue_id",
                )
            issue_id = int(issue.group(1))
            if intent == "issue_update":
                status = self.issue_status(message)
                update_text = self.issue_update_text(message)
                arguments: dict[str, Any] = {"issue_id": issue_id}
                if status:
                    arguments["status"] = status
                if update_text:
                    arguments["update_text"] = update_text
                return RouterDecision(
                    skill_name=intent,
                    arguments=arguments,
                    reason=(
                        "missing_issue_status" if not status
                        else "missing_update_text" if not update_text
                        else "matched_skill"
                    ),
                )
            if intent == "next_action_create":
                recommendation = self.next_action_recommendation(message, issue)
                return RouterDecision(
                    skill_name=intent,
                    arguments={
                        "issue_id": issue_id,
                        **({"recommendation": recommendation} if recommendation else {}),
                    },
                    reason=(
                        "matched_skill" if recommendation else "missing_recommendation"
                    ),
                )
            return RouterDecision(
                skill_name=intent, arguments={"issue_id": issue_id},
                reason="matched_skill",
            )

        customer = customer_context or self.customer_from_message(message) or previous_customer
        if intent is None:
            return RouterDecision(
                arguments={"customer_name": customer} if customer else {},
                reason="fallback_open_issues" if customer else "no_match",
            )
        if not customer:
            return RouterDecision(skill_name=intent, reason="missing_customer")
        arguments: dict[str, Any] = {"customer_name": customer}
        if intent == "customer_outreach_approval":
            arguments["topic"] = self.outreach_topic(message)
        return RouterDecision(
            skill_name=intent, arguments=arguments, reason="matched_skill",
        )

    @staticmethod
    def _default_intent(text: str) -> str | None:
        if re.search(
            r"\b(?:update|change|set|mark|resolve|close|reopen)\b.{0,80}\b(?:issue|case)\b",
            text,
        ):
            return "issue_update"
        if (
            re.search(r"\b(?:create|add|record)\b.{0,80}\bnext action\b", text)
            or re.search(r"\bnext action\b.{0,80}\b(?:create|add|record)\b", text)
        ):
            return "next_action_create"
        if re.search(r"\b(outreach|draft email|customer email)\b", text):
            return "customer_outreach_approval"
        if "escalat" in text and (
            re.search(r"\b(approval|approve|plan)\b", text)
            or re.search(r"\b(determine|decide)\s+whether\b", text)
            or re.search(r"\bshould\b.+\bescalat", text)
        ):
            return "escalation_approval"
        if re.search(r"\b(triage|issue history|case history)\b", text):
            return "issue_triage"
        if re.search(r"\b(customer 360|360 view|full profile|customer profile)\b", text):
            return "customer_360"
        if re.search(
            r"\b(executive brief|meeting brief|briefing|talking points|check-in)\b", text,
        ):
            return "executive_briefing"
        if re.search(r"\b(health score|health check|account health|customer health)\b", text):
            return "customer_health_check"
        if "escalat" in text:
            return "customer_escalation_summary"
        return None

    @staticmethod
    def customer_from_message(message: str) -> str | None:
        found = re.search(r"\bclient\s+[a-z0-9][\w-]*\b", message, re.IGNORECASE)
        return found.group(0).title() if found else None

    @staticmethod
    def outreach_topic(message: str) -> str:
        found = re.search(
            r"\b(?:about|regarding|topic[:\s]+)\s+(.+?)"
            r"(?:(?:\.\s+|\s+)(?:include|add|cover|submit|send)\b|\s+for\s+client\b|$)",
            message, re.IGNORECASE,
        )
        return found.group(1).strip(" .") if found else "current account status"

    @staticmethod
    def _issue_match(message: str) -> re.Match[str] | None:
        return re.search(
            r"\b(?:issue|case)\s*#?\s*(\d+)\b", message, re.IGNORECASE,
        )

    @staticmethod
    def issue_status(message: str) -> str | None:
        found = re.search(
            r"\b(?:to|as|status(?:\s+to)?)\s+"
            r"(open|in[\s_-]*progress|resolved|closed)\b",
            message,
            re.IGNORECASE,
        )
        if found:
            return found.group(1).lower().replace("-", "_").replace(" ", "_")
        text = message.lower()
        if re.search(r"\breopen\b", text):
            return "open"
        if re.search(r"\bresolve\b", text):
            return "resolved"
        if re.search(r"\bclose\b", text):
            return "closed"
        return None

    @staticmethod
    def issue_update_text(message: str) -> str | None:
        found = re.search(
            r"\b(?:with\s+)?(?:note|comment|update text)\s*[:=-]?\s*[\"']?"
            r"(.+?)[\"']?\s*$",
            message,
            re.IGNORECASE,
        )
        return found.group(1).strip(" \"'.") if found else None

    @staticmethod
    def next_action_recommendation(
        message: str, issue: re.Match[str],
    ) -> str | None:
        remainder = message[issue.end():].strip()
        remainder = re.sub(
            r"^(?:with\s+)?(?:recommendation|action)?\s*[:=-]\s*",
            "",
            remainder,
            flags=re.IGNORECASE,
        ).strip()
        return remainder.strip(" \"'.") or None
