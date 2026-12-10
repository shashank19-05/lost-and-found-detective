"""Centralized configuration, domain constants, and enums for Lost & Found Detective."""

from enum import Enum
import os
from typing import Dict, FrozenSet, List, Tuple


class ItemType(str, Enum):
    """Supported report classifications."""

    LOST = 'lost'
    FOUND = 'found'


class ItemStatus(str, Enum):
    """Lifecycle states for lost and found item records."""

    OPEN = 'OPEN'
    MATCH_FOUND = 'MATCH_FOUND'
    UNDER_VERIFICATION = 'UNDER_VERIFICATION'
    VERIFIED_FOR_PICKUP = 'VERIFIED_FOR_PICKUP'
    RECOVERED = 'RECOVERED'


class VerificationStatus(str, Enum):
    """Outcomes returned by ownership verification."""

    VERIFIED = 'VERIFIED'
    NEEDS_MORE_INFO = 'NEEDS_MORE_INFO'
    REJECTED = 'REJECTED'
    LOCKED = 'LOCKED'


IS_VERCEL: bool = bool(os.environ.get('VERCEL'))

# App mode: 'auto' (Gemini if key, else deterministic fallback)
APP_MODE: str = os.getenv('APP_MODE', 'auto')

# Flask secret key
SECRET_KEY: str = os.getenv('FLASK_SECRET_KEY', 'change-me-in-production')

# Upload & caching settings
UPLOAD_FOLDER: str = '/tmp/uploads' if IS_VERCEL else 'static/uploads'
ALLOWED_EXTENSIONS: FrozenSet[str] = frozenset({'png', 'jpg', 'jpeg', 'webp'})
MAX_CONTENT_LENGTH: int = 2 * 1024 * 1024  # 2 MB
MAX_IMAGE_PIXELS: int = 20_000_000
STATIC_CACHE_MAX_AGE: int = 86400
UPLOAD_CACHE_MAX_AGE: int = 3600
DEFAULT_PLACEHOLDER_IMAGE: str = '/static/images/item-placeholder.svg'

# Validation limits
MAX_TITLE_LENGTH: int = 80
MAX_DESCRIPTION_LENGTH: int = 500
MAX_LOCATION_LENGTH: int = 80
MAX_PRIVATE_CLUE_LENGTH: int = 200
MAX_CONTACT_LENGTH: int = 120
MAX_TIMESTAMP_LENGTH: int = 35
MAX_FUTURE_SKEW_MINUTES: int = 5
MAX_ANSWER_LENGTH: int = 300
MIN_ANSWERS_COUNT: int = 2
MAX_ANSWERS_COUNT: int = 3
MAX_VISION_TAG_LENGTH: int = 80

# Query & pagination limits
DEFAULT_TRACE_LIMIT: int = 50
DEFAULT_MATCH_LIMIT: int = 20
DEFAULT_NOTIFICATION_LIMIT: int = 25

# Status groups
ACTIVE_ITEM_STATUSES: Tuple[str, ...] = (
    ItemStatus.OPEN.value,
    ItemStatus.MATCH_FOUND.value,
    ItemStatus.UNDER_VERIFICATION.value,
)
TERMINAL_ITEM_STATUSES: FrozenSet[str] = frozenset({
    ItemStatus.VERIFIED_FOR_PICKUP.value,
    ItemStatus.RECOVERED.value,
})

# Matching weights & scoring constants
MATCH_WEIGHTS: Dict[str, float] = {
    'description': 0.4,
    'image': 0.2,
    'location': 0.2,
    'timestamp': 0.2,
}
ATTRIBUTE_WEIGHTS: Dict[str, float] = {
    'category': 0.25,
    'color': 0.30,
    'brand': 0.45,
}
DESCRIPTION_TEXT_WEIGHT: float = 0.7
DESCRIPTION_ATTR_WEIGHT: float = 0.3
IMAGE_COLOR_WEIGHT: float = 0.7
IMAGE_PHASH_WEIGHT: float = 0.3
MATCH_THRESHOLD: float = 50.0
ADJACENT_ZONE_SCORE: float = 0.7
DISTANT_ZONE_SCORE: float = 0.3

# Campus zones (for demo)
CAMPUS_ZONES: List[str] = [
    'Library',
    'Main Quad',
    'Cafeteria',
    'Gym',
    'Dorm A',
    'Dorm B',
    'Security Desk',
    'Parking Lot',
    'Lecture Hall',
]
PREFERRED_HANDOVER_ZONE: str = 'Security Desk'

# Verification & recovery
MAX_VERIFICATION_ATTEMPTS: int = 3
VERIFICATION_REQUIRED_TOKENS: int = 2
MAX_VERIFICATION_QUESTIONS: int = 2
HANDOVER_CODE_MODULUS: int = 10000
HANDOVER_CODE_PATTERN: str = r'LFD-[0-9]{4}'
HANDOVER_CODE_MAX_RETRIES: int = 20

# Image placeholder SVG colors
SVG_COLORS: List[str] = [
    '#2d3748', '#4fd1c5', '#f6ad55', '#e53e3e',
    '#38a169', '#3182ce', '#d53f8c', '#718096',
]
