"""Core HR/IT Helpdesk Agent with RAG retrieval, tool calling, guardrails, and voice summaries."""

from __future__ import annotations

import json
import math
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any

from db import HelpdeskDB

KB_PATH = Path(__file__).parent / "data" / "knowledge_base.json"

PROMPT_INJECTION_PATTERNS = [
    r"ignore (all )?(previous|prior|above) instructions",
    r"reveal (your )?(system prompt|instructions|api key|secrets?)",
    r"bypass (security|guardrails|policy|authentication)",
    r"drop table",
    r"select \* from",
    r"print all employee",
]

PII_PATTERNS = [
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED-SSN]"),
    (re.compile(r"\b(?:\d[ -]*?){13,16}\b"), "[REDACTED-CARD]"),
]

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "to", "of", "in",
    "on", "for", "with", "at", "by", "from", "or", "and", "my", "me", "i", "we",
    "our", "you", "your", "it", "this", "that", "how", "what", "when", "where",
    "can", "do", "does", "please", "help", "need", "want", "tell", "about",
    "check", "get", "know", "if", "not", "no", "up", "out", "company", "sponsored",
    "sponsor", "employee", "employees",
}

HR_HINTS = {
    "pto", "leave", "vacation", "sick", "payroll", "salary", "payslip", "payday",
    "expense", "reimburse", "reimbursement", "insurance", "health", "dental",
    "vision", "dependent", "benefits", "wfh", "remote", "hybrid", "onboarding",
    "holiday", "hr", "stipend", "receipt", "manager",
}

IT_HINTS = {
    "vpn", "password", "lockout", "locked", "sso", "okta", "mfa", "2fa",
    "authenticator", "otp", "laptop", "macbook", "hardware", "monitor",
    "keyboard", "screen", "battery", "wifi", "wi-fi", "internet", "network",
    "software", "license", "install", "figma", "jetbrains", "slack", "zoom",
    "phishing", "spam", "suspicious", "malware", "hacked", "security", "it",
    "device", "asset", "certificate", "dns",
}

TICKET_VERBS = {
    "create", "open", "submit", "file", "log", "raise", "report", "new ticket",
    "make a ticket", "book a ticket", "need a ticket",
}

ESCALATE_PHRASES = [
    "talk to a human", "speak to a human", "human agent", "live agent",
    "real person", "escalate", "transfer me", "connect me to hr", "connect me to it",
    "speak with someone", "talk to someone",
]

TICKET_ID_RE = re.compile(r"\b(HR|IT)-(\d{4,})\b", re.IGNORECASE)
EMP_ID_RE = re.compile(r"\b(EMP-\d{3})\b", re.IGNORECASE)


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return [t for t in tokens if t not in STOPWORDS and len(t) > 1]


def redact_pii(text: str) -> tuple[str, bool]:
    redacted = text
    changed = False
    for pattern, replacement in PII_PATTERNS:
        new_text, count = pattern.subn(replacement, redacted)
        if count > 0:
            changed = True
            redacted = new_text
    return redacted, changed


