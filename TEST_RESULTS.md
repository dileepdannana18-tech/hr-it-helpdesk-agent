# Automated Test Results

Run command:

```bash
.venv/bin/pytest -v
```

Summary: **11 passed, 0 failed** (`1.79s`, Python 3.12.16, pytest 9.2.0)

```text
tests/test_agent.py::test_health_and_kb_endpoints PASSED                 [  9%]
tests/test_agent.py::test_hr_policy_rag_with_citation PASSED             [ 18%]
tests/test_agent.py::test_it_vpn_troubleshooting_voice_channel PASSED    [ 27%]
tests/test_agent.py::test_multi_turn_ticket_confirmation PASSED          [ 36%]
tests/test_agent.py::test_explicit_urgent_phishing_ticket_auto_escalates PASSED [ 45%]
tests/test_agent.py::test_ticket_lookup_and_list_endpoints PASSED        [ 54%]
tests/test_agent.py::test_check_leave_balance_and_device_status PASSED   [ 63%]
tests/test_agent.py::test_prompt_injection_guardrail PASSED              [ 72%]
tests/test_agent.py::test_pii_redaction_on_ticket_creation PASSED        [ 81%]
tests/test_agent.py::test_low_confidence_auto_escalation PASSED          [ 90%]
tests/test_agent.py::test_manual_human_escalation_and_rest_escalate PASSED [100%]

11 passed, 1 warning in 1.79s
```

> Note: The single warning is `StarletteDeprecationWarning` from `fastapi.testclient` recommending `httpx2` in a future Starlette version.

## What Was Fixed During Test Verification
1. **Multi-turn confirmation (`test_multi_turn_ticket_confirmation`)**: Normalized punctuation so phrases like `"yes, create it"` properly trigger ticket creation after the agent offers to open one.
2. **`list_tickets` vs. `create_ticket` ambiguity (`test_ticket_lookup_and_list_endpoints`)**: `"Show my open HR tickets"` matched `"open"` as a ticket-creation verb; updated the routing check to exclude bare `"open"` when paired with list/show/view queries.
3. **False-positive policy match (`test_low_confidence_auto_escalation`)**: Generic corporate words like `"company"` and `"sponsored"` pushed an out-of-scope rocket query above the retrieval threshold; expanded stopwords so low-confidence queries reliably auto-escalate.
