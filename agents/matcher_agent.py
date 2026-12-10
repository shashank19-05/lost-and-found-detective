"""
MatcherAgent: Scores Lost vs. Found items using 4 weighted signals.
"""
from typing import Dict, Any
from datetime import datetime
from math import exp
import json
import re
from config import MATCH_WEIGHTS, CAMPUS_ZONES

def token_similarity(a: str, b: str) -> float:
    stop_words = {'a', 'an', 'and', 'for', 'in', 'of', 'the', 'to', 'with'}
    tokens_a = {token for token in re.findall(r'[a-z0-9]+', a.lower())
                if len(token) > 1 and token not in stop_words}
    tokens_b = {token for token in re.findall(r'[a-z0-9]+', b.lower())
                if len(token) > 1 and token not in stop_words}
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / len(tokens_a | tokens_b)

def attribute_similarity(item_a: Dict[str, Any], item_b: Dict[str, Any]) -> float:
    tags_a = item_a.get('tags') if isinstance(item_a.get('tags'), dict) else {}
    tags_b = item_b.get('tags') if isinstance(item_b.get('tags'), dict) else {}
    weights = {'category': 0.25, 'color': 0.3, 'brand': 0.45}
    available = [(key, weight) for key, weight in weights.items()
                 if item_a.get(key) or item_b.get(key) or tags_a.get(key) or tags_b.get(key)]
    if not available:
        return 0.0
    total_weight = sum(weight for _, weight in available)
    score = 0.0
    for key, weight in available:
        value_a = item_a.get(key) or tags_a.get(key)
        value_b = item_b.get(key) or tags_b.get(key)
        if value_a and value_b and str(value_a).casefold() == str(value_b).casefold():
            score += weight
    return score / total_weight

def location_score(loc1: str, loc2: str) -> float:
    if loc1 == loc2:
        return 1.0
    # Nearby zones (demo: adjacent in CAMPUS_ZONES)
    try:
        i1, i2 = CAMPUS_ZONES.index(loc1), CAMPUS_ZONES.index(loc2)
        return 0.7 if abs(i1 - i2) == 1 else 0.3
    except Exception:
        return 0.0

def timestamp_score(lost_time: str, found_time: str) -> float:
    try:
        t_lost = datetime.fromisoformat(lost_time)
        t_found = datetime.fromisoformat(found_time)
        if t_found < t_lost:
            return -1.0  # Impossible
        delta = (t_found - t_lost).total_seconds() / 3600
        if delta < 1:
            return 1.0
        elif delta < 24:
            return exp(-delta/24)
        else:
            return max(0.1, exp(-delta/48))
    except Exception:
        return 0.0

def image_score(meta1: Dict[str, Any], meta2: Dict[str, Any]) -> float:
    # Compare dominant color and phash
    if isinstance(meta1, str):
        try:
            meta1 = json.loads(meta1)
        except json.JSONDecodeError:
            meta1 = {}
    if isinstance(meta2, str):
        try:
            meta2 = json.loads(meta2)
        except json.JSONDecodeError:
            meta2 = {}
    if not meta1 or not meta2:
        return 0.0
    color_match = 1.0 if meta1.get('dominant_color') == meta2.get('dominant_color') else 0.5
    phash_match = 1.0 if meta1.get('phash') == meta2.get('phash') else 0.0
    return 0.7 * color_match + 0.3 * phash_match

def match_items(lost: Dict[str, Any], found: Dict[str, Any]) -> Dict[str, Any]:
    # Description/tag similarity
    desc_sim = token_similarity(lost['description'], found['description'])
    attr_sim = attribute_similarity(lost, found)
    desc_score = 0.7 * desc_sim + 0.3 * attr_sim
    # Image
    img_score = image_score(lost.get('image_meta',{}), found.get('image_meta',{}))
    # Location
    loc_score = location_score(lost['location'], found['location'])
    # Timestamp
    ts_score = timestamp_score(lost['timestamp'], found['timestamp'])
    impossible = ts_score < 0
    # Weighted sum
    if impossible:
        total = 0.0
    else:
        total = (
            MATCH_WEIGHTS['description'] * desc_score +
            MATCH_WEIGHTS['image'] * img_score +
            MATCH_WEIGHTS['location'] * loc_score +
            MATCH_WEIGHTS['timestamp'] * ts_score
        )
    reasoning = f"Description/Tags: {desc_score:.2f}, Image: {img_score:.2f}, Location: {loc_score:.2f}, Timestamp: {ts_score:.2f}"
    if impossible:
        reasoning += " | Impossible: Found before Lost."
    return {
        'score': round(total * 100, 1),
        'reasoning': reasoning,
        'impossible': impossible,
        'signals': {
            'description': round(desc_score * 100, 1),
            'image': round(img_score * 100, 1),
            'location': round(loc_score * 100, 1),
            'timestamp': round(max(ts_score, 0) * 100, 1)
        },
        'weights': {key: round(weight * 100) for key, weight in MATCH_WEIGHTS.items()}
    }