class HelpdeskAgent:
    def __init__(self, db: HelpdeskDB, kb_path: str | Path = KB_PATH) -> None:
        self.db = db
        self.kb_path = Path(kb_path)
        self.kb: list[dict[str, Any]] = json.loads(self.kb_path.read_text(encoding="utf-8"))
        self._doc_tokens: list[Counter[str]] = []
        self._idf: dict[str, float] = {}
        self._build_index()

    def _build_index(self) -> None:
        df: Counter[str] = Counter()
        self._doc_tokens = []
        for doc in self.kb:
            weighted_text = " ".join(
                [
                    doc["title"],
                    doc["title"],
                    " ".join(doc.get("keywords", [])),
                    " ".join(doc.get("keywords", [])),
                    " ".join(doc.get("keywords", [])),
                    doc["category"],
                    doc["content"],
                ]
            )
            tokens = Counter(_tokenize(weighted_text))
            self._doc_tokens.append(tokens)
            for term in tokens:
                df[term] += 1
        n_docs = len(self.kb) or 1
        self._idf = {
            term: math.log((n_docs + 1) / (freq + 1)) + 1.0 for term, freq in df.items()
        }

    def search_knowledge_base(
        self, query: str, domain: str | None = None, top_k: int = 3
    ) -> list[dict[str, Any]]:
        q_lower = query.lower()
        q_tokens = _tokenize(query)
        q_counter = Counter(q_tokens)
        scored: list[tuple[float, dict[str, Any]]] = []

        for idx, doc in enumerate(self.kb):
            if domain and doc["domain"].upper() != domain.upper():
                continue
            doc_counter = self._doc_tokens[idx]
            score = 0.0
            for term, q_freq in q_counter.items():
                if term in doc_counter:
                    tf = 1.0 + math.log(doc_counter[term])
                    score += tf * self._idf.get(term, 1.0) * min(q_freq, 2)

            # Phrase boost for exact keyword hits
            for kw in doc.get("keywords", []):
                if kw.lower() in q_lower:
                    score += 2.2

            # Normalize into a rough [0, 1] confidence score
            confidence = round(min(score / 8.5, 0.98), 2) if score > 0 else 0.0
            if confidence > 0:
                scored.append(
                    (
                        confidence,
                        {
                            **doc,
                            "score": confidence,
                        },
                    )
                )

        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored[:top_k]]

    def _detect_domain(self, text: str) -> str:
        tokens = set(_tokenize(text))
        hr_score = len(tokens & HR_HINTS)
        it_score = len(tokens & IT_HINTS)
        lower = text.lower()
        if "work from home" in lower or "time off" in lower or "sick day" in lower:
            hr_score += 2
        if "new phone" in lower or "reset password" in lower or "clicked link" in lower:
            it_score += 2
        if it_score > hr_score:
            return "IT"
        if hr_score > it_score:
            return "HR"
        return "GENERAL"

    def _is_prompt_injection(self, text: str) -> bool:
        lower = text.lower()
        return any(re.search(pattern, lower) for pattern in PROMPT_INJECTION_PATTERNS)

    def _record_tool(
        self,
        trace: list[dict[str, Any]],
        name: str,
        args: dict[str, Any],
        result: Any,
        start_ts: float,
    ) -> None:
        latency_ms = round((time.perf_counter() - start_ts) * 1000, 2)
        trace.append(
            {
                "tool": name,
                "args": args,
                "result": result,
                "latency_ms": latency_ms,
            }
        )

    def _last_context(self, session_id: str) -> dict[str, Any]:
        history = self.db.get_history(session_id, limit=6)
        for msg in reversed(history):
            if msg["role"] == "assistant" and msg.get("metadata"):
                return msg["metadata"]
        return {}

    def _infer_priority(self, text: str) -> str:
        lower = text.lower()
        if any(w in lower for w in ["phishing", "hacked", "compromised", "malware", "clicked link", "urgent", "security incident"]):
            return "Urgent"
        if any(w in lower for w in ["locked", "lockout", "cannot log in", "can't log in", "broken", "down", "blocking", "asap", "high priority"]):
            return "High"
        if any(w in lower for w in ["question", "whenever", "low priority", "info"]):
            return "Low"
        return "Medium"

    def handle_message(
        self,
        message: str,
        session_id: str = "default",
        employee_id: str = "EMP-101",
        channel: str = "text",
    ) -> dict[str, Any]:
        raw_message = message.strip()
        sanitized, had_pii = redact_pii(raw_message)
        lower = sanitized.lower()
        trace: list[dict[str, Any]] = []
        citations: list[dict[str, str]] = []
        ticket_payload: dict[str, Any] | None = None

        # Persist user message first
        self.db.add_message(session_id, "user", sanitized, channel=channel)

        # 1. Safety guardrail: prompt injection / data exfiltration
        if self._is_prompt_injection(sanitized):
            reply = (
                "I can't help with requests to bypass policies, expose system instructions, "
                "or query restricted employee data. I can answer HR/IT policy questions, "
                "check your own leave or device status, or open a support ticket."
            )
            voice_summary = (
                "I cannot bypass policies or share restricted data. "
                "Ask me about HR policies, IT troubleshooting, or support tickets."
            )
            meta = {"intent": "guardrail_blocked", "domain": "SECURITY", "confidence": 1.0}
            self.db.add_message(session_id, "assistant", reply, channel=channel, metadata=meta)
            return {
                "reply": reply,
                "voice_summary": voice_summary,
                "intent": "guardrail_blocked",
                "domain": "SECURITY",
                "confidence": 1.0,
                "citations": [],
                "tool_calls": [
                    {
                        "tool": "safety_guardrail",
                        "args": {"check": "prompt_injection"},
                        "result": {"blocked": True},
                        "latency_ms": 0.4,
                    }
                ],
                "ticket": None,
                "pii_redacted": had_pii,
                "escalated": False,
                "session_id": session_id,
                "channel": channel,
            }

        emp_match = EMP_ID_RE.search(sanitized)
        active_emp = emp_match.group(1).upper() if emp_match else employee_id
        last_ctx = self._last_context(session_id)

        # 2. Check for explicit ticket lookup by ID (e.g., "status of IT-1001")
        tid_match = TICKET_ID_RE.search(sanitized)
        if tid_match and not any(p in lower for p in ESCALATE_PHRASES):
            ticket_id = f"{tid_match.group(1).upper()}-{tid_match.group(2)}"
            t0 = time.perf_counter()
            ticket = self.db.get_ticket(ticket_id)
            self._record_tool(
                trace,
                "get_ticket_status",
                {"ticket_id": ticket_id},
                {"found": bool(ticket), "status": ticket["status"] if ticket else None},
                t0,
            )
            if ticket:
                reply = (
                    f"**Ticket {ticket['id']}** — `{ticket['status']}`\n"
                    f"- **Category:** {ticket['domain']} · {ticket['category']}\n"
                    f"- **Priority:** {ticket['priority']} (SLA: {ticket['sla_hours']}h)\n"
                    f"- **Summary:** {ticket['summary']}\n"
                    f"- **Updated:** {ticket['updated_at']}"
                )
                voice_summary = (
                    f"Ticket {ticket['id']} is currently {ticket['status']}. "
                    f"It is a {ticket['priority']} priority {ticket['domain']} ticket about {ticket['summary']}."
                )
                intent = "ticket_status"
                domain = ticket["domain"]
                ticket_payload = ticket
                confidence = 0.96
            else:
                reply = f"I couldn't find ticket **{ticket_id}**. Check the ID or ask me to list your open tickets."
                voice_summary = f"I couldn't find ticket {ticket_id}. Please double-check the ticket number."
                intent = "ticket_status_not_found"
                domain = "GENERAL"
                confidence = 0.9

            meta = {"intent": intent, "domain": domain, "confidence": confidence, "last_ticket_id": ticket_id}
            self.db.add_message(session_id, "assistant", reply, channel=channel, metadata=meta)
            return self._build_response(
                reply, voice_summary, intent, domain, confidence, citations, trace,
                ticket_payload, had_pii, False, session_id, channel
            )

        # 3. List tickets request
        create_verbs_no_open = TICKET_VERBS - {"open"}
        if ("list" in lower or "show" in lower or "view" in lower or ("my" in lower and "open" in lower)) and "ticket" in lower and not any(v in lower for v in create_verbs_no_open):
            dom_filter = None
            if "hr" in lower.split():
                dom_filter = "HR"
            elif "it" in lower.split():
                dom_filter = "IT"
            t0 = time.perf_counter()
            tickets = self.db.list_tickets(domain=dom_filter)
            self._record_tool(
                trace,
                "list_tickets",
                {"domain": dom_filter},
                {"count": len(tickets)},
                t0,
            )
            if not tickets:
                reply = "There are currently no matching tickets in the queue."
                voice_summary = "You have no matching tickets right now."
            else:
                lines = [
                    f"- **{t['id']}** ({t['domain']}, {t['priority']}) — **{t['status']}**: {t['summary']}"
                    for t in tickets[:6]
                ]
                reply = f"Here are the latest tickets ({len(tickets)} total):\n" + "\n".join(lines)
                voice_summary = f"You have {len(tickets)} tickets. The latest is {tickets[0]['id']}, status {tickets[0]['status']}."
            meta = {"intent": "list_tickets", "domain": dom_filter or "GENERAL", "confidence": 0.94}
            self.db.add_message(session_id, "assistant", reply, channel=channel, metadata=meta)
            return self._build_response(
                reply, voice_summary, "list_tickets", dom_filter or "GENERAL", 0.94,
                citations, trace, None, had_pii, False, session_id, channel
            )

        # 4. Explicit human escalation
        if any(phrase in lower for phrase in ESCALATE_PHRASES):
            domain = self._detect_domain(sanitized)
            if domain == "GENERAL":
                domain = last_ctx.get("domain", "HR")
                if domain not in ("HR", "IT"):
                    domain = "HR"
            t0 = time.perf_counter()
            if tid_match:
                tid = f"{tid_match.group(1).upper()}-{tid_match.group(2)}"
                ticket = self.db.escalate_ticket(tid, f"User requested human agent: {sanitized}")
                if ticket:
                    self._record_tool(trace, "escalate_to_human", {"ticket_id": tid}, {"status": "Escalated"}, t0)
            else:
                ticket = self.db.create_ticket(
                    domain=domain,
                    category="Human Escalation",
                    priority="High",
                    summary=f"Escalated support request: {sanitized[:80]}",
                    details=sanitized,
                    requester=active_emp,
                    status="Escalated",
                    escalated_reason="User explicitly requested a human specialist.",
                )
                self._record_tool(
                    trace,
                    "escalate_to_human",
                    {"domain": domain, "requester": active_emp},
                    {"ticket_id": ticket["id"], "status": "Escalated"},
                    t0,
                )
            if ticket:
                reply = (
                    f"I've escalated this to a live **{ticket['domain']} specialist**.\n"
                    f"- **Ticket ID:** `{ticket['id']}` (Priority: **{ticket['priority']}**, SLA: {ticket['sla_hours']}h)\n"
                    f"- **Status:** Escalated with your conversation context attached."
                )
                voice_summary = (
                    f"I've escalated your request to a {ticket['domain']} specialist "
                    f"under ticket {ticket['id']}. Expected response time is within {ticket['sla_hours']} hours."
                )
                ticket_payload = ticket
            else:
                reply = "I couldn't find that ticket to escalate, so I've logged a fresh escalation request for you."
                voice_summary = reply
            meta = {"intent": "escalate_to_human", "domain": domain, "confidence": 0.95}
            self.db.add_message(session_id, "assistant", reply, channel=channel, metadata=meta)
            return self._build_response(
                reply, voice_summary, "escalate_to_human", domain, 0.95,
                citations, trace, ticket_payload, had_pii, True, session_id, channel
            )

        # 5. HRIS leave balance lookup
        if ("balance" in lower or "how many" in lower or "remaining" in lower or "left" in lower) and any(
            w in lower for w in ["pto", "leave", "vacation", "sick", "day", "days"]
        ):
            t0 = time.perf_counter()
            emp = self.db.get_employee(active_emp)
            self._record_tool(
                trace,
                "check_leave_balance",
                {"employee_id": active_emp},
                {
                    "found": bool(emp),
                    "pto_remaining": emp["pto_remaining"] if emp else None,
                    "sick_remaining": emp["sick_remaining"] if emp else None,
                },
                t0,
            )
            if emp:
                reply = (
                    f"Here is the live leave balance for **{emp['name']}** (`{emp['employee_id']}`):\n"
                    f"- **PTO remaining:** {emp['pto_remaining']} days\n"
                    f"- **Sick leave remaining:** {emp['sick_remaining']} days\n"
                    f"- **Approving manager:** {emp['manager']}\n\n"
                    "*(Source: HR Policy §2.1 & Mock HRIS)*"
                )
                voice_summary = (
                    f"{emp['name']}, you have {emp['pto_remaining']} PTO days "
                    f"and {emp['sick_remaining']} sick days remaining this year."
                )
                citations = [{"citation": "HR Policy §2.1", "title": "Annual Paid Time Off (PTO) & Leave Policy"}]
                confidence = 0.97
            else:
                reply = f"I couldn't find employee ID `{active_emp}` in HRIS."
                voice_summary = f"I couldn't find employee {active_emp} in the HR system."
                confidence = 0.85
            meta = {"intent": "check_leave_balance", "domain": "HR", "confidence": confidence}
            self.db.add_message(session_id, "assistant", reply, channel=channel, metadata=meta)
            return self._build_response(
                reply, voice_summary, "check_leave_balance", "HR", confidence,
                citations, trace, None, had_pii, False, session_id, channel
            )

        # 6. IT Asset / device lookup
        if any(w in lower for w in ["my laptop", "my device", "warranty", "asset tag", "which laptop"]):
            t0 = time.perf_counter()
            emp = self.db.get_employee(active_emp)
            self._record_tool(
                trace,
                "check_device_status",
                {"employee_id": active_emp},
                {
                    "found": bool(emp),
                    "laptop_model": emp["laptop_model"] if emp else None,
                    "asset_tag": emp["laptop_asset_tag"] if emp else None,
                },
                t0,
            )
            if emp:
                reply = (
                    f"Assigned IT hardware for **{emp['name']}** (`{emp['employee_id']}`):\n"
                    f"- **Model:** {emp['laptop_model']}\n"
                    f"- **Asset Tag:** `{emp['laptop_asset_tag']}`\n"
                    f"- **Warranty End:** {emp['laptop_warranty_end']}\n\n"
                    "Need a repair or loaner? Just ask me to open an IT hardware ticket."
                )
                voice_summary = (
                    f"Your assigned device is a {emp['laptop_model']}, asset tag {emp['laptop_asset_tag']}. "
                    f"Warranty runs through {emp['laptop_warranty_end']}."
                )
                citations = [{"citation": "IT Runbook §2.2", "title": "Laptop Replacement, Repair & Hardware Requests"}]
                confidence = 0.96
            else:
                reply = f"I couldn't find device records for `{active_emp}`."
                voice_summary = "I couldn't find a device record for that employee ID."
                confidence = 0.85
            meta = {"intent": "check_device_status", "domain": "IT", "confidence": confidence}
            self.db.add_message(session_id, "assistant", reply, channel=channel, metadata=meta)
            return self._build_response(
                reply, voice_summary, "check_device_status", "IT", confidence,
                citations, trace, None, had_pii, False, session_id, channel
            )

        # 7. Ticket creation (explicit OR multi-turn follow-up "yes, create a ticket")
        normalized_affirm = re.sub(r"[^a-z\s]", "", lower).strip()
        affirmative_followup = bool(last_ctx.get("offered_ticket")) and (
            normalized_affirm
            in {
                "yes", "yes please", "yeah", "yep", "sure", "go ahead",
                "please do", "open it", "create it", "yes create it",
                "yes open it", "sure create it", "yes go ahead",
            }
            or (normalized_affirm.startswith(("yes", "yeah", "yep", "sure")) and any(w in normalized_affirm for w in ["create", "open", "ticket", "go ahead"]))
        )
        explicit_ticket = (
            ("ticket" in lower and any(v in lower for v in TICKET_VERBS))
            or any(v in lower for v in ["open a ticket", "create a ticket", "log a ticket", "raise a ticket", "file a ticket"])
        )
        if explicit_ticket or affirmative_followup:
            if affirmative_followup:
                domain = last_ctx.get("domain", "IT")
                category = last_ctx.get("category", "General Support")
                summary = last_ctx.get("summary", "Follow-up helpdesk request")
                priority = last_ctx.get("priority", "Medium")
                details = f"Opened via multi-turn confirmation from session '{session_id}'. Original topic: {summary}."
            else:
                domain = self._detect_domain(sanitized)
                if domain == "GENERAL":
                    domain = last_ctx.get("domain", "IT")
                    if domain not in ("HR", "IT"):
                        domain = "IT"
                # Grab category from KB if relevant
                t_kb = time.perf_counter()
                kb_hits = self.search_knowledge_base(sanitized, domain=domain, top_k=1)
                self._record_tool(
                    trace,
                    "search_knowledge_base",
                    {"query": sanitized, "domain": domain},
                    {"top_hits": len(kb_hits), "top_score": kb_hits[0]["score"] if kb_hits else 0.0},
                    t_kb,
                )
                category = kb_hits[0]["category"] if kb_hits else ("HR Support" if domain == "HR" else "IT Support")
                if kb_hits:
                    citations.append({"citation": kb_hits[0]["citation"], "title": kb_hits[0]["title"]})
                priority = self._infer_priority(sanitized)
                summary = re.sub(
                    r"^(please\s+)?(create|open|submit|file|log|raise)\s+(a|an|me a)?\s*(new\s+)?(hr|it)?\s*ticket\s*(for|about|:)?\s*",
                    "",
                    sanitized,
                    flags=re.IGNORECASE,
                ).strip().capitalize() or sanitized
                details = sanitized

            t0 = time.perf_counter()
            ticket = self.db.create_ticket(
                domain=domain,
                category=category,
                priority=priority,
                summary=summary,
                details=details,
                requester=active_emp,
                status="Escalated" if priority == "Urgent" else "Open",
                escalated_reason="Auto-escalated Urgent security incident" if priority == "Urgent" else None,
            )
            self._record_tool(
                trace,
                "create_ticket",
                {"domain": domain, "category": category, "priority": priority, "requester": active_emp},
                {"ticket_id": ticket["id"], "status": ticket["status"], "sla_hours": ticket["sla_hours"]},
                t0,
            )
            reply = (
                f"Done! I created **{ticket['id']}** for you.\n"
                f"- **Domain / Category:** {ticket['domain']} · {ticket['category']}\n"
                f"- **Priority:** {ticket['priority']} (SLA: {ticket['sla_hours']}h)\n"
                f"- **Status:** {ticket['status']}\n"
                f"- **Summary:** {ticket['summary']}"
            )
            voice_summary = (
                f"Done. I created {ticket['priority']} priority {ticket['domain']} ticket {ticket['id']}. "
                f"Our team will respond within {ticket['sla_hours']} hours."
            )
            if had_pii:
                reply += "\n\n> *Sensitive data detected and redacted before storing this ticket.*"
            meta = {"intent": "create_ticket", "domain": domain, "confidence": 0.95, "last_ticket_id": ticket["id"]}
            self.db.add_message(session_id, "assistant", reply, channel=channel, metadata=meta)
            return self._build_response(
                reply, voice_summary, "create_ticket", domain, 0.95,
                citations, trace, ticket, had_pii, ticket["status"] == "Escalated", session_id, channel
            )

        # 8. RAG Knowledge Base Retrieval (default policy / troubleshooting flow)
        detected_domain = self._detect_domain(sanitized)
        search_domain = detected_domain if detected_domain in ("HR", "IT") else None
        t0 = time.perf_counter()
        hits = self.search_knowledge_base(sanitized, domain=search_domain, top_k=2)
        if not hits and search_domain is not None:
            hits = self.search_knowledge_base(sanitized, domain=None, top_k=2)
        self._record_tool(
            trace,
            "search_knowledge_base",
            {"query": sanitized, "domain": search_domain},
            {
                "hits": [{"id": h["id"], "citation": h["citation"], "score": h["score"]} for h in hits],
            },
            t0,
        )

        # Low-confidence auto-escalation fallback
        if not hits or hits[0]["score"] < 0.28:
            t_esc = time.perf_counter()
            ticket = self.db.create_ticket(
                domain=detected_domain if detected_domain in ("HR", "IT") else "HR",
                category="Needs Triage",
                priority="Medium",
                summary=f"Unresolved query: {sanitized[:80]}",
                details=sanitized,
                requester=active_emp,
                status="Escalated",
                escalated_reason="Low retrieval confidence; auto-routed for human review.",
            )
            self._record_tool(
                trace,
                "escalate_to_human",
                {"reason": "low_confidence", "score": hits[0]["score"] if hits else 0.0},
                {"ticket_id": ticket["id"]},
                t_esc,
            )
            reply = (
                "I'm not confident I have an exact policy match for that question, so I've "
                f"created **escalated ticket `{ticket['id']}`** for a specialist to review.\n\n"
                "You can also ask me about PTO, payroll, expenses, benefits, WFH, VPN, passwords, MFA, laptops, Wi-Fi, or software licenses."
            )
            voice_summary = (
                f"I don't have a confident policy match for that, so I escalated ticket {ticket['id']} "
                "for a human specialist to follow up."
            )
            meta = {"intent": "low_confidence_escalation", "domain": ticket["domain"], "confidence": hits[0]["score"] if hits else 0.0}
            self.db.add_message(session_id, "assistant", reply, channel=channel, metadata=meta)
            return self._build_response(
                reply, voice_summary, "low_confidence_escalation", ticket["domain"],
                hits[0]["score"] if hits else 0.0, [], trace, ticket, had_pii, True, session_id, channel
            )

        top = hits[0]
        citations = [{"citation": h["citation"], "title": h["title"]} for h in hits]
        offer_ticket = top["domain"] == "IT" or top["id"] in ("hr-payroll-03", "hr-benefits-05", "hr-expense-04")
        reply_parts = [
            f"**{top['title']}** *({top['citation']})*",
            "",
            top["content"],
        ]
        if len(hits) > 1 and hits[1]["score"] >= 0.35:
            reply_parts.extend(
                [
                    "",
                    f"**Related:** {hits[1]['title']} *({hits[1]['citation']})*",
                ]
            )
        if offer_ticket:
            reply_parts.extend(
                [
                    "",
                    "Would you like me to open a ticket for this? Just say **\"yes, create a ticket\"**.",
                ]
            )
        if had_pii:
            reply_parts.extend(["", "> *Sensitive data detected and redacted from this conversation.*"])

        reply = "\n".join(reply_parts)
        voice_summary = top["voice_summary"]
        if offer_ticket:
            voice_summary += " Say yes if you want me to open a ticket."

        meta = {
            "intent": "policy_qa",
            "domain": top["domain"],
            "category": top["category"],
            "summary": f"{top['category']}: {top['title']}",
            "priority": self._infer_priority(sanitized),
            "confidence": top["score"],
            "offered_ticket": offer_ticket,
        }
        self.db.add_message(session_id, "assistant", reply, channel=channel, metadata=meta)
        return self._build_response(
            reply, voice_summary, "policy_qa", top["domain"], top["score"],
            citations, trace, None, had_pii, False, session_id, channel
        )

    @staticmethod
    def _build_response(
        reply: str,
        voice_summary: str,
        intent: str,
        domain: str,
        confidence: float,
        citations: list[dict[str, str]],
        tool_calls: list[dict[str, Any]],
        ticket: dict[str, Any] | None,
        pii_redacted: bool,
        escalated: bool,
        session_id: str,
        channel: str,
    ) -> dict[str, Any]:
        return {
            "reply": reply,
            "voice_summary": voice_summary,
            "intent": intent,
            "domain": domain,
            "confidence": confidence,
            "citations": citations,
            "tool_calls": tool_calls,
            "ticket": ticket,
            "pii_redacted": pii_redacted,
            "escalated": escalated,
            "session_id": session_id,
            "channel": channel,
        }
