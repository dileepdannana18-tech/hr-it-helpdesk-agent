"""FastAPI server for the HR/IT Helpdesk Agent with REST APIs and Voice Web UI."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent import HelpdeskAgent
from db import HelpdeskDB

STATIC_DIR = Path(__file__).parent / "static"


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: str = Field(default="default", max_length=100)
    employee_id: str = Field(default="EMP-101", max_length=40)
    channel: str = Field(default="text", pattern="^(text|voice)$")


class CreateTicketRequest(BaseModel):
    domain: str = Field(..., pattern="^(HR|IT|hr|it)$")
    category: str = Field(default="General Support", max_length=80)
    priority: str = Field(default="Medium", pattern="^(Low|Medium|High|Urgent)$")
    summary: str = Field(..., min_length=3, max_length=140)
    details: str = Field(default="", max_length=2000)
    requester: str = Field(default="EMP-101", max_length=40)


class EscalateRequest(BaseModel):
    reason: str = Field(default="Requested escalation via UI", max_length=500)


def create_app(db_path: str | Path | None = None) -> FastAPI:
    app = FastAPI(
        title="HR/IT Helpdesk Agent",
        description="Voice-enabled HR & IT helpdesk agent with policy RAG, tool calling, guardrails, and SQLite ticketing.",
        version="1.0.0",
    )

    db = HelpdeskDB(db_path) if db_path is not None else HelpdeskDB()
    agent = HelpdeskAgent(db)
    app.state.db = db
    app.state.agent = agent

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "kb_articles": len(agent.kb),
            "open_tickets": len(db.list_tickets()),
        }

    @app.post("/api/chat")
    def chat(req: ChatRequest) -> dict[str, Any]:
        return agent.handle_message(
            message=req.message,
            session_id=req.session_id,
            employee_id=req.employee_id,
            channel=req.channel,
        )

    @app.get("/api/tickets")
    def list_tickets(
        domain: str | None = Query(default=None),
        status: str | None = Query(default=None),
    ) -> dict[str, Any]:
        items = db.list_tickets(domain=domain, status=status)
        return {"tickets": items, "count": len(items)}

    @app.post("/api/tickets", status_code=201)
    def create_ticket(req: CreateTicketRequest) -> dict[str, Any]:
        return db.create_ticket(
            domain=req.domain.upper(),
            category=req.category,
            priority=req.priority,
            summary=req.summary,
            details=req.details or req.summary,
            requester=req.requester,
        )

    @app.get("/api/tickets/{ticket_id}")
    def get_ticket(ticket_id: str) -> dict[str, Any]:
        ticket = db.get_ticket(ticket_id)
        if not ticket:
            raise HTTPException(status_code=404, detail=f"Ticket {ticket_id} not found")
        return ticket

    @app.post("/api/tickets/{ticket_id}/escalate")
    def escalate_ticket(ticket_id: str, req: EscalateRequest) -> dict[str, Any]:
        ticket = db.escalate_ticket(ticket_id, req.reason)
        if not ticket:
            raise HTTPException(status_code=404, detail=f"Ticket {ticket_id} not found")
        return ticket

    @app.get("/api/employees")
    def list_employees() -> dict[str, Any]:
        return {"employees": db.list_employees()}

    @app.get("/api/kb")
    def get_kb(domain: str | None = Query(default=None)) -> dict[str, Any]:
        docs = agent.kb
        if domain:
            docs = [d for d in docs if d["domain"].upper() == domain.upper()]
        return {"articles": docs, "count": len(docs)}

    @app.get("/api/history/{session_id}")
    def get_history(session_id: str) -> dict[str, Any]:
        return {"session_id": session_id, "messages": db.get_history(session_id, limit=30)}

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(str(STATIC_DIR / "index.html"))

    return app


app = create_app()
