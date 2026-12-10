"""MatcherAgent: Scores Lost vs. Found items using precomputed multimodal signals."""

from datetime import datetime
import json
import logging
from math import exp, sqrt
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from agents.intake_agent import normalize_tokens
from config import (
    ADJACENT_ZONE_SCORE,
    ATTRIBUTE_WEIGHTS,
    CAMPUS_ZONES,
    DESCRIPTION_ATTR_WEIGHT,
    DESCRIPTION_TEXT_WEIGHT,
    DISTANT_ZONE_SCORE,
    IMAGE_COLOR_WEIGHT,
    IMAGE_PHASH_WEIGHT,
    ItemStatus,
    MATCH_WEIGHTS,
)

logger = logging.getLogger(__name__)

_MAX_RGB_DISTANCE: float = sqrt(3.0 * (255.0 ** 2))


def _extract_token_set(item: Dict[str, Any]) -> Set[str]:
    """Read precomputed normalized tokens if present, falling back to tokenizing description."""
    raw_tokens = item.get('normalized_tokens')
    if isinstance(raw_tokens, str):
        try:
            parsed = json.loads(raw_tokens)
            if isinstance(parsed, list) and parsed:
                return {str(token) for token in parsed}
        except json.JSONDecodeError:
            logger.debug('Invalid JSON in normalized_tokens; falling back to description tokenization.')
    elif isinstance(raw_tokens, (list, set, tuple)) and raw_tokens:
        return {str(token) for token in raw_tokens}
    return set(normalize_tokens(str(item.get('description', ''))))


def token_similarity(a: str, b: str) -> float:
    """Compute Jaccard similarity between normalized tokens of two text strings."""
    tokens_a = set(normalize_tokens(a))
    tokens_b = set(normalize_tokens(b))
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / len(tokens_a | tokens_b)


def attribute_similarity(item_a: Dict[str, Any], item_b: Dict[str, Any]) -> float:
    """Compare structured category, color, and brand attributes across two items."""
    tags_a = item_a.get('tags') if isinstance(item_a.get('tags'), dict) else {}
    tags_b = item_b.get('tags') if isinstance(item_b.get('tags'), dict) else {}
    available = [
        (key, weight)
        for key, weight in ATTRIBUTE_WEIGHTS.items()
        if item_a.get(key) or item_b.get(key) or tags_a.get(key) or tags_b.get(key)
    ]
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
    """Score campus zone proximity between two reported locations."""
    if loc1 == loc2:
        return 1.0
    try:
        i1, i2 = CAMPUS_ZONES.index(loc1), CAMPUS_ZONES.index(loc2)
        return ADJACENT_ZONE_SCORE if abs(i1 - i2) == 1 else DISTANT_ZONE_SCORE
    except ValueError:
        logger.debug('Zone lookup missed for locations %r and %r.', loc1, loc2)
        return 0.0


def timestamp_score(lost_time: str, found_time: str) -> float:
    """Score temporal plausibility; returns -1.0 when found precedes lost."""
    try:
        t_lost = datetime.fromisoformat(lost_time)
        t_found = datetime.fromisoformat(found_time)
    except (ValueError, TypeError) as exc:
        logger.debug('Invalid timestamp pair (%r, %r): %s', lost_time, found_time, exc)
        return 0.0

    if t_found < t_lost:
        return -1.0
    delta_hours = (t_found - t_lost).total_seconds() / 3600.0
    if delta_hours < 1.0:
        return 1.0
    if delta_hours < 24.0:
        return exp(-delta_hours / 24.0)
    return max(0.1, exp(-delta_hours / 48.0))


def _parse_visual_meta(meta: Union[Dict[str, Any], str, None]) -> Dict[str, Any]:
    """Parse stored visual fingerprint metadata without touching disk."""
    if isinstance(meta, dict):
        return meta
    if isinstance(meta, str):
        try:
            parsed = json.loads(meta)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _extract_rgb(meta: Dict[str, Any]) -> Optional[Tuple[int, int, int]]:
    """Extract an RGB tuple from color_rgb or dominant_color hex."""
    color_rgb = meta.get('color_rgb')
    if isinstance(color_rgb, list) and len(color_rgb) == 3:
        try:
            return (int(color_rgb[0]), int(color_rgb[1]), int(color_rgb[2]))
        except (TypeError, ValueError):
            pass
    hex_color = meta.get('dominant_color')
    if isinstance(hex_color, str):
        cleaned = hex_color.lstrip('#')
        if len(cleaned) == 6:
            try:
                return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
            except ValueError:
                return None
    return None


