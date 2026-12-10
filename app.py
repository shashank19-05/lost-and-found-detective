"""
Flask app for Lost & Found Detective
"""
import os
import re
import uuid
import json
import sqlite3
from datetime import datetime, timedelta
from flask import Flask, render_template, request, jsonify, send_from_directory, abort
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
from PIL import Image, UnidentifiedImageError

load_dotenv()

from config import (UPLOAD_FOLDER, ALLOWED_EXTENSIONS, MAX_CONTENT_LENGTH, SECRET_KEY,
                    CAMPUS_ZONES, MATCH_THRESHOLD, MAX_IMAGE_PIXELS,
                    MAX_VERIFICATION_ATTEMPTS)
from database import init_db, get_db
from agents import orchestrator
from agents.intake_agent import analyze_image, gemini_vision_tags, sanitize_text
from agents.matcher_agent import match_items
from agents.verifier_agent import evaluate_answers, generate_questions
from agents.recovery_agent import recovery_workflow

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH
app.secret_key = SECRET_KEY

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
init_db()

# --- Utility ---
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def json_error(message, status):
    return jsonify({'error': message, 'status': status}), status

def json_object():
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else None

def valid_item_id(value):
    return type(value) is int and value > 0

def ai_mode_label():
    gemini_enabled = bool(os.getenv('GEMINI_API_KEY')) and os.getenv('APP_MODE', 'auto').lower() != 'local'
    return 'Gemini AI' if gemini_enabled else 'Local Detective Engine'

def current_matches():
    conn = get_db()
    cursor = conn.cursor()
    active_statuses = ('OPEN', 'MATCH_FOUND', 'UNDER_VERIFICATION')
    cursor.execute("SELECT * FROM items WHERE type='lost' AND status IN (?, ?, ?)", active_statuses)
    lost_items = [dict(row) for row in cursor.fetchall()]
    cursor.execute("SELECT * FROM items WHERE type='found' AND status IN (?, ?, ?)", active_statuses)
    found_items = [dict(row) for row in cursor.fetchall()]
    conn.close()
    matches = []
    for lost in lost_items:
        for found in found_items:
            scored = match_items(lost, found)
            if not scored['impossible'] and scored['score'] >= MATCH_THRESHOLD:
                matches.append({
                    'lost_id': lost['id'], 'found_id': found['id'],
                    'lost_title': lost['title'], 'found_title': found['title'],
                    'lost_image': lost.get('image') or '/static/images/item-placeholder.svg',
                    'found_image': found.get('image') or '/static/images/item-placeholder.svg',
                    'score': scored['score'], 'reasoning': scored['reasoning'],
                    'signals': scored['signals'], 'weights': scored['weights']
                })
    matches.sort(key=lambda match: match['score'], reverse=True)
    return matches
# --- Routes ---
@app.route('/')
def index():
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT * FROM items ORDER BY timestamp DESC')
    items = [dict(row) for row in c.fetchall()]
    conn.close()
    # Never expose hidden_detail or contact unless verified
    for item in items:
        item.pop('hidden_detail', None)
        item.pop('contact', None)
        item.pop('handover_code', None)
    return render_template('index.html', items=items, zones=CAMPUS_ZONES,
                           mode_label=ai_mode_label())

@app.route('/api/items', methods=['GET'])
def api_items():
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT * FROM items ORDER BY timestamp DESC')
    items = [dict(row) for row in c.fetchall()]
    conn.close()
    for item in items:
        item.pop('hidden_detail', None)
        item.pop('contact', None)
        item.pop('handover_code', None)
    return jsonify(items)

@app.route('/api/stats')
def api_stats():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('''
        SELECT
            SUM(CASE WHEN type='lost' THEN 1 ELSE 0 END) AS total_lost,
            SUM(CASE WHEN type='found' THEN 1 ELSE 0 END) AS total_found,
            SUM(CASE WHEN status='VERIFIED_FOR_PICKUP' AND type='found' THEN 1 ELSE 0 END) AS verified,
            SUM(CASE WHEN status='RECOVERED' AND type='found' THEN 1 ELSE 0 END) AS recovered
        FROM items
    ''')
    row = cursor.fetchone()
    conn.close()
    return jsonify({
        'total_lost': row['total_lost'] or 0,
        'total_found': row['total_found'] or 0,
        'active_matches': len(current_matches()),
        'verified': row['verified'] or 0,
        'recovered': row['recovered'] or 0,
        'ai_mode': ai_mode_label()
    })

