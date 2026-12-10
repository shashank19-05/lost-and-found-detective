"""
RecoveryAgent: Handles handover, notifications, and status updates.
"""
import secrets
from config import CAMPUS_ZONES

def generate_handover_code() -> str:
    return f"LFD-{secrets.randbelow(10000):04d}"

def recommend_handover_point() -> str:
    # Prefer Security Desk, else random public zone
    if 'Security Desk' in CAMPUS_ZONES:
        return 'Security Desk'
    return secrets.choice(CAMPUS_ZONES)

def recovery_workflow(lost_item, found_item):
    code = generate_handover_code()
    location = recommend_handover_point()
    notifications = {
        'lost_owner': {
            'message': f"Your item '{lost_item['title']}' is verified for pickup! Handover code: {code}. Please meet at {location}.",
            'handover_code': code,
            'location': location
        },
        'found_owner': {
            'message': f"A claimant has been verified for the found item '{found_item['title']}'. Handover code: {code}. Please meet at {location}.",
            'handover_code': code,
            'location': location
        }
    }
    return code, location, notifications
