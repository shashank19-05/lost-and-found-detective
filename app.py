"""Flask application for Lost & Found Detective."""

from datetime import datetime, timedelta
import json
import logging
import os
import re
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
import uuid

from flask import Flask, Response, abort, jsonify, render_template, request, send_from_directory
from PIL import Image, UnidentifiedImageError
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from agents import orchestrator
from agents.intake_agent import (
    allowed_file,
    analyze_image,
    gemini_vision_tags,
    normalize_tokens,
    sanitize_text,
)
from agents.matcher_agent import match_items
from agents.recovery_agent import recovery_workflow
from agents.verifier_agent import evaluate_answers, generate_questions
from config import (
    ACTIVE_ITEM_STATUSES,
    APP_MODE,
    CAMPUS_ZONES,
    DEFAULT_MATCH_LIMIT,
    DEFAULT_NOTIFICATION_LIMIT,
    DEFAULT_PLACEHOLDER_IMAGE,
    DEFAULT_TRACE_LIMIT,
    HANDOVER_CODE_MAX_RETRIES,
    HANDOVER_CODE_PATTERN,
    ItemStatus,
    ItemType,
    MATCH_THRESHOLD,
    MAX_ANSWERS_COUNT,
    MAX_ANSWER_LENGTH,
    MAX_CONTACT_LENGTH,
    MAX_CONTENT_LENGTH,
    MAX_DESCRIPTION_LENGTH,
    MAX_FUTURE_SKEW_MINUTES,
    MAX_IMAGE_PIXELS,
    MAX_LOCATION_LENGTH,
    MAX_PRIVATE_CLUE_LENGTH,
    MAX_TIMESTAMP_LENGTH,
    MAX_TITLE_LENGTH,
    MAX_VERIFICATION_ATTEMPTS,
    MIN_ANSWERS_COUNT,
    SECRET_KEY,
    STATIC_CACHE_MAX_AGE,
    TERMINAL_ITEM_STATUSES,
    UPLOAD_CACHE_MAX_AGE,
    UPLOAD_FOLDER,
    VerificationStatus,
)
from database import close_db, get_db, init_db

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = STATIC_CACHE_MAX_AGE
app.secret_key = SECRET_KEY
app.teardown_appcontext(close_db)

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
init_db()

_EMAIL_RE = re.compile(r'[^\s@]+@[^\s@]+\.[^\s@]+')
_HANDOVER_CODE_RE = re.compile(HANDOVER_CODE_PATTERN)


def json_error(message: str, status: int) -> Tuple[Response, int]:
    """Return a consistent JSON error payload and HTTP status code."""
    return jsonify({'error': message, 'status': status}), status


def json_object() -> Optional[Dict[str, Any]]:
    """Parse and return a JSON object request body, or None if invalid."""
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else None


def valid_item_id(value: Any) -> bool:
    """Return True only when value is a strictly positive int (not bool)."""
    return type(value) is int and value > 0


def ai_mode_label() -> str:
    """Return the active inference engine label based on configuration."""
    gemini_enabled = (
        bool(os.getenv('GEMINI_API_KEY'))
        and os.getenv('APP_MODE', APP_MODE).lower() != 'local'
    )
    return 'Gemini AI' if gemini_enabled else 'Local Detective Engine'


def _serialize_public_item(row: sqlite3.Row) -> Dict[str, Any]:
    """Convert a database item row into a public dict without private fields."""
    item = dict(row)
    item['type'] = item.pop('item_type', item.get('type'))
    item.pop('hidden_detail', None)
    item.pop('contact', None)
    item.pop('handover_code', None)
    return item


def _fetch_public_items() -> List[Dict[str, Any]]:
    """Query public item listings ordered newest-first."""
    conn = get_db()
    rows = conn.execute(
        'SELECT * FROM items ORDER BY timestamp DESC, id DESC'
    ).fetchall()
    return [_serialize_public_item(row) for row in rows]


