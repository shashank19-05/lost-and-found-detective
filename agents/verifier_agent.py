"""
VerifierAgent: Generates and evaluates ownership verification questions.
"""
from typing import Dict, List, Tuple
import random
import re
from config import MAX_VERIFICATION_ATTEMPTS

# Never leak hidden_detail in questions!
def generate_questions(found_item: Dict[str, str]) -> List[str]:
    # Use hidden_detail as inspiration, but never reveal it
    clues = []
    hd = found_item.get('hidden_detail', '').lower()
    if 'sticker' in hd:
        clues.append('What is written on the sticker?')
    if 'engraved' in hd:
        clues.append('Is there any engraving? If so, what does it say?')
    if 'scratch' in hd:
        clues.append('Describe any marks or scratches on the item.')
    if 'id' in hd:
        clues.append('What unique ID or name is inside the item?')
    if not clues:
        clues.append('Describe a unique feature only the owner would know.')
    random.shuffle(clues)
    return clues[:2]

def evaluate_answers(found_item: Dict[str, str], answers: List[str]) -> Tuple[str, float]:
    """Require multiple meaningful clue tokens without exposing the private answer."""
    stop_words = {'a', 'an', 'and', 'is', 'it', 'on', 'the', 'to', 'with', 'has', 'inside'}
    expected = {word for word in re.findall(r'[a-z0-9]+', found_item.get('hidden_detail', '').lower())
                if len(word) > 2 and word not in stop_words}
    supplied = {word for answer in answers if isinstance(answer, str)
                for word in re.findall(r'[a-z0-9]+', answer.lower())
                if len(word) > 2 and word not in stop_words}
    matched = expected & supplied
    required = min(2, len(expected))
    if required and len(matched) >= required:
        return ('VERIFIED', 0.95)
    if matched:
        return ('NEEDS_MORE_INFO', 0.6)
    return ('REJECTED', 0.1)

def can_attempt(current_attempts: int) -> bool:
    return current_attempts < MAX_VERIFICATION_ATTEMPTS
