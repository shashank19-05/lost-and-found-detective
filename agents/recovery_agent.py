"""RecoveryAgent: Generates one-time handover codes, pickup locations, and notifications."""

import secrets
from typing import Any, Dict, Tuple

from config import CAMPUS_ZONES, HANDOVER_CODE_MODULUS, PREFERRED_HANDOVER_ZONE


def generate_handover_code() -> str:
    """Generate a cryptographically random one-time pickup handover code."""
    return f'LFD-{secrets.randbelow(HANDOVER_CODE_MODULUS):04d}'


def recommend_handover_point() -> str:
    """Select the preferred supervised campus pickup zone."""
    if PREFERRED_HANDOVER_ZONE in CAMPUS_ZONES:
        return PREFERRED_HANDOVER_ZONE
    return secrets.choice(CAMPUS_ZONES)


def recovery_workflow(
    lost_item: Dict[str, Any],
    found_item: Dict[str, Any],
) -> Tuple[str, str, Dict[str, Dict[str, str]]]:
    """Allocate a handover code and compose party notifications without exposing contacts."""
    code = generate_handover_code()
    location = recommend_handover_point()
    notifications: Dict[str, Dict[str, str]] = {
        'lost_owner': {
            'message': (
                f"Your item '{lost_item['title']}' is verified for pickup! "
                f'Handover code: {code}. Please meet at {location}.'
            ),
            'handover_code': code,
            'location': location,
        },
        'found_owner': {
            'message': (
                f"A claimant has been verified for the found item '{found_item['title']}'. "
                f'Handover code: {code}. Please meet at {location}.'
            ),
            'handover_code': code,
            'location': location,
        },
    }
    return code, location, notifications