@app.route('/api/activity/<int:item_id>')
def api_activity(item_id):
    trace = orchestrator.get_activity_trace(item_id)
    return jsonify(trace)

@app.route('/api/activity')
def api_all_activity():
    conn = get_db()
    c = conn.cursor()
    c.execute('''
        SELECT agent, action, reasoning, timestamp
        FROM (
            SELECT id, agent, action, reasoning, timestamp
            FROM activity_trace
            ORDER BY id DESC
            LIMIT 50
        ) recent_activity
        ORDER BY id ASC
    ''')
    trace = [dict(row) for row in c.fetchall()]
    conn.close()
    return jsonify(trace)

@app.route('/api/intake', methods=['POST'])
def api_intake():
    form = request.form.to_dict()
    file = request.files.get('image')
    item_type = form.get('type', '')
    if item_type not in {'lost', 'found'}:
        return json_error('Type must be lost or found.', 400)
    normalized = {
        field: sanitize_text(form.get(field, '').strip())
        for field in ('title', 'description', 'location')
    }
    if not all(normalized.values()):
        return json_error('Title, description, and location are required.', 400)
    if (len(normalized['title']) > 80 or len(normalized['description']) > 500
            or len(normalized['location']) > 80):
        return json_error('One or more fields exceed the allowed length.', 400)
    private_clue = sanitize_text(form.get('private_clue', '').strip())
    if item_type == 'found' and not private_clue:
        return json_error('Found reports require a private ownership clue.', 400)
    if len(private_clue) > 200:
        return json_error('The private clue exceeds the 200 character limit.', 400)
    try:
        raw_timestamp = form.get('timestamp', '').strip()
        if len(raw_timestamp) > 35:
            raise ValueError
        item_timestamp = datetime.fromisoformat(raw_timestamp) if raw_timestamp else datetime.now()
        comparison_now = datetime.now(item_timestamp.tzinfo) if item_timestamp.tzinfo else datetime.now()
        if item_timestamp > comparison_now + timedelta(minutes=5):
            return json_error('Event time cannot be in the future.', 400)
        if item_timestamp.tzinfo:
            item_timestamp = item_timestamp.astimezone().replace(tzinfo=None)
    except ValueError:
        return json_error('Enter a valid event date and time.', 400)
    contact = form.get('contact', '').strip()
    if len(contact) > 120:
        return json_error('Contact email exceeds the 120 character limit.', 400)
    if contact and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', contact):
        return json_error('Enter a valid contact email.', 400)

    image_url = ''
    image_meta = {}
    vision_tags = {}
    if file and file.filename:
        if not allowed_file(file.filename):
            return json_error('Unsupported image type.', 400)
        safe_name = secure_filename(file.filename)
        if '.' not in safe_name:
            return json_error('Unsupported image filename.', 400)
        extension = safe_name.rsplit('.', 1)[-1].lower()
        try:
            file.stream.seek(0)
            with Image.open(file.stream) as uploaded_image:
                if uploaded_image.width * uploaded_image.height > MAX_IMAGE_PIXELS:
                    return json_error('Image dimensions exceed the allowed limit.', 400)
                uploaded_image.verify()
            file.stream.seek(0)
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            return json_error('The uploaded file is not a valid image.', 400)
        filename = f'{uuid.uuid4().hex}.{extension}'
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(file_path)
        image_meta = analyze_image(file_path)
        vision_tags = gemini_vision_tags(file_path)
        image_url = f'/static/uploads/{filename}'

    intake_form = {**form, **normalized, 'private_clue': private_clue}
    result = orchestrator.run_intake(intake_form)
    tags = {**result['tags'], **vision_tags}
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO items (type, title, description, category, color, brand, location,
                           timestamp, image, image_meta, hidden_detail, contact)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (item_type, result['title'], result['description'], tags.get('category'),
          tags.get('color'), tags.get('brand'), result['location'],
          item_timestamp.isoformat(timespec='minutes'), image_url, json.dumps(image_meta),
          private_clue[:200] if item_type == 'found' else '', contact[:120]))
    item_id = cursor.lastrowid
    candidate_statuses = ('OPEN', 'MATCH_FOUND', 'UNDER_VERIFICATION')
    cursor.execute('''
        SELECT * FROM items
        WHERE type=? AND id<>? AND status IN (?, ?, ?)
    ''', ('found' if item_type == 'lost' else 'lost', item_id, *candidate_statuses))
    candidates = [dict(row) for row in cursor.fetchall()]
    created = {
        'id': item_id, 'type': item_type, 'description': result['description'],
        'location': result['location'], 'timestamp': item_timestamp.isoformat(timespec='minutes'),
        'tags': tags, 'image_meta': image_meta
    }
    created.update(title=result['title'], image=image_url)
    match_trace = []
    for candidate in candidates:
        lost_item, found_item = (created, candidate) if item_type == 'lost' else (candidate, created)
        scored = match_items(lost_item, found_item)
        match_trace.append(
            f"Compared {lost_item['title']} with {found_item['title']}; {scored['reasoning']}"
        )
        if not scored['impossible'] and scored['score'] >= MATCH_THRESHOLD:
            lost_id = item_id if item_type == 'lost' else candidate['id']
            found_id = candidate['id'] if item_type == 'lost' else item_id
            cursor.execute("UPDATE items SET status='MATCH_FOUND', match_id=? WHERE id=? AND status='OPEN'",
                           (found_id, lost_id))
            cursor.execute("UPDATE items SET status='MATCH_FOUND', match_id=? WHERE id=? AND status='OPEN'",
                           (lost_id, found_id))
    conn.commit()
    conn.close()
    if not match_trace:
        match_trace.append('No eligible opposite-type candidate records were available.')
    orchestrator.log_activity(item_id, 'IntakeAgent', 'intake',
                              f"Accepted {item_type} report; extracted tags: {tags or 'none'}")
    for reasoning in match_trace:
        orchestrator.log_activity(item_id, 'MatcherAgent', 'candidate_match', reasoning)
    fresh_matches = [
        match for match in current_matches()
        if item_id in (match['lost_id'], match['found_id'])
    ]
    return jsonify({'id': item_id, 'type': item_type, 'title': result['title'],
                    'description': result['description'], 'location': result['location'],
                    'image': image_url, 'tags': tags, 'matches': fresh_matches}), 201

