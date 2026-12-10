"""VerifierAgent: Generates and evaluates private ownership verification questions."""

import random
import re
from typing import Any, Dict, FrozenSet, List, Tuple

from config import (
    MAX_VERIFICATION_ATTEMPTS,
    MAX_VERIFICATION_QUESTIONS,
    VERIFICATION_REQUIRED_TOKENS,
    VerificationStatus,
)

_VERIFIER_STOP_WORDS: FrozenSet[str] = frozenset({
    'a', 'an', 'and', 'is', 'it', 'on', 'the', 'to', 'with', 'has', 'inside',
})


def generate_questions(found_item: Dict[str, Any]) -> List[str]:
    """Generate targeted ownership prompts from hidden clues without leaking answers."""
    clues: List[str] = []
    hidden_detail = str(found_item.get('hidden_detail', '')).lower()
    if 'sticker' in hidden_detail:
        clues.append('What is written on the sticker?')
    if 'engraved' in hidden_detail:
        clues.append('Is there any engraving? If so, what does it say?')
    if 'scratch' in hidden_detail:
        clues.append('Describe any marks or scratches on the item.')
    if 'id' in hidden_detail:
        clues.append('What unique ID or name is inside the item?')
    if not clues:
        clues.append('Describe a unique feature only the owner would know.')
    random.shuffle(clues)
    return clues[:MAX_VERIFICATION_QUESTIONS]


def evaluate_answers(found_item: Dict[str, Any], answers: List[str]) -> Tuple[str, float]:
    """Evaluate claimant responses against hidden clues without exposing private values."""
    expected = {
        word
        for word in re.findall(r'[a-z0-9]+', str(found_item.get('hidden_detail', '')).lower())
        if len(word) > 2 and word not in _VERIFIER_STOP_WORDS
    }
    supplied = {
        word
        for answer in answers
        if isinstance(answer, str)
        for word in re.findall(r'[a-z0-9]+', answer.lower())
        if len(word) > 2 and word not in _VERIFIER_STOP_WORDS
    }
    matched = expected & supplied
    required = min(VERIFICATION_REQUIRED_TOKENS, len(expected))
    if required and len(matched) >= required:
        return (VerificationStatus.VERIFIED.value, 0.95)
    if matched:
        return (VerificationStatus.NEEDS_MORE_INFO.value, 0.6)
    return (VerificationStatus.REJECTED.value, 0.1)


def can_attempt(current_attempts: int) -> bool:
    """Return True when the claimant has verification attempts remaining."""
    return current_attempts < MAX_VERIFICATION_ATTEMPTS