def _phash_similarity(hash1: Any, hash2: Any) -> float:
    """Compute normalized bit-level Hamming similarity from two hex perceptual hashes."""
    if not isinstance(hash1, str) or not isinstance(hash2, str) or not hash1 or not hash2:
        return 0.0
    if hash1 == hash2:
        return 1.0
    if len(hash1) == len(hash2):
        try:
            xor_value = int(hash1, 16) ^ int(hash2, 16)
            total_bits = len(hash1) * 4
            bit_overlap = 1.0 - (xor_value.bit_count() / total_bits)
            return max(0.0, (bit_overlap - 0.5) * 2.0)
        except ValueError:
            return 0.0
    return 0.0


def image_score(
    meta1: Union[Dict[str, Any], str, None],
    meta2: Union[Dict[str, Any], str, None],
) -> float:
    """Score visual similarity from stored color bucket/RGB and perceptual hash fingerprints."""
    fp1 = _parse_visual_meta(meta1)
    fp2 = _parse_visual_meta(meta2)
    if not fp1 or not fp2:
        return 0.0

    rgb1 = _extract_rgb(fp1)
    rgb2 = _extract_rgb(fp2)
    if rgb1 is not None and rgb2 is not None:
        dist = sqrt(
            (rgb1[0] - rgb2[0]) ** 2
            + (rgb1[1] - rgb2[1]) ** 2
            + (rgb1[2] - rgb2[2]) ** 2
        )
        color_sim = max(0.0, 1.0 - (dist / _MAX_RGB_DISTANCE))
        if fp1.get('color_bucket') and fp1.get('color_bucket') == fp2.get('color_bucket'):
            color_sim = max(color_sim, 0.92)
    else:
        color_sim = 1.0 if fp1.get('dominant_color') == fp2.get('dominant_color') else 0.0

    phash_sim = _phash_similarity(fp1.get('phash'), fp2.get('phash'))
    return IMAGE_COLOR_WEIGHT * color_sim + IMAGE_PHASH_WEIGHT * phash_sim


def match_items(lost: Dict[str, Any], found: Dict[str, Any]) -> Dict[str, Any]:
    """Compute weighted multimodal similarity between a lost and found item without disk I/O."""
    if (
        lost.get('status') == ItemStatus.RECOVERED.value
        or found.get('status') == ItemStatus.RECOVERED.value
    ):
        return {
            'score': 0.0,
            'reasoning': 'Skipped: one or both items are already RECOVERED.',
            'impossible': False,
            'skipped': True,
            'signals': {'description': 0.0, 'image': 0.0, 'location': 0.0, 'timestamp': 0.0},
            'weights': {key: round(weight * 100) for key, weight in MATCH_WEIGHTS.items()},
        }

    tokens_lost = _extract_token_set(lost)
    tokens_found = _extract_token_set(found)
    if tokens_lost and tokens_found:
        desc_sim = len(tokens_lost & tokens_found) / len(tokens_lost | tokens_found)
    else:
        desc_sim = 0.0

    attr_sim = attribute_similarity(lost, found)
    desc_score = DESCRIPTION_TEXT_WEIGHT * desc_sim + DESCRIPTION_ATTR_WEIGHT * attr_sim

    lost_fp = lost.get('visual_fingerprint') or lost.get('image_meta', {})
    found_fp = found.get('visual_fingerprint') or found.get('image_meta', {})
    img_score = image_score(lost_fp, found_fp)

    loc_score = location_score(str(lost.get('location', '')), str(found.get('location', '')))
    ts_score = timestamp_score(str(lost.get('timestamp', '')), str(found.get('timestamp', '')))
    impossible = ts_score < 0

    total = 0.0 if impossible else (
        MATCH_WEIGHTS['description'] * desc_score
        + MATCH_WEIGHTS['image'] * img_score
        + MATCH_WEIGHTS['location'] * loc_score
        + MATCH_WEIGHTS['timestamp'] * ts_score
    )
    reasoning = (
        f'Description/Tags: {desc_score:.2f}, Image: {img_score:.2f}, '
        f'Location: {loc_score:.2f}, Timestamp: {ts_score:.2f}'
    )
    if impossible:
        reasoning += ' | Impossible: Found before Lost.'

    return {
        'score': round(total * 100, 1),
        'reasoning': reasoning,
        'impossible': impossible,
        'skipped': False,
        'signals': {
            'description': round(desc_score * 100, 1),
            'image': round(img_score * 100, 1),
            'location': round(loc_score * 100, 1),
            'timestamp': round(max(ts_score, 0.0) * 100, 1),
        },
        'weights': {key: round(weight * 100) for key, weight in MATCH_WEIGHTS.items()},
    }
