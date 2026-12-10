"""Orchestrator: Coordinates the 4-agent pipeline and persists logs and notifications."""

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from agents.intake_agent import intake_item
from agents.matcher_agent import match_items
from agents.recovery_agent import recovery_workflow
from agents.verifier_agent import can_attempt, evaluate_answers
from config import (
    DEFAULT_NOTIFICATION_LIMIT,
    DEFAULT_TRACE_LIMIT,
    VerificationStatus,
)
from database import get_db


def log_activity(
    item_id: Optional[int],
    agent: str,
    action: str,
    reasoning: str,
    commit: bool = True,
) -> None:
    """Record a sanitized agent event in agent_logs using the request-scoped DB connection."""
    conn = get_db()
    conn.execute(
        '''
        INSERT INTO agent_logs (item_id, agent, action, reasoning, created_at)
        VALUES (?, ?, ?, ?, ?)
        ''',
        (item_id, agent, action, reasoning, datetime.now().isoformat(timespec='seconds')),
    )
    if commit:
        conn.commit()


def log_notifications(
    item_id: int,
    location: str,
    lost_title: str,
    found_title: str,
    commit: bool = True,
) -> None:
    """Persist redacted pickup notifications (never storing handover codes or contact emails)."""
    conn = get_db()
    now_iso = datetime.now().isoformat(timespec='seconds')
    entries = [
        (item_id, 'lost_owner', f"Verified pickup scheduled for '{lost_title}' at {location}.", location, now_iso),
        (item_id, 'found_owner', f"Verified claimant scheduled pickup for '{found_title}' at {location}.", location, now_iso),
    ]
    conn.executemany(
        '''
        INSERT INTO notifications (item_id, recipient_role, message, location, created_at)
        VALUES (?, ?, ?, ?, ?)
        ''',
        entries,
    )
    if commit:
        conn.commit()


def get_recent_notifications(limit: int = DEFAULT_NOTIFICATION_LIMIT) -> List[Dict[str, Any]]:
    """Fetch bounded recent handover notifications ordered newest-first."""
    conn = get_db()
    rows = conn.execute(
        '''
        SELECT item_id, recipient_role, message, location, created_at
        FROM notifications
        ORDER BY id DESC
        LIMIT ?
        ''',
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def run_intake(
    form: Dict[str, Any],
    file: Optional[Any] = None,
    gemini_vision: Optional[Any] = None,
) -> Dict[str, Any]:
    """Execute IntakeAgent sanitization, token normalization, and feature extraction."""
    return intake_item(form, file, gemini_vision)


def run_match(lost_item: Dict[str, Any], found_item: Dict[str, Any]) -> Dict[str, Any]:
    """Execute MatcherAgent comparison and log the reasoning trace."""
    match = match_items(lost_item, found_item)
    log_activity(
        lost_item['id'],
        'MatcherAgent',
        'match',
        f"Matched {lost_item['title']} with {found_item['title']}; {match['reasoning']}",
    )
    return match


def run_verification(
    found_item: Dict[str, Any],
    claimant_answers: List[str],
    attempts: int,
) -> Dict[str, Any]:
    """Execute VerifierAgent attempt check and answer evaluation."""
    if not can_attempt(attempts):
        return {'status': VerificationStatus.LOCKED.value, 'confidence': 0.0}
    status, confidence = evaluate_answers(found_item, claimant_answers)
    log_activity(
        found_item['id'],
        'VerifierAgent',
        'verify',
        f'Status: {status}, Confidence: {confidence:.2f}',
    )
    return {'status': status, 'confidence': confidence}


def run_recovery(
    lost_item: Dict[str, Any],
    found_item: Dict[str, Any],
) -> Tuple[str, str, Dict[str, Dict[str, str]]]:
    """Execute RecoveryAgent handover workflow and log the event."""
    code, location, notifications = recovery_workflow(lost_item, found_item)
    log_activity(
        lost_item['id'],
        'RecoveryAgent',
        'handover',
        f'Pickup handover assigned at {location}.',
    )
    return code, location, notifications


def get_activity_trace(
    item_id: Optional[int] = None,
    limit: int = DEFAULT_TRACE_LIMIT,
) -> List[Dict[str, Any]]:
    """Return bounded chronological agent trace entries with public schema compatibility."""
    conn = get_db()
    if item_id is not None:
        rows = conn.execute(
            '''
            SELECT agent, action, reasoning, created_at AS timestamp
            FROM (
                SELECT id, agent, action, reasoning, created_at
                FROM agent_logs
                WHERE item_id = ?
                ORDER BY id DESC
                LIMIT ?
            ) recent
            ORDER BY id ASC
            ''',
            (item_id, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            '''
            SELECT agent, action, reasoning, created_at AS timestamp
            FROM (
                SELECT id, agent, action, reasoning, created_at
                FROM agent_logs
                ORDER BY id DESC
                LIMIT ?
            ) recent
            ORDER BY id ASC
            ''',
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]
