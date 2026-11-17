"""File mailbox: the only place a message leaves ZeroTrace (MVP "send" = write an .eml file).

`write_eml` is called only by `resolution.drafts.send_approved`, which refuses without a recorded
human approver. There is no SMTP or HTTP client here.
"""
from __future__ import annotations

from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

from zerotrace import config


def outbox_dir() -> Path:
    d = Path(config.DATA_DIR) / "outbox"
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_eml(draft_id: str, to_addr: str, subject: str, body: str, approved_by: str,
              directory: Path | None = None) -> Path:
    msg = EmailMessage()
    msg["To"], msg["From"], msg["Subject"] = to_addr, "customer-care@abt-cpd.example", subject
    msg["Date"] = datetime.now().strftime("%a, %d %b %Y %H:%M:%S")
    msg["X-ZeroTrace-Approved-By"], msg["X-ZeroTrace-Draft"] = approved_by, draft_id
    msg.set_content(body)
    path = (directory or outbox_dir()) / f"{draft_id}.eml"
    path.write_bytes(bytes(msg))
    return path
