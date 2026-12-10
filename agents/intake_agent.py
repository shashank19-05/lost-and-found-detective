"""
IntakeAgent: Extracts structured tags, analyzes images, sanitizes inputs.
"""
from typing import Dict, Any
from PIL import Image
import re
import os
import json
from config import ALLOWED_EXTENSIONS

def allowed_file(filename: str) -> bool:
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def sanitize_text(text: str) -> str:
    # Strip markup while retaining harmless text, then encode HTML metacharacters.
    text = re.sub(r'<(script|style)\b[^>]*>.*?</\1\s*>', '', text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r'<[^>]*>', '', text)
    text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    return text.strip()

def extract_tags(description: str) -> Dict[str, str]:
    # Simple rule-based extraction
    tags = {}
    desc = description.lower()
    if 'bottle' in desc:
        tags['category'] = 'Accessories'
    elif 'wallet' in desc:
        tags['category'] = 'Accessories'
    elif 'calculator' in desc:
        tags['category'] = 'Electronics'
    elif 'earbud' in desc:
        tags['category'] = 'Electronics'
    elif 'glasses' in desc:
        tags['category'] = 'Accessories'
    # Color extraction
    for color in ['black', 'brown', 'blue', 'silver', 'matte']:
        if color in desc:
            tags['color'] = color.capitalize()
    # Brand extraction
    for brand in ['casio', 'hydro flask', 'soundmagic', 'fossil', 'ray-ban']:
        if brand in desc:
            tags['brand'] = brand.title()
    return tags

def analyze_image(image_path: str) -> Dict[str, Any]:
    # Returns dimensions, dominant color, perceptual hash (simple avg hash)
    try:
        with Image.open(image_path) as img:
            img = img.convert('RGB')
            width, height = img.size
            # Dominant color (average)
            pixels = list(img.getdata())
            avg = tuple(sum(x) // len(x) for x in zip(*pixels))
            dominant_color = '#%02x%02x%02x' % avg
            # Simple perceptual hash (average hash)
            small = img.resize((8,8)).convert('L')
            pixels = list(small.getdata())
            avg_pixel = sum(pixels) / len(pixels)
            bits = ''.join(['1' if p > avg_pixel else '0' for p in pixels])
            phash = hex(int(bits, 2))[2:].zfill(16)
            return {
                'dimensions': f'{width}x{height}',
                'dominant_color': dominant_color,
                'phash': phash
            }
    except Exception:
        return {}

def gemini_vision_tags(image_path: str) -> Dict[str, str]:
    """Use Gemini Vision when configured; otherwise keep intake fully local."""
    api_key = os.getenv('GEMINI_API_KEY')
    if not api_key or os.getenv('APP_MODE', 'auto').lower() == 'local':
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
        return {key: str(tags[key])[:80] for key in ('category', 'color', 'brand')
                if isinstance(tags, dict) and isinstance(tags.get(key), str)}
    except Exception:
        return {}

def intake_item(form: Dict[str, Any], file=None, gemini_vision=None) -> Dict[str, Any]:
    # Sanitize and extract
    title = sanitize_text(form.get('title', ''))
    description = sanitize_text(form.get('description', ''))
    location = sanitize_text(form.get('location', ''))
    tags = extract_tags(description)
    image_meta = {}
    image_path = ''
    if file and allowed_file(file.filename):
        filename = file.filename
        image_path = os.path.join('static/uploads', filename)
        file.save(image_path)
        image_meta = analyze_image(image_path)
        # Optionally use Gemini Vision if available
        if gemini_vision:
            try:
                gemini_tags = gemini_vision(image_path)
                tags.update(gemini_tags)
            except Exception:
                pass
    return {
        'title': title,
        'description': description,
        'location': location,
        'tags': tags,
        'image_meta': image_meta,
        'image_path': image_path
    }
