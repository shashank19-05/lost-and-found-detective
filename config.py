"""
Centralized configuration for Lost & Found Detective
"""
import os

# App mode: 'auto' (Gemini if key, else fallback)
APP_MODE = os.getenv('APP_MODE', 'auto')

# Flask secret key
SECRET_KEY = os.getenv('FLASK_SECRET_KEY', 'change-me-in-production')

# Upload settings
UPLOAD_FOLDER = 'static/uploads'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp'}
MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # 2 MB
MAX_IMAGE_PIXELS = 20_000_000

# Matching weights
MATCH_WEIGHTS = {
    'description': 0.4,
    'image': 0.2,
    'location': 0.2,
    'timestamp': 0.2
}
MATCH_THRESHOLD = 50

# Campus zones (for demo)
CAMPUS_ZONES = [
    'Library', 'Main Quad', 'Cafeteria', 'Gym', 'Dorm A', 'Dorm B', 'Security Desk', 'Parking Lot', 'Lecture Hall'
]

# Verification
MAX_VERIFICATION_ATTEMPTS = 3

# Image placeholder SVG colors
SVG_COLORS = [
    '#2d3748', '#4fd1c5', '#f6ad55', '#e53e3e', '#38a169', '#3182ce', '#d53f8c', '#718096'
]