@app.route('/api/match', methods=['POST'])
def api_match():
    data = json_object()
    if data is None:
        return json_error('A JSON object is required.', 400)
    lost_id = data.get('lost_id')
    found_id = data.get('found_id')
    if not valid_item_id(lost_id) or not valid_item_id(found_id):
        return json_error('Lost and found IDs must be positive integers.', 400)
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT * FROM items WHERE id=?', (lost_id,))
    lost_row = c.fetchone()
    c.execute('SELECT * FROM items WHERE id=?', (found_id,))
    found_row = c.fetchone()
    conn.close()
    if not lost_row or not found_row or lost_row['type'] != 'lost' or found_row['type'] != 'found':
        return json_error('A valid lost/found pair is required.', 404)
    lost, found = dict(lost_row), dict(found_row)
    match = orchestrator.run_match(lost, found)
    return jsonify(match)

@app.route('/api/matches')
def api_matches():
    return jsonify(current_matches())

@app.route('/api/verify/questions', methods=['POST'])
def api_verification_questions():
    data = json_object()
    if data is None:
        return json_error('A JSON object is required.', 400)
    lost_id = data.get('lost_id')
    found_id = data.get('found_id')
    if not valid_item_id(lost_id) or not valid_item_id(found_id):
        return json_error('Lost and found IDs must be positive integers.', 400)
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM items WHERE id=? AND type='lost'", (lost_id,))
    lost_row = c.fetchone()
    c.execute("SELECT * FROM items WHERE id=? AND type='found'", (found_id,))
    found_row = c.fetchone()
    if not lost_row or not found_row:
        conn.close()
        return json_error('A valid lost/found pair is required.', 404)
    lost, found = dict(lost_row), dict(found_row)
    terminal_statuses = {'VERIFIED_FOR_PICKUP', 'RECOVERED'}
    if lost['status'] in terminal_statuses or found['status'] in terminal_statuses:
        conn.close()
        return json_error('This item pair is already verified or recovered.', 409)
    if found['verification_attempts'] >= MAX_VERIFICATION_ATTEMPTS:
        conn.close()
        return json_error('Maximum ownership verification attempts reached.', 429)
    scored = match_items(lost, found)
    if scored['impossible'] or scored['score'] < MATCH_THRESHOLD:
        conn.close()
        return json_error('These records do not meet the match threshold.', 409)
    c.execute("UPDATE items SET status='UNDER_VERIFICATION' WHERE id IN (?, ?)",
              (lost_id, found_id))
    conn.commit()
    conn.close()
    orchestrator.log_activity(found_id, 'VerifierAgent', 'questions_generated',
                              'Generated private-clue questions without disclosing answers.')
    return jsonify({'questions': generate_questions(found)})

