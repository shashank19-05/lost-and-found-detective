"""
Orchestrator: Coordinates agentic pipeline and logs activity trace.
"""
from typing import Dict, Any
from database import get_db
from agents.intake_agent import intake_item
from agents.matcher_agent import match_items
from agents.verifier_agent import generate_questions, evaluate_answers, can_attempt
from agents.recovery_agent import recovery_workflow
from datetime import datetime

def log_activity(item_id: int, agent: str, action: str, reasoning: str):
    conn = get_db()
    c = conn.cursor()
    c.execute('''INSERT INTO activity_trace (item_id, agent, action, reasoning, timestamp) VALUES (?, ?, ?, ?, ?)''',
              (item_id, agent, action, reasoning, datetime.now().isoformat(timespec='seconds')))
    conn.commit()
    conn.close()

def run_intake(form, file=None, gemini_vision=None) -> Dict[str, Any]:
    result = intake_item(form, file, gemini_vision)
    # Intake is not tied to item_id yet
    return result

def run_match(lost_item: Dict[str, Any], found_item: Dict[str, Any]) -> Dict[str, Any]:
    match = match_items(lost_item, found_item)
    log_activity(
        lost_item['id'], 'MatcherAgent', 'match',
        f"Matched {lost_item['title']} with {found_item['title']}; {match['reasoning']}"
    )
    return match

def run_verification(found_item: Dict[str, Any], claimant_answers: list, attempts: int) -> Dict[str, Any]:
    if not can_attempt(attempts):
        return {'status': 'LOCKED', 'confidence': 0.0}
    status, confidence = evaluate_answers(found_item, claimant_answers)
    log_activity(found_item['id'], 'VerifierAgent', 'verify', f"Status: {status}, Confidence: {confidence:.2f}")
    return {'status': status, 'confidence': confidence}

def run_recovery(lost_item: Dict[str, Any], found_item: Dict[str, Any]):
    code, location, notifications = recovery_workflow(lost_item, found_item)
    log_activity(lost_item['id'], 'RecoveryAgent', 'handover',
                 f"Pickup handover assigned at {location}.")
    return code, location, notifications

def get_activity_trace(item_id: int) -> list:
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT agent, action, reasoning, timestamp FROM activity_trace WHERE item_id=? ORDER BY id ASC', (item_id,))
    rows = c.fetchall()
    conn.close()
    return [dict(row) for row in rows]
