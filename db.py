"""SQLite persistence layer for tickets, conversation history, and mock HRIS/IT data."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = Path(__file__).parent / "data" / "helpdesk.db"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class HelpdeskDB:
    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self.init_schema()
        self.seed_mock_data()

    def init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                id TEXT PRIMARY KEY,
                domain TEXT NOT NULL,
                category TEXT NOT NULL,
                priority TEXT NOT NULL,
                status TEXT NOT NULL,
                summary TEXT NOT NULL,
                details TEXT NOT NULL,
                requester TEXT NOT NULL,
                sla_hours INTEGER NOT NULL,
                escalated_reason TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                channel TEXT NOT NULL DEFAULT 'text',
                metadata_json TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS employees (
                employee_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                department TEXT NOT NULL,
                manager TEXT NOT NULL,
                pto_remaining INTEGER NOT NULL,
                sick_remaining INTEGER NOT NULL,
                laptop_model TEXT NOT NULL,
                laptop_asset_tag TEXT NOT NULL,
                laptop_warranty_end TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def seed_mock_data(self) -> None:
        cur = self._conn.cursor()
        cur.execute("SELECT COUNT(*) FROM employees")
        if cur.fetchone()[0] == 0:
            employees = [
                (
                    "EMP-101",
                    "Dileep Dannana",
                    "dileep@company.local",
                    "Engineering",
                    "Ananya Rao",
                    14,
                    8,
                    "MacBook Pro 14\" (M3 Pro)",
                    "ASSET-MBP-4412",
                    "2028-04-15",
                ),
                (
                    "EMP-102",
                    "Priya Sharma",
                    "priya@company.local",
                    "Product",
                    "Marcus Chen",
                    9,
                    10,
                    "MacBook Air 13\" (M2)",
                    "ASSET-MBA-3109",
                    "2026-11-30",
                ),
                (
                    "EMP-103",
                    "Rohan Verma",
                    "rohan@company.local",
                    "Design",
                    "Sarah Kim",
                    17,
                    7,
                    "Dell XPS 15 (9530)",
                    "ASSET-DEL-2084",
                    "2027-08-20",
                ),
            ]
            cur.executemany(
                """
                INSERT INTO employees (
                    employee_id, name, email, department, manager,
                    pto_remaining, sick_remaining,
                    laptop_model, laptop_asset_tag, laptop_warranty_end
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                employees,
            )

        cur.execute("SELECT COUNT(*) FROM tickets")
        if cur.fetchone()[0] == 0:
            now = utc_now()
            seed_tickets = [
                (
                    "IT-1001",
                    "IT",
                    "Hardware",
                    "Medium",
                    "In Progress",
                    "External monitor dock flickering",
                    "USB-C dock drops HDMI signal twice a day on Desk 4B.",
                    "EMP-101",
                    16,
                    None,
                    now,
                    now,
                ),
                (
                    "HR-1002",
                    "HR",
                    "Benefits",
                    "Low",
                    "Resolved",
                    "Confirm dental plan ID card",
                    "Employee requested digital dental card copy for dependent.",
                    "EMP-102",
                    24,
                    None,
                    now,
                    now,
                ),
            ]
            cur.executemany(
                """
                INSERT INTO tickets (
                    id, domain, category, priority, status, summary, details,
                    requester, sla_hours, escalated_reason, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                seed_tickets,
            )
        self._conn.commit()

    def _next_ticket_id(self, domain: str) -> str:
        prefix = "HR" if domain.upper() == "HR" else "IT"
        cur = self._conn.cursor()
        cur.execute("SELECT id FROM tickets")
        max_num = 1002
        for row in cur.fetchall():
            tid = row["id"]
            parts = tid.split("-")
            if len(parts) == 2 and parts[1].isdigit():
                max_num = max(max_num, int(parts[1]))
        return f"{prefix}-{max_num + 1}"

    def create_ticket(
        self,
        domain: str,
        category: str,
        priority: str,
        summary: str,
        details: str,
        requester: str = "EMP-101",
        status: str = "Open",
        escalated_reason: str | None = None,
    ) -> dict[str, Any]:
        sla_map = {"Urgent": 1, "High": 4, "Medium": 16, "Low": 24}
        sla_hours = sla_map.get(priority, 16)
        ticket_id = self._next_ticket_id(domain)
        now = utc_now()
        self._conn.execute(
            """
            INSERT INTO tickets (
                id, domain, category, priority, status, summary, details,
                requester, sla_hours, escalated_reason, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ticket_id,
                domain.upper(),
                category,
                priority,
                status,
                summary[:140],
                details,
                requester,
                sla_hours,
                escalated_reason,
                now,
                now,
            ),
        )
        self._conn.commit()
        return self.get_ticket(ticket_id) or {}

    def get_ticket(self, ticket_id: str) -> dict[str, Any] | None:
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM tickets WHERE UPPER(id) = UPPER(?)", (ticket_id.strip(),))
        row = cur.fetchone()
        return dict(row) if row else None

    def list_tickets(self, domain: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM tickets WHERE 1=1"
        params: list[Any] = []
        if domain:
            query += " AND UPPER(domain) = UPPER(?)"
            params.append(domain)
        if status:
            query += " AND UPPER(status) = UPPER(?)"
            params.append(status)
        query += " ORDER BY created_at DESC, id DESC"
        cur = self._conn.cursor()
        cur.execute(query, params)
        return [dict(r) for r in cur.fetchall()]

    def escalate_ticket(self, ticket_id: str, reason: str) -> dict[str, Any] | None:
        existing = self.get_ticket(ticket_id)
        if not existing:
            return None
        now = utc_now()
        self._conn.execute(
            """
            UPDATE tickets
            SET status = 'Escalated', priority = 'High', sla_hours = 4,
                escalated_reason = ?, updated_at = ?
            WHERE UPPER(id) = UPPER(?)
            """,
            (reason, now, ticket_id.strip()),
        )
        self._conn.commit()
        return self.get_ticket(ticket_id)

    def get_employee(self, employee_id: str) -> dict[str, Any] | None:
        cur = self._conn.cursor()
        cur.execute(
            "SELECT * FROM employees WHERE UPPER(employee_id) = UPPER(?) OR LOWER(email) = LOWER(?)",
            (employee_id.strip(), employee_id.strip()),
        )
        row = cur.fetchone()
        return dict(row) if row else None

    def list_employees(self) -> list[dict[str, Any]]:
        cur = self._conn.cursor()
        cur.execute("SELECT * FROM employees ORDER BY employee_id ASC")
        return [dict(r) for r in cur.fetchall()]

    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        channel: str = "text",
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO messages (session_id, role, content, channel, metadata_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                role,
                content,
                channel,
                json.dumps(metadata) if metadata else None,
                utc_now(),
            ),
        )
        self._conn.commit()

    def get_history(self, session_id: str, limit: int = 12) -> list[dict[str, Any]]:
        cur = self._conn.cursor()
        cur.execute(
            """
            SELECT role, content, channel, metadata_json, created_at
            FROM messages
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (session_id, limit),
        )
        rows = [dict(r) for r in reversed(cur.fetchall())]
        for r in rows:
            r["metadata"] = json.loads(r["metadata_json"]) if r.get("metadata_json") else None
            r.pop("metadata_json", None)
        return rows

    def close(self) -> None:
        self._conn.close()