@app.route('/api/verify', methods=['POST'])
def api_verify():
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
    if not 2 <= len(answers) <= 3 or any(not answer.strip() or len(answer) > 300 for answer in answers):
        return json_error('Provide two or three non-empty answers, each at most 300 characters.', 400)
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    c = conn.cursor()
    c.execute("SELECT * FROM items WHERE id=? AND type='lost'", (lost_id,))
    lost_row = c.fetchone()
    c.execute("SELECT * FROM items WHERE id=? AND type='found'", (found_id,))
    found_row = c.fetchone()
    if not lost_row or not found_row:
        conn.rollback()
        conn.close()
        return json_error('A valid lost/found pair is required.', 404)
    lost, found = dict(lost_row), dict(found_row)
    terminal_statuses = {'VERIFIED_FOR_PICKUP', 'RECOVERED'}
    if lost['status'] in terminal_statuses or found['status'] in terminal_statuses:
        conn.rollback()
        conn.close()
        return json_error('This item pair is already verified or recovered.', 409)
    if lost['status'] != 'UNDER_VERIFICATION' or found['status'] != 'UNDER_VERIFICATION':
        conn.rollback()
        conn.close()
        return json_error('Generate verification questions before submitting answers.', 409)
    scored = match_items(lost, found)
    if scored['impossible'] or scored['score'] < MATCH_THRESHOLD:
        conn.rollback()
        conn.close()
        return json_error('These records do not meet the match threshold.', 409)
    attempts = found.get('verification_attempts', 0)
    if attempts >= MAX_VERIFICATION_ATTEMPTS:
        conn.rollback()
        conn.close()
        return json_error('Maximum ownership verification attempts reached.', 429)
    status, confidence = evaluate_answers(found, answers)
    c.execute('''UPDATE items SET verification_attempts=verification_attempts + 1
                 WHERE id=? AND verification_attempts < ?''',
              (found_id, MAX_VERIFICATION_ATTEMPTS))
    if c.rowcount != 1:
        conn.rollback()
        conn.close()
        return json_error('Maximum ownership verification attempts reached.', 429)
    if status == 'VERIFIED':
        c.execute("UPDATE items SET status='VERIFIED_FOR_PICKUP' WHERE id IN (?, ?)",
                  (lost_id, found_id))
    conn.commit()
    conn.close()
    orchestrator.log_activity(found_id, 'VerifierAgent', 'verify',
                              f'Status: {status}, Confidence: {confidence:.2f}')
    return jsonify({'status': status, 'confidence': confidence})

