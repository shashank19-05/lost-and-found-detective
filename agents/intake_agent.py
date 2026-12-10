"""IntakeAgent: Sanitizes inputs, precomputes normalized tokens, and builds visual fingerprints."""

import json
import logging
import os
import re
from typing import Any, Callable, Dict, FrozenSet, List, Optional

from PIL import Image, UnidentifiedImageError

from config import ALLOWED_EXTENSIONS, APP_MODE, MAX_VISION_TAG_LENGTH, UPLOAD_FOLDER

logger = logging.getLogger(__name__)

STOP_WORDS: FrozenSet[str] = frozenset({
    'a', 'an', 'and', 'for', 'in', 'of', 'the', 'to', 'with',
})
CATEGORY_KEYWORDS: Dict[str, str] = {
    'bottle': 'Accessories',
    'wallet': 'Accessories',
    'glasses': 'Accessories',
    'calculator': 'Electronics',
    'earbud': 'Electronics',
}
KNOWN_COLORS: List[str] = ['black', 'brown', 'blue', 'silver', 'matte']
KNOWN_BRANDS: List[str] = ['casio', 'hydro flask', 'soundmagic', 'fossil', 'ray-ban']


def allowed_file(filename: str) -> bool:
    """Return True when the filename uses an allowed image extension."""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def sanitize_text(text: str) -> str:
    """Strip markup while retaining harmless text, then encode HTML metacharacters."""
    cleaned = re.sub(r'<(script|style)\b[^>]*>.*?</\1\s*>', '', text, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r'<[^>]*>', '', cleaned)
    cleaned = cleaned.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    return cleaned.strip()


def normalize_tokens(text: str) -> List[str]:
    """Return sorted unique normalized content tokens for precomputed matching."""
    tokens = {
        token
        for token in re.findall(r'[a-z0-9]+', text.lower())
        if len(token) > 1 and token not in STOP_WORDS
    }
    return sorted(tokens)


def rgb_to_bucket(r: int, g_val: int, b: int) -> str:
    """Quantize an RGB color into a coarse 64-step color bucket."""
    return f'{r // 64}-{g_val // 64}-{b // 64}'


def build_visual_vector(r: int, g_val: int, b: int, width: int, height: int) -> List[float]:
    """Build a compact normalized [r, g, b, aspect_w, aspect_h] visual descriptor vector."""
    max_dim = max(width, height, 1)
    return [
        round(r / 255.0, 3),
        round(g_val / 255.0, 3),
        round(b / 255.0, 3),
        round(width / max_dim, 3),
        round(height / max_dim, 3),
    ]


def extract_tags(description: str) -> Dict[str, str]:
    """Extract rule-based category, color, and brand tags from an item description."""
    tags: Dict[str, str] = {}
    desc = description.lower()
    for keyword, category in CATEGORY_KEYWORDS.items():
        if keyword in desc:
            tags['category'] = category
            break
    for color in KNOWN_COLORS:
        if color in desc:
            tags['color'] = color.capitalize()
            break
    for brand in KNOWN_BRANDS:
        if brand in desc:
            tags['brand'] = brand.title()
            break
    return tags


def analyze_image(image_path: str) -> Dict[str, Any]:
    """Compute Pillow dominant color bucket, average perceptual hash, and compact visual vector."""
    try:
        with Image.open(image_path) as img:
            rgb_img = img.convert('RGB')
            width, height = rgb_img.size
            pixels = list(
                rgb_img.get_flattened_data()
                if hasattr(rgb_img, 'get_flattened_data')
                else rgb_img.getdata()
            )
            if not pixels:
                return {}
            pixel_count = len(pixels)
            r = sum(pixel[0] for pixel in pixels) // pixel_count
            g_val = sum(pixel[1] for pixel in pixels) // pixel_count
            b = sum(pixel[2] for pixel in pixels) // pixel_count
            dominant_color = f'#{r:02x}{g_val:02x}{b:02x}'

            small = rgb_img.resize((8, 8)).convert('L')
            gray_pixels = list(
                small.get_flattened_data()
                if hasattr(small, 'get_flattened_data')
                else small.getdata()
            )
            avg_pixel = sum(gray_pixels) / len(gray_pixels)
            bits = ''.join('1' if px > avg_pixel else '0' for px in gray_pixels)
            phash = f'{int(bits, 2):016x}'
            return {
                'dimensions': f'{width}x{height}',
                'dominant_color': dominant_color,
                'color_rgb': [r, g_val, b],
                'color_bucket': rgb_to_bucket(r, g_val, b),
                'phash': phash,
                'vector': build_visual_vector(r, g_val, b, width, height),
                'source': 'pillow',
            }
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        logger.warning('Failed to analyze uploaded image %s: %s', image_path, exc)
        return {}


def gemini_vision_tags(image_path: str) -> Dict[str, str]:
    """Extract item attributes using Gemini Vision when configured, else return empty dict."""
    api_key = os.getenv('GEMINI_API_KEY')
    if not api_key or os.getenv('APP_MODE', APP_MODE).lower() == 'local':
        return {}
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        with Image.open(image_path) as image:
            response = client.models.generate_content(
                model='gemini-2.0-flash',
                contents=[
                    'Identify only visible item category, color, and brand. '
                    'Return a JSON object with optional category, color, and brand string fields. '
                    'Do not infer ownership or personal information.',
                    image.copy(),
                ],
            )
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', response.text or '', flags=re.IGNORECASE)
        tags = json.loads(text)
        if not isinstance(tags, dict):
            return {}
        return {
            key: str(tags[key])[:MAX_VISION_TAG_LENGTH]
            for key in ('category', 'color', 'brand')
            if isinstance(tags.get(key), str)
        }
    except (ImportError, OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        logger.warning('Gemini Vision extraction fell back to local tags: %s', exc)
        return {}


def intake_item(
    form: Dict[str, Any],
    file: Optional[Any] = None,
    gemini_vision: Optional[Callable[[str], Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Sanitize intake fields and precompute normalized tokens and optional visual fingerprint."""
    title = sanitize_text(form.get('title', ''))
    description = sanitize_text(form.get('description', ''))
    location = sanitize_text(form.get('location', ''))
    tags = extract_tags(description)
    normalized_tokens = normalize_tokens(description)
    image_meta: Dict[str, Any] = {}
    image_path = ''

    if file and allowed_file(file.filename):
        filename = file.filename
        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        image_path = os.path.join(UPLOAD_FOLDER, filename)
        file.save(image_path)
        image_meta = analyze_image(image_path)
        if gemini_vision:
            try:
                gemini_tags = gemini_vision(image_path)
                tags.update(gemini_tags)
            except (OSError, ValueError, RuntimeError) as exc:
                logger.warning('Custom vision callback failed for %s: %s', image_path, exc)

    return {
        'title': title,
        'description': description,
        'location': location,
        'tags': tags,
        'normalized_tokens': normalized_tokens,
        'image_meta': image_meta,
        'visual_fingerprint': image_meta,
        'image_path': image_path,
    }