def _fetch_item_pair(
    conn: sqlite3.Connection,
    lost_id: int,
    found_id: int,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Fetch a lost/found item pair in one query, preserving type mapping."""
    rows = conn.execute(
        'SELECT * FROM items WHERE id IN (?, ?)',
        (lost_id, found_id),
    ).fetchall()
    by_id = {row['id']: dict(row) for row in rows}
    lost = by_id.get(lost_id)
    found = by_id.get(found_id)
    if not lost or not found:
        return None, None
    if lost.get('item_type') != ItemType.LOST.value or found.get('item_type') != ItemType.FOUND.value:
        return None, None
    lost['type'] = lost['item_type']
    found['type'] = found['item_type']
    return lost, found


def current_matches(limit: int = DEFAULT_MATCH_LIMIT) -> List[Dict[str, Any]]:
    """Return ranked active candidate matches via a single SQL JOIN, skipping RECOVERED items."""
    conn = get_db()
    recovered = ItemStatus.RECOVERED.value
    rows = conn.execute(
        '''
        SELECT
            m.lost_item_id AS lost_id,
            m.found_item_id AS found_id,
            m.score,
            m.reasoning,
            m.signals_json,
            m.weights_json,
            l.title AS lost_title,
            l.image AS lost_image,
            f.title AS found_title,
            f.image AS found_image
        FROM matches m
        JOIN items l ON l.id = m.lost_item_id
        JOIN items f ON f.id = m.found_item_id
        WHERE m.status != ?
          AND l.status != ?
          AND f.status != ?
          AND m.score >= ?
        ORDER BY m.score DESC
        LIMIT ?
        ''',
        (recovered, recovered, recovered, MATCH_THRESHOLD, limit),
    ).fetchall()

    matches: List[Dict[str, Any]] = []
    for row in rows:
        try:
            signals = json.loads(row['signals_json'] or '{}')
        except json.JSONDecodeError:
            signals = {}
        try:
            weights = json.loads(row['weights_json'] or '{}')
        except json.JSONDecodeError:
            weights = {}
        matches.append({
            'lost_id': row['lost_id'],
            'found_id': row['found_id'],
            'lost_title': row['lost_title'],
            'found_title': row['found_title'],
            'lost_image': row['lost_image'] or DEFAULT_PLACEHOLDER_IMAGE,
            'found_image': row['found_image'] or DEFAULT_PLACEHOLDER_IMAGE,
            'score': row['score'],
            'reasoning': row['reasoning'],
            'signals': signals,
            'weights': weights,
        })
    return matches


def _fetch_stats() -> Dict[str, Any]:
    """Compute dashboard KPI counts in a single SQL aggregate query."""
    conn = get_db()
    recovered = ItemStatus.RECOVERED.value
    row = conn.execute(
        '''
        SELECT
            COALESCE(SUM(CASE WHEN item_type = ? THEN 1 ELSE 0 END), 0) AS total_lost,
            COALESCE(SUM(CASE WHEN item_type = ? THEN 1 ELSE 0 END), 0) AS total_found,
            COALESCE(SUM(CASE WHEN status = ? AND item_type = ? THEN 1 ELSE 0 END), 0) AS verified,
            COALESCE(SUM(CASE WHEN status = ? AND item_type = ? THEN 1 ELSE 0 END), 0) AS recovered,
            (
                SELECT COUNT(*)
                FROM matches m
                JOIN items l ON l.id = m.lost_item_id
                JOIN items f ON f.id = m.found_item_id
                WHERE m.status != ? AND l.status != ? AND f.status != ? AND m.score >= ?
            ) AS active_matches
        FROM items
        ''',
        (
            ItemType.LOST.value,
            ItemType.FOUND.value,
            ItemStatus.VERIFIED_FOR_PICKUP.value,
            ItemType.FOUND.value,
            recovered,
            ItemType.FOUND.value,
            recovered,
            recovered,
            recovered,
            MATCH_THRESHOLD,
        ),
    ).fetchone()
    return {
        'total_lost': row['total_lost'] or 0,
        'total_found': row['total_found'] or 0,
        'active_matches': row['active_matches'] or 0,
        'verified': row['verified'] or 0,
        'recovered': row['recovered'] or 0,
        'ai_mode': ai_mode_label(),
    }


def _validate_intake_form(form: Dict[str, str]) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[Response, int]]]:
    """Validate and sanitize multipart intake form fields."""
    item_type = form.get('type', '')
    if item_type not in {ItemType.LOST.value, ItemType.FOUND.value}:
        return None, json_error('Type must be lost or found.', 400)

    normalized = {
        field: sanitize_text(form.get(field, '').strip())
        for field in ('title', 'description', 'location')
    }
    if not all(normalized.values()):
        return None, json_error('Title, description, and location are required.', 400)
    if (
        len(normalized['title']) > MAX_TITLE_LENGTH
        or len(normalized['description']) > MAX_DESCRIPTION_LENGTH
        or len(normalized['location']) > MAX_LOCATION_LENGTH
    ):
        return None, json_error('One or more fields exceed the allowed length.', 400)

    private_clue = sanitize_text(form.get('private_clue', '').strip())
    if item_type == ItemType.FOUND.value and not private_clue:
        return None, json_error('Found reports require a private ownership clue.', 400)
    if len(private_clue) > MAX_PRIVATE_CLUE_LENGTH:
        return None, json_error('The private clue exceeds the 200 character limit.', 400)

    try:
        raw_timestamp = form.get('timestamp', '').strip()
        if len(raw_timestamp) > MAX_TIMESTAMP_LENGTH:
            raise ValueError('Timestamp string exceeds maximum length')
        item_timestamp = datetime.fromisoformat(raw_timestamp) if raw_timestamp else datetime.now()
        comparison_now = datetime.now(item_timestamp.tzinfo) if item_timestamp.tzinfo else datetime.now()
        if item_timestamp > comparison_now + timedelta(minutes=MAX_FUTURE_SKEW_MINUTES):
            return None, json_error('Event time cannot be in the future.', 400)
        if item_timestamp.tzinfo:
            item_timestamp = item_timestamp.astimezone().replace(tzinfo=None)
    except ValueError:
        return None, json_error('Enter a valid event date and time.', 400)

    contact = form.get('contact', '').strip()
    if len(contact) > MAX_CONTACT_LENGTH:
        return None, json_error('Contact email exceeds the 120 character limit.', 400)
    if contact and not _EMAIL_RE.fullmatch(contact):
        return None, json_error('Enter a valid contact email.', 400)

    return {
        'type': item_type,
        **normalized,
        'private_clue': private_clue,
        'timestamp': item_timestamp.isoformat(timespec='minutes'),
        'contact': contact,
    }, None


def _process_uploaded_image(
    file: Optional[FileStorage],
) -> Tuple[str, Dict[str, Any], Dict[str, str], Optional[Tuple[Response, int]]]:
    """Validate, persist, and fingerprint an optional uploaded image."""
    if not file or not file.filename:
        return '', {}, {}, None
    if not allowed_file(file.filename):
        return '', {}, {}, json_error('Unsupported image type.', 400)

    safe_name = secure_filename(file.filename)
    if '.' not in safe_name:
        return '', {}, {}, json_error('Unsupported image filename.', 400)
    extension = safe_name.rsplit('.', 1)[-1].lower()

    try:
        file.stream.seek(0)
        with Image.open(file.stream) as uploaded_image:
            if uploaded_image.width * uploaded_image.height > MAX_IMAGE_PIXELS:
                return '', {}, {}, json_error('Image dimensions exceed the allowed limit.', 400)
            uploaded_image.verify()
        file.stream.seek(0)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        logger.warning('Rejected invalid image upload (%s): %s', safe_name, exc)
        return '', {}, {}, json_error('The uploaded file is not a valid image.', 400)

    upload_dir = app.config['UPLOAD_FOLDER']
    os.makedirs(upload_dir, exist_ok=True)
    filename = f'{uuid.uuid4().hex}.{extension}'
    file_path = os.path.join(upload_dir, filename)
    file.save(file_path)
    image_meta = analyze_image(file_path)
    vision_tags = gemini_vision_tags(file_path)
    return f'/static/uploads/{filename}', image_meta, vision_tags, None


def _persist_intake_and_matches(
    validated: Dict[str, Any],
    image_url: str,
    image_meta: Dict[str, Any],
    vision_tags: Dict[str, str],
) -> Tuple[int, Dict[str, Any], Dict[str, str], List[Dict[str, Any]]]:
    """Insert an intake item, compute candidate matches from stored features, and log traces."""
    intake_result = orchestrator.run_intake(validated)
    tags = {**intake_result['tags'], **vision_tags}
    tokens = intake_result.get('normalized_tokens') or normalize_tokens(intake_result['description'])
    fingerprint_json = json.dumps(image_meta)
    now_iso = datetime.now().isoformat(timespec='seconds')
    item_type = validated['type']

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        '''
        INSERT INTO items (
            item_type, title, description, category, color, brand, location,
            timestamp, created_at, image, image_meta, visual_fingerprint,
            normalized_tokens, hidden_detail, contact
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''',
        (
            item_type,
            intake_result['title'],
            intake_result['description'],
            tags.get('category'),
            tags.get('color'),
            tags.get('brand'),
            intake_result['location'],
            validated['timestamp'],
            now_iso,
            image_url,
            fingerprint_json,
            fingerprint_json,
            json.dumps(tokens),
            validated['private_clue'][:MAX_PRIVATE_CLUE_LENGTH] if item_type == ItemType.FOUND.value else '',
            validated['contact'][:MAX_CONTACT_LENGTH],
        ),
    )
    item_id = int(cursor.lastrowid)

    opposite_type = ItemType.FOUND.value if item_type == ItemType.LOST.value else ItemType.LOST.value
    candidates = conn.execute(
        '''
        SELECT * FROM items
        WHERE item_type = ? AND id <> ? AND status IN (?, ?, ?)
        ''',
        (opposite_type, item_id, *ACTIVE_ITEM_STATUSES),
    ).fetchall()

    created_record: Dict[str, Any] = {
        'id': item_id,
        'item_type': item_type,
        'type': item_type,
        'title': intake_result['title'],
        'description': intake_result['description'],
        'location': intake_result['location'],
        'timestamp': validated['timestamp'],
        'tags': tags,
        'normalized_tokens': tokens,
        'image_meta': image_meta,
        'visual_fingerprint': image_meta,
        'image': image_url,
        'status': ItemStatus.OPEN.value,
    }

    match_trace: List[str] = []
    fresh_matches: List[Dict[str, Any]] = []
    for candidate_row in candidates:
        candidate = dict(candidate_row)
        lost_item, found_item = (
            (created_record, candidate)
            if item_type == ItemType.LOST.value
            else (candidate, created_record)
        )
        scored = match_items(lost_item, found_item)
        match_trace.append(
            f"Compared {lost_item['title']} with {found_item['title']}; {scored['reasoning']}"
        )
        if not scored['skipped'] and not scored['impossible'] and scored['score'] >= MATCH_THRESHOLD:
            lost_id = item_id if item_type == ItemType.LOST.value else candidate['id']
            found_id = candidate['id'] if item_type == ItemType.LOST.value else item_id
            cursor.execute(
                '''
                INSERT OR REPLACE INTO matches (
                    lost_item_id, found_item_id, score, reasoning,
                    signals_json, weights_json, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''',
                (
                    lost_id,
                    found_id,
                    scored['score'],
                    scored['reasoning'],
                    json.dumps(scored['signals']),
                    json.dumps(scored['weights']),
                    ItemStatus.MATCH_FOUND.value,
                    now_iso,
                    now_iso,
                ),
            )
            cursor.execute(
                'UPDATE items SET status = ?, match_id = ? WHERE id = ? AND status = ?',
                (ItemStatus.MATCH_FOUND.value, found_id, lost_id, ItemStatus.OPEN.value),
            )
            cursor.execute(
                'UPDATE items SET status = ?, match_id = ? WHERE id = ? AND status = ?',
                (ItemStatus.MATCH_FOUND.value, lost_id, found_id, ItemStatus.OPEN.value),
            )
            fresh_matches.append({
                'lost_id': lost_id,
                'found_id': found_id,
                'lost_title': lost_item['title'],
                'found_title': found_item['title'],
                'lost_image': lost_item.get('image') or DEFAULT_PLACEHOLDER_IMAGE,
                'found_image': found_item.get('image') or DEFAULT_PLACEHOLDER_IMAGE,
                'score': scored['score'],
                'reasoning': scored['reasoning'],
                'signals': scored['signals'],
                'weights': scored['weights'],
            })

    if not match_trace:
        match_trace.append('No eligible opposite-type candidate records were available.')

    visual_note = ' with visual fingerprint' if image_meta else ''
    orchestrator.log_activity(
        item_id,
        'IntakeAgent',
        'intake',
        f"Accepted {item_type} report{visual_note}; extracted tags: {tags or 'none'}",
        commit=False,
    )
    for reasoning in match_trace:
        orchestrator.log_activity(
            item_id,
            'MatcherAgent',
            'candidate_match',
            reasoning,
            commit=False,
        )
    conn.commit()
    fresh_matches.sort(key=lambda entry: entry['score'], reverse=True)
    return item_id, intake_result, tags, fresh_matches


def _allocate_handover_code(
    conn: sqlite3.Connection,
    lost: Dict[str, Any],
    found: Dict[str, Any],
) -> Tuple[Optional[str], Optional[str], Optional[Dict[str, Dict[str, str]]]]:
    """Allocate a unique one-time handover code and persist recovery state."""
    cursor = conn.cursor()
    now_iso = datetime.now().isoformat(timespec='seconds')
    for _ in range(HANDOVER_CODE_MAX_RETRIES):
        code, location, notifications = recovery_workflow(lost, found)
        try:
            cursor.execute(
                'INSERT INTO handover_codes (code, created_at) VALUES (?, ?)',
                (code, now_iso),
            )
            break
        except sqlite3.IntegrityError:
            continue
    else:
        conn.rollback()
        return None, None, None

    cursor.execute(
        'UPDATE items SET handover_code = ?, recovery_location = ? WHERE id = ?',
        (code, location, lost['id']),
    )
    cursor.execute(
        'UPDATE items SET handover_code = ?, recovery_location = ? WHERE id = ?',
        (code, location, found['id']),
    )
    cursor.execute(
        'UPDATE matches SET status = ?, updated_at = ? WHERE lost_item_id = ? AND found_item_id = ?',
        (ItemStatus.VERIFIED_FOR_PICKUP.value, now_iso, lost['id'], found['id']),
    )
    orchestrator.log_activity(
        lost['id'],
        'RecoveryAgent',
        'handover',
        f'Pickup handover assigned at {location}.',
        commit=False,
    )
    orchestrator.log_notifications(
        lost['id'],
        location,
        lost['title'],
        found['title'],
        commit=False,
    )
    conn.commit()
    return code, location, notifications


@app.after_request
def apply_response_headers(response: Response) -> Response:
    """Apply Cache-Control policies and safe content-type headers."""
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    if request.path.startswith('/static/uploads/'):
        response.headers['Cache-Control'] = f'public, max-age={UPLOAD_CACHE_MAX_AGE}'
    elif request.path.startswith('/static/'):
        response.headers['Cache-Control'] = f'public, max-age={STATIC_CACHE_MAX_AGE}'
    elif request.path.startswith('/api/'):
        response.headers['Cache-Control'] = 'no-store'
    return response


@app.route('/')
def index() -> str:
    """Render the main Lost & Found Detective dashboard."""
    return render_template(
        'index.html',
        items=_fetch_public_items(),
        zones=CAMPUS_ZONES,
        mode_label=ai_mode_label(),
    )


@app.route('/api/items', methods=['GET'])
def api_items() -> Response:
    """Return all public item reports without hidden details or contacts."""
    return jsonify(_fetch_public_items())


@app.route('/api/stats', methods=['GET'])
def api_stats() -> Response:
    """Return aggregated dashboard counters via a single SQL query."""
    return jsonify(_fetch_stats())


@app.route('/api/dashboard', methods=['GET'])
def api_dashboard() -> Response:
    """Return items, ranked matches, bounded activity trace, and stats in one request."""
    return jsonify({
        'items': _fetch_public_items(),
        'matches': current_matches(),
        'trace': orchestrator.get_activity_trace(),
        'stats': _fetch_stats(),
    })


@app.route('/api/activity/<int:item_id>', methods=['GET'])
def api_activity(item_id: int) -> Response:
    """Return bounded agent activity trace entries for a specific item."""
    return jsonify(orchestrator.get_activity_trace(item_id))


@app.route('/api/activity', methods=['GET'])
def api_all_activity() -> Response:
    """Return the most recent bounded agent activity trace entries."""
    return jsonify(orchestrator.get_activity_trace())


@app.route('/api/notifications', methods=['GET'])
def api_notifications() -> Response:
    """Return bounded recent handover notifications without private codes."""
    return jsonify(orchestrator.get_recent_notifications(DEFAULT_NOTIFICATION_LIMIT))


@app.route('/api/intake', methods=['POST'])
def api_intake() -> Tuple[Response, int]:
    """Validate, fingerprint, persist, and match a new lost or found item report."""
    form = request.form.to_dict()
    validated, form_error = _validate_intake_form(form)
    if form_error is not None or validated is None:
        return form_error  # type: ignore[return-value]

    image_url, image_meta, vision_tags, image_error = _process_uploaded_image(
        request.files.get('image')
    )
    if image_error is not None:
        return image_error

    item_id, intake_result, tags, fresh_matches = _persist_intake_and_matches(
        validated,
        image_url,
        image_meta,
        vision_tags,
    )
    return jsonify({
        'id': item_id,
        'type': validated['type'],
        'title': intake_result['title'],
        'description': intake_result['description'],
        'location': intake_result['location'],
        'image': image_url,
        'tags': tags,
        'matches': fresh_matches,
    }), 201


@app.route('/api/match', methods=['POST'])
def api_match() -> Any:
    """Score a specific lost/found pair and log the MatcherAgent reasoning."""
    data = json_object()
    if data is None:
        return json_error('A JSON object is required.', 400)
    lost_id = data.get('lost_id')
    found_id = data.get('found_id')
    if not valid_item_id(lost_id) or not valid_item_id(found_id):
        return json_error('Lost and found IDs must be positive integers.', 400)

    conn = get_db()
    lost, found = _fetch_item_pair(conn, lost_id, found_id)
    if not lost or not found:
        return json_error('A valid lost/found pair is required.', 404)

    match = orchestrator.run_match(lost, found)
    if not match['skipped'] and not match['impossible'] and match['score'] >= MATCH_THRESHOLD:
        now_iso = datetime.now().isoformat(timespec='seconds')
        conn.execute(
            '''
            INSERT OR REPLACE INTO matches (
                lost_item_id, found_item_id, score, reasoning,
                signals_json, weights_json, status, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                lost_id,
                found_id,
                match['score'],
                match['reasoning'],
                json.dumps(match['signals']),
                json.dumps(match['weights']),
                ItemStatus.MATCH_FOUND.value,
                now_iso,
                now_iso,
            ),
        )
        conn.commit()
    return jsonify(match)


@app.route('/api/matches', methods=['GET'])
def api_matches() -> Response:
    """Return ranked active candidate matches via SQL JOIN."""
    return jsonify(current_matches())


@app.route('/api/verify/questions', methods=['POST'])
def api_verification_questions() -> Any:
    """Generate non-leaking verification prompts for a matched pair."""
    data = json_object()
    if data is None:
        return json_error('A JSON object is required.', 400)
    lost_id = data.get('lost_id')
    found_id = data.get('found_id')
    if not valid_item_id(lost_id) or not valid_item_id(found_id):
        return json_error('Lost and found IDs must be positive integers.', 400)

    conn = get_db()
    lost, found = _fetch_item_pair(conn, lost_id, found_id)
    if not lost or not found:
        return json_error('A valid lost/found pair is required.', 404)
    if lost['status'] in TERMINAL_ITEM_STATUSES or found['status'] in TERMINAL_ITEM_STATUSES:
        return json_error('This item pair is already verified or recovered.', 409)
    if found['verification_attempts'] >= MAX_VERIFICATION_ATTEMPTS:
        return json_error('Maximum ownership verification attempts reached.', 429)

    scored = match_items(lost, found)
    if scored['impossible'] or scored['score'] < MATCH_THRESHOLD:
        return json_error('These records do not meet the match threshold.', 409)

    now_iso = datetime.now().isoformat(timespec='seconds')
    conn.execute(
        'UPDATE items SET status = ? WHERE id IN (?, ?)',
        (ItemStatus.UNDER_VERIFICATION.value, lost_id, found_id),
    )
    conn.execute(
        'UPDATE matches SET status = ?, updated_at = ? WHERE lost_item_id = ? AND found_item_id = ?',
        (ItemStatus.UNDER_VERIFICATION.value, now_iso, lost_id, found_id),
    )
    orchestrator.log_activity(
        found_id,
        'VerifierAgent',
        'questions_generated',
        'Generated private-clue questions without disclosing answers.',
        commit=False,
    )
    conn.commit()
    return jsonify({'questions': generate_questions(found)})


@app.route('/api/verify', methods=['POST'])
def api_verify() -> Any:
    """Evaluate claimant answers against the found item's private clue with lockout protection."""
    data = json_object()
    if data is None:
        return json_error('A JSON object is required.', 400)
    lost_id = data.get('lost_id')
    found_id = data.get('found_id')
    if not valid_item_id(lost_id) or not valid_item_id(found_id):
        return json_error('Lost and found IDs must be positive integers.', 400)

    answers = data.get('answers', [])
    if not isinstance(answers, list) or not all(isinstance(answer, str) for answer in answers):
        return json_error('Answers must be a list of text.', 400)
    if (
        not MIN_ANSWERS_COUNT <= len(answers) <= MAX_ANSWERS_COUNT
        or any(not answer.strip() or len(answer) > MAX_ANSWER_LENGTH for answer in answers)
    ):
        return json_error('Provide two or three non-empty answers, each at most 300 characters.', 400)

    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    lost, found = _fetch_item_pair(conn, lost_id, found_id)
    if not lost or not found:
        conn.rollback()
        return json_error('A valid lost/found pair is required.', 404)
    if lost['status'] in TERMINAL_ITEM_STATUSES or found['status'] in TERMINAL_ITEM_STATUSES:
        conn.rollback()
        return json_error('This item pair is already verified or recovered.', 409)
    if (
        lost['status'] != ItemStatus.UNDER_VERIFICATION.value
        or found['status'] != ItemStatus.UNDER_VERIFICATION.value
    ):
        conn.rollback()
        return json_error('Generate verification questions before submitting answers.', 409)

    scored = match_items(lost, found)
    if scored['impossible'] or scored['score'] < MATCH_THRESHOLD:
        conn.rollback()
        return json_error('These records do not meet the match threshold.', 409)
    if found.get('verification_attempts', 0) >= MAX_VERIFICATION_ATTEMPTS:
        conn.rollback()
        return json_error('Maximum ownership verification attempts reached.', 429)

    status, confidence = evaluate_answers(found, answers)
    cursor = conn.execute(
        '''
        UPDATE items
        SET verification_attempts = verification_attempts + 1
        WHERE id = ? AND verification_attempts < ?
        ''',
        (found_id, MAX_VERIFICATION_ATTEMPTS),
    )
    if cursor.rowcount != 1:
        conn.rollback()
        return json_error('Maximum ownership verification attempts reached.', 429)

    if status == VerificationStatus.VERIFIED.value:
        now_iso = datetime.now().isoformat(timespec='seconds')
        conn.execute(
            'UPDATE items SET status = ? WHERE id IN (?, ?)',
            (ItemStatus.VERIFIED_FOR_PICKUP.value, lost_id, found_id),
        )
        conn.execute(
            'UPDATE matches SET status = ?, updated_at = ? WHERE lost_item_id = ? AND found_item_id = ?',
            (ItemStatus.VERIFIED_FOR_PICKUP.value, now_iso, lost_id, found_id),
        )

    orchestrator.log_activity(
        found_id,
        'VerifierAgent',
        'verify',
        f'Status: {status}, Confidence: {confidence:.2f}',
        commit=False,
    )
    conn.commit()
    return jsonify({'status': status, 'confidence': confidence})


@app.route('/api/recover', methods=['POST'])
def api_recover() -> Any:
    """Issue or retrieve a one-time handover code for a verified lost/found pair."""
    data = json_object()
    if data is None:
        return json_error('A JSON object is required.', 400)
    lost_id = data.get('lost_id')
    found_id = data.get('found_id')
    if not valid_item_id(lost_id) or not valid_item_id(found_id):
        return json_error('Lost and found IDs must be positive integers.', 400)

    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    lost, found = _fetch_item_pair(conn, lost_id, found_id)
    if not lost or not found:
        conn.rollback()
        return json_error('A valid lost/found pair is required.', 404)
    if lost['status'] == ItemStatus.RECOVERED.value or found['status'] == ItemStatus.RECOVERED.value:
        conn.rollback()
        return json_error('This item pair has already been recovered.', 409)

    if (
        lost['status'] == ItemStatus.VERIFIED_FOR_PICKUP.value
        and found['status'] == ItemStatus.VERIFIED_FOR_PICKUP.value
        and lost.get('handover_code')
        and lost['handover_code'] == found.get('handover_code')
    ):
        code = lost['handover_code']
        location = lost.get('recovery_location') or found.get('recovery_location')
        conn.rollback()
        notifications = {
            'lost_owner': {
                'message': (
                    f"Your item '{lost['title']}' is verified for pickup. "
                    f'Handover code: {code}. Meet at {location}.'
                ),
                'handover_code': code,
                'location': location,
            },
            'found_owner': {
                'message': (
                    f"A claimant is verified for '{found['title']}'. "
                    f'Handover code: {code}. Meet at {location}.'
                ),
                'handover_code': code,
                'location': location,
            },
        }
        return jsonify({'handover_code': code, 'location': location, 'notifications': notifications})

    if (
        lost['status'] != ItemStatus.VERIFIED_FOR_PICKUP.value
        or found['status'] != ItemStatus.VERIFIED_FOR_PICKUP.value
    ):
        conn.rollback()
        return json_error('Ownership must be verified before recovery.', 409)

    code, location, notifications = _allocate_handover_code(conn, lost, found)
    if code is None:
        return json_error('Could not allocate a unique handover code.', 503)
    return jsonify({'handover_code': code, 'location': location, 'notifications': notifications})


@app.route('/api/recovery/complete', methods=['POST'])
def api_complete_recovery() -> Any:
    """Validate and consume a one-time handover code, marking the pair RECOVERED."""
    data = json_object()
    if data is None:
        return json_error('A JSON object is required.', 400)
    code = data.get('handover_code', '')
    if not isinstance(code, str) or not _HANDOVER_CODE_RE.fullmatch(code):
        return json_error('A valid handover code is required.', 400)

    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    code_row = conn.execute(
        'SELECT consumed_at FROM handover_codes WHERE code = ?',
        (code,),
    ).fetchone()
    if not code_row or code_row['consumed_at'] is not None:
        conn.rollback()
        return json_error('Code is invalid, expired, or already used.', 404)

    rows = conn.execute(
        'SELECT id FROM items WHERE handover_code = ? AND status = ?',
        (code, ItemStatus.VERIFIED_FOR_PICKUP.value),
    ).fetchall()
    if len(rows) != 2:
        conn.rollback()
        return json_error('Code is invalid, expired, or already used.', 404)

    ids = [int(row['id']) for row in rows]
    now_iso = datetime.now().isoformat(timespec='seconds')
    cursor = conn.execute(
        'UPDATE handover_codes SET consumed_at = ? WHERE code = ? AND consumed_at IS NULL',
        (now_iso, code),
    )
    if cursor.rowcount != 1:
        conn.rollback()
        return json_error('Code is invalid, expired, or already used.', 404)

    conn.execute(
        'UPDATE items SET status = ?, handover_code = NULL WHERE id IN (?, ?)',
        (ItemStatus.RECOVERED.value, ids[0], ids[1]),
    )
    conn.execute(
        'UPDATE matches SET status = ?, updated_at = ? WHERE lost_item_id IN (?, ?) OR found_item_id IN (?, ?)',
        (ItemStatus.RECOVERED.value, now_iso, ids[0], ids[1], ids[0], ids[1]),
    )
    orchestrator.log_activity(
        ids[0],
        'RecoveryAgent',
        'recovered',
        'One-time handover code accepted; item pair marked recovered.',
        commit=False,
    )
    conn.commit()
    return jsonify({'status': ItemStatus.RECOVERED.value})


@app.route('/static/uploads/<path:filename>')
def uploaded_file(filename: str) -> Response:
    """Serve validated uploaded images safely from the configured upload folder."""
    if not allowed_file(filename):
        abort(403)
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


@app.errorhandler(413)
def too_large(_error: Exception) -> Tuple[Response, int]:
    """Return JSON 413 when payload exceeds the 2 MB limit."""
    return json_error('Request exceeds the 2 MB upload limit.', 413)


@app.errorhandler(400)
def bad_request(_error: Exception) -> Tuple[Response, int]:
    """Return JSON 400 for malformed requests."""
    return json_error('Malformed request.', 400)


@app.errorhandler(403)
def forbidden(_error: Exception) -> Tuple[Response, int]:
    """Return JSON 403 for forbidden resource access."""
    return json_error('This resource is not available.', 403)


@app.errorhandler(404)
def not_found(_error: Exception) -> Tuple[Response, int]:
    """Return JSON 404 for unknown routes."""
    return json_error('Resource not found.', 404)


@app.errorhandler(405)
def method_not_allowed(_error: Exception) -> Tuple[Response, int]:
    """Return JSON 405 for unsupported HTTP methods."""
    return json_error('Method not allowed for this resource.', 405)


@app.errorhandler(429)
def too_many_requests(_error: Exception) -> Tuple[Response, int]:
    """Return JSON 429 when verification attempts are locked."""
    return json_error('Too many requests.', 429)


@app.errorhandler(500)
def server_error(_error: Exception) -> Tuple[Response, int]:
    """Return JSON 500 for unexpected internal errors."""
    return json_error('Internal server error.', 500)


if __name__ == '__main__':
    app.run(debug=False)