@app.route('/api/recover', methods=['POST'])
def api_recover():
    data = json_object()
    if data is None:
        return json_error('A JSON object is required.', 400)
    lost_id = data.get('lost_id')
    found_id = data.get('found_id')
    if not valid_item_id(lost_id) or not valid_item_id(found_id):
        return json_error('Lost and found IDs must be positive integers.', 400)
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    c = conn.cursor()
    c.execute("SELECT * FROM items WHERE id=? AND type='lost'", (lost_id,))
    lost_row = c.fetchone()
    c.execute("SELECT * FROM items WHERE id=? AND type='found'", (found_id,))
    found_row = c.fetchone()
    if not lost_row or not found_row:
        conn.close()
        return json_error('A valid lost/found pair is required.', 404)
    lost, found = dict(lost_row), dict(found_row)
    if lost['status'] == 'RECOVERED' or found['status'] == 'RECOVERED':
        conn.close()
        return json_error('This item pair has already been recovered.', 409)
    if (lost['status'] == 'VERIFIED_FOR_PICKUP' and found['status'] == 'VERIFIED_FOR_PICKUP'
            and lost.get('handover_code') and lost['handover_code'] == found.get('handover_code')):
        code = lost['handover_code']
        location = lost.get('recovery_location') or found.get('recovery_location')
        notifications = {
            'lost_owner': {'message': f"Your item '{lost['title']}' is verified for pickup. Handover code: {code}. Meet at {location}.",
                           'handover_code': code, 'location': location},
            'found_owner': {'message': f"A claimant is verified for '{found['title']}'. Handover code: {code}. Meet at {location}.",
                            'handover_code': code, 'location': location}
        }
        conn.close()
        return jsonify({'handover_code': code, 'location': location, 'notifications': notifications})
    if lost['status'] != 'VERIFIED_FOR_PICKUP' or found['status'] != 'VERIFIED_FOR_PICKUP':
        conn.close()
        return json_error('Ownership must be verified before recovery.', 409)
    for _ in range(20):
        code, location, notifications = recovery_workflow(lost, found)
        try:
            c.execute('INSERT INTO handover_codes (code, created_at) VALUES (?, ?)',
                      (code, datetime.now().isoformat(timespec='seconds')))
            break
        except sqlite3.IntegrityError:
            continue
    else:
        conn.rollback()
        conn.close()
        return json_error('Could not allocate a unique handover code.', 503)
    c.execute('UPDATE items SET handover_code=?, recovery_location=? WHERE id=?', (code, location, lost_id))
    c.execute('UPDATE items SET handover_code=?, recovery_location=? WHERE id=?', (code, location, found_id))
    conn.commit()
    conn.close()
    orchestrator.log_activity(lost_id, 'RecoveryAgent', 'handover',
                              f'Pickup handover assigned at {location}.')
    return jsonify({'handover_code': code, 'location': location, 'notifications': notifications})

@app.route('/api/recovery/complete', methods=['POST'])
def api_complete_recovery():
    data = json_object()
    if data is None:
        return json_error('A JSON object is required.', 400)
    code = data.get('handover_code', '')
    if not isinstance(code, str) or not re.fullmatch(r'LFD-[0-9]{4}', code):
        return json_error('A valid handover code is required.', 400)
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    cursor = conn.cursor()
    cursor.execute('SELECT consumed_at FROM handover_codes WHERE code=?', (code,))
    code_row = cursor.fetchone()
    if not code_row or code_row['consumed_at'] is not None:
        conn.rollback()
        conn.close()
        return json_error('Code is invalid, expired, or already used.', 404)
    cursor.execute("SELECT id FROM items WHERE handover_code=? AND status='VERIFIED_FOR_PICKUP'", (code,))
    rows = cursor.fetchall()
    if len(rows) != 2:
        conn.rollback()
        conn.close()
        return json_error('Code is invalid, expired, or already used.', 404)
    ids = [row['id'] for row in rows]
    cursor.execute('UPDATE handover_codes SET consumed_at=? WHERE code=? AND consumed_at IS NULL',
                   (datetime.now().isoformat(timespec='seconds'), code))
    if cursor.rowcount != 1:
        conn.rollback()
        conn.close()
        return json_error('Code is invalid, expired, or already used.', 404)
    cursor.execute("UPDATE items SET status='RECOVERED', handover_code=NULL WHERE id IN (?, ?)", ids)
    conn.commit()
    conn.close()
    orchestrator.log_activity(ids[0], 'RecoveryAgent', 'recovered',
                              'One-time handover code accepted; item pair marked recovered.')
    return jsonify({'status': 'RECOVERED'})

@app.route('/static/uploads/<path:filename>')
def uploaded_file(filename):
    # Only serve images, never .py or .env
    if not allowed_file(filename):
        abort(403)
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

@app.errorhandler(413)
def too_large(e):
    return json_error('Request exceeds the 2 MB upload limit.', 413)

@app.errorhandler(400)
def bad_request(e):
    return json_error('Malformed request.', 400)

@app.errorhandler(403)
def forbidden(e):
    return json_error('This resource is not available.', 403)

@app.errorhandler(404)
def not_found(e):
    return json_error('Resource not found.', 404)

@app.errorhandler(405)
def method_not_allowed(e):
    return json_error('Method not allowed for this resource.', 405)

@app.errorhandler(429)
def too_many_requests(e):
    return json_error('Too many requests.', 429)

@app.errorhandler(500)
def server_error(e):
    return json_error('Internal server error.', 500)

if __name__ == '__main__':
    app.run(debug=False)
