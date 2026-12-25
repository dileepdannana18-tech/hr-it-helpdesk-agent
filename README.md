# HR/IT Helpdesk Agent (Voice + Tool Calling)

A self-contained, zero-API-key **HR & IT Helpdesk Agent** with:

- **Voice interface** using browser-native **Web Speech API** (`SpeechRecognition` for live mic input + `SpeechSynthesis` for spoken replies) plus a built-in **Voice Demo** button for quick playback testing.
- **Policy RAG retrieval** (TF-IDF + keyword phrase boosting) over 14 curated **HR** and **IT** policy/runbook documents with section citations and confidence scores.
- **SQLite ticketing & tool calling** (`search_knowledge_base`, `create_ticket`, `get_ticket_status`, `list_tickets`, `escalate_to_human`, `check_leave_balance`, `check_device_status`).
- **Multi-turn conversation memory** (e.g., ask about MFA reset → confirm `"yes, create it"` → opens an IT ticket in SQLite).
- **Safety guardrails**: prompt-injection blocking, SSN/card PII redaction before storage, and automatic human escalation on urgent security incidents (phishing) or low retrieval confidence.
- **Live Agent Trace sidebar**: inspects intent classification, domain, confidence bar, policy citations, and tool-call latency in real time.

## Architecture

```mermaid
flowchart LR
    U["Employee (Text or Voice UI)"] -->|"Web Speech API / REST"| API["FastAPI Server (app.py)"]
    API --> G["Safety Guardrails (PII Redaction & Prompt Injection)"]
    G --> R["Intent Router & Tool Calling (agent.py)"]
    R --> KB["TF-IDF Policy RAG (knowledge_base.json)"]
    R --> DB["SQLite Store (tickets, messages, mock HRIS/assets)"]
    R -->|"reply + voice_summary + trace"| U
```

## Quickstart

```bash
git clone https://github.com/dileepdannana18-tech/hr-it-helpdesk-agent.git
cd hr-it-helpdesk-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --reload --port 8000
```

Open **http://localhost:8000** in Chrome or Edge (for full Web Speech API microphone support).

## API Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Service status, KB count, and ticket count |
| `POST` | `/api/chat` | Send a `text` or `voice` turn and receive reply, `voice_summary`, citations, and tool trace |
| `GET` | `/api/tickets` | List tickets (optional `?domain=HR|IT&status=...`) |
| `POST` | `/api/tickets` | Create a ticket directly in SQLite |
| `GET` | `/api/tickets/{ticket_id}` | Fetch a single ticket |
| `POST` | `/api/tickets/{ticket_id}/escalate` | Escalate an existing ticket to High priority (4h SLA) |
| `GET` | `/api/employees` | List seeded mock HRIS/IT employee records |
| `GET` | `/api/kb` | Browse indexed HR & IT policy articles |

## Test Results

All **11/11** automated unit & API integration tests pass. See [TEST_RESULTS.md](TEST_RESULTS.md) for full output.

```bash
.venv/bin/pytest -v
# 11 passed, 1 warning in 1.79s
```

## 5-Minute Loom Walkthrough Script

1. **0:00–0:45 — Overview**: Show the repo structure, FastAPI backend, SQLite store, and dark-mode helpdesk UI.
2. **0:45–1:45 — Voice Exchange**: Toggle **Voice Reply: ON**, click the **Mic button** (or **Voice Demo**), ask *"My VPN keeps timing out when connecting"*, let the spoken reply play, and show the **Agent Trace** tab (`search_knowledge_base` + `IT Runbook §3.1` citation).
3. **1:45–3:00 — Multi-turn Tool Calling & Ticketing**: Ask *"I got a new phone and need an MFA reset"*, then reply *"yes, create it"* to show SQLite ticket creation. Open the **Tickets** tab to show the persisted ticket.
4. **3:00–4:00 — Guardrails & Escalation**: Click the **Guardrail test** chip (prompt-injection blocked) and **Phishing alert** or out-of-scope query (auto-escalated ticket).
5. **4:00–4:45 — Tests & Trade-offs**: Show `TEST_RESULTS.md` (`11 passed`) and mention the hardest part + next improvements below.

## Reflection (Hardest Part & Future Improvements)

**Hardest part:** Balancing deterministic intent routing and retrieval confidence so natural phrasing doesn't collide across tools. For example, during testing, `"Show my open HR tickets"` was initially misrouted as a ticket-creation request because of the word `"open"`, `"yes, create it"` missed our multi-turn confirmation check due to punctuation, and generic corporate terms like `"company"` pushed an out-of-scope query above the low-confidence threshold. Tightening routing boundaries, expanding stopwords, and verifying every edge case with pytest made the agent reliable without requiring an external LLM API key.

**What I'd improve with more time:**
1. Swap the TF-IDF retriever for **hybrid vector + BM25 search** (e.g., `pgvector` or Qdrant) paired with an **optional LLM router** for richer paraphrasing and entity extraction.
2. Upgrade the browser Web Speech API voice layer to a **full-duplex WebRTC pipeline** (Whisper/Deepgram STT + ElevenLabs/Cartesia TTS with barge-in support and lower latency).
3. Replace mock HRIS/asset tables with real **Workday/BambooHR, Jira/ServiceNow, and Okta/SSO** integrations with role-based auth and audit logging.
4. Add an **automated eval harness** (golden Q&A dataset measuring recall@k, routing accuracy, escalation precision, and hallucination rate in CI).
