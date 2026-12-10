"""
Flask app for Lost & Found Detective
"""
import os
import re
import uuid
import json
import sqlite3
from datetime import datetime
from flask import Flask, render_template, request, jsonify, send_from_directory, abort
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
from PIL import Image, UnidentifiedImageError

load_dotenv()

from config import (UPLOAD_FOLDER, ALLOWED_EXTENSIONS, MAX_CONTENT_LENGTH, SECRET_KEY,
                    CAMPUS_ZONES, MATCH_THRESHOLD, MAX_IMAGE_PIXELS)
from database import init_db, get_db
from agents import orchestrator
from agents.intake_agent import analyze_image, gemini_vision_tags, sanitize_text
from agents.matcher_agent import match_items
from agents.verifier_agent import generate_questions

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH
app.secret_key = SECRET_KEY

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
init_db()

# --- Utility ---
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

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
    gemini_enabled = bool(os.getenv('GEMINI_API_KEY')) and os.getenv('APP_MODE', 'auto').lower() != 'local'
    mode_label = 'Gemini' if gemini_enabled else 'Local Fallback'
    return render_template('index.html', items=items, zones=CAMPUS_ZONES, mode_label=mode_label)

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

@app.route('/api/activity/<int:item_id>')
def api_activity(item_id):
    trace = orchestrator.get_activity_trace(item_id)
    return jsonify(trace)

@app.route('/api/activity')
def api_all_activity():
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT agent, action, reasoning, timestamp FROM activity_trace ORDER BY id DESC LIMIT 50')
    trace = [dict(row) for row in c.fetchall()]
    conn.close()
    return jsonify(trace)

@app.route('/api/intake', methods=['POST'])
def api_intake():
    form = request.form.to_dict()
    file = request.files.get('image')
    item_type = form.get('type', '')
    if item_type not in {'lost', 'found'}:
        return jsonify({'error': 'Type must be lost or found.'}), 400
    if not all(form.get(field, '').strip() for field in ('title', 'description', 'location')):
        return jsonify({'error': 'Title, description, and location are required.'}), 400
    if len(form['title']) > 80 or len(form['description']) > 500 or len(form['location']) > 80:
        return jsonify({'error': 'One or more fields exceed the allowed length.'}), 400
    try:
        item_timestamp = datetime.fromisoformat(form['timestamp']) if form.get('timestamp') else datetime.now()
    except ValueError:
        return jsonify({'error': 'Enter a valid event date and time.'}), 400
    contact = form.get('contact', '').strip()
    if contact and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', contact):
        return jsonify({'error': 'Enter a valid contact email.'}), 400

    image_url = ''
    image_meta = {}
    vision_tags = {}
    if file and file.filename:
        if not allowed_file(file.filename):
            return jsonify({'error': 'Unsupported image type.'}), 400
        safe_name = secure_filename(file.filename)
        if '.' not in safe_name:
            return jsonify({'error': 'Unsupported image filename.'}), 400
        extension = safe_name.rsplit('.', 1)[-1].lower()
        try:
            file.stream.seek(0)
            with Image.open(file.stream) as uploaded_image:
                if uploaded_image.width * uploaded_image.height > MAX_IMAGE_PIXELS:
                    return jsonify({'error': 'Image dimensions exceed the allowed limit.'}), 400
                uploaded_image.verify()
            file.stream.seek(0)
        except (UnidentifiedImageError, OSError, ValueError):
            return jsonify({'error': 'The uploaded file is not a valid image.'}), 400
        filename = f'{uuid.uuid4().hex}.{extension}'
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(file_path)
        image_meta = analyze_image(file_path)
        vision_tags = gemini_vision_tags(file_path)
        image_url = f'/static/uploads/{filename}'

    result = orchestrator.run_intake(form)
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
                      sanitize_text(form.get('private_clue', ''))[:200] if item_type == 'found' else '',
                    contact[:120]))
    item_id = cursor.lastrowid
    cursor.execute('SELECT * FROM items WHERE type=? AND id<>? AND status=?',
                   ('found' if item_type == 'lost' else 'lost', item_id, 'OPEN'))
    candidates = [dict(row) for row in cursor.fetchall()]
    created = {
        'id': item_id, 'type': item_type, 'description': result['description'],
        'location': result['location'], 'timestamp': item_timestamp.isoformat(timespec='minutes'),
        'tags': tags, 'image_meta': image_meta
    }
    created.update(title=result['title'], image=image_url)
    matches = []
    match_trace = []
    for candidate in candidates:
        lost_item, found_item = (created, candidate) if item_type == 'lost' else (candidate, created)
        scored = match_items(lost_item, found_item)
        match_trace.append(scored['reasoning'])
        if not scored['impossible'] and scored['score'] >= MATCH_THRESHOLD:
            matches.append({'item_id': candidate['id'], 'title': candidate['title'],
                            'score': scored['score'], 'reasoning': scored['reasoning']})
            cursor.execute('UPDATE items SET status=?, match_id=? WHERE id IN (?, ?)',
                           ('MATCH_FOUND', candidate['id'] if item_type == 'lost' else item_id,
                            item_id, candidate['id']))
    conn.commit()
    conn.close()
    for reasoning in match_trace:
        orchestrator.log_activity(item_id, 'MatcherAgent', 'candidate_match', reasoning)
    orchestrator.log_activity(item_id, 'IntakeAgent', 'intake',
                              f"Accepted {item_type} report; extracted tags: {tags or 'none'}")
    return jsonify({'id': item_id, 'type': item_type, 'title': result['title'],
                    'description': result['description'], 'location': result['location'],
                    'image': image_url, 'tags': tags, 'matches': matches}), 201

@app.route('/api/match', methods=['POST'])
def api_match():
    data = request.get_json(silent=True) or {}
    lost_id = data.get('lost_id')
    found_id = data.get('found_id')
    conn = get_db()
    c = conn.cursor()
    c.execute('SELECT * FROM items WHERE id=?', (lost_id,))
    lost_row = c.fetchone()
    c.execute('SELECT * FROM items WHERE id=?', (found_id,))
    found_row = c.fetchone()
    conn.close()
    if not lost_row or not found_row or lost_row['type'] != 'lost' or found_row['type'] != 'found':
        return jsonify({'error': 'A valid lost/found pair is required.'}), 400
    lost, found = dict(lost_row), dict(found_row)
    match = orchestrator.run_match(lost, found)
    return jsonify(match)

@app.route('/api/matches')
def api_matches():
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM items WHERE type='lost' AND status IN ('OPEN', 'MATCH_FOUND', 'UNDER_VERIFICATION')")
    lost_items = [dict(row) for row in c.fetchall()]
    c.execute("SELECT * FROM items WHERE type='found' AND status IN ('OPEN', 'MATCH_FOUND', 'UNDER_VERIFICATION')")
    found_items = [dict(row) for row in c.fetchall()]
    conn.close()
    matches = []
    for lost in lost_items:
        for found in found_items:
            scored = match_items(lost, found)
            if not scored['impossible'] and scored['score'] >= MATCH_THRESHOLD:
                matches.append({'lost_id': lost['id'], 'found_id': found['id'],
                                'lost_title': lost['title'], 'found_title': found['title'],
                                'score': scored['score'], 'reasoning': scored['reasoning'],
                                'signals': scored['signals'], 'weights': scored['weights']})
    return jsonify(matches)

@app.route('/api/verify/questions', methods=['POST'])
def api_verification_questions():
    data = request.get_json(silent=True) or {}
    lost_id = data.get('lost_id')
    found_id = data.get('found_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM items WHERE id=? AND type='lost'", (lost_id,))
    lost_row = c.fetchone()
    c.execute("SELECT * FROM items WHERE id=? AND type='found'", (found_id,))
    found_row = c.fetchone()
    if not lost_row or not found_row:
        conn.close()
        return jsonify({'error': 'A valid lost/found pair is required.'}), 404
    lost, found = dict(lost_row), dict(found_row)
    scored = match_items(lost, found)
    if scored['impossible'] or scored['score'] < MATCH_THRESHOLD:
        conn.close()
        return jsonify({'error': 'These records do not meet the match threshold.'}), 409
    c.execute("UPDATE items SET status='UNDER_VERIFICATION' WHERE id IN (?, ?)",
              (lost_id, found_id))
    conn.commit()
    conn.close()
    orchestrator.log_activity(found_id, 'VerifierAgent', 'questions_generated',
                              'Generated private-clue questions without disclosing answers.')
    return jsonify({'questions': generate_questions(found)})

@app.route('/api/verify', methods=['POST'])
def api_verify():
    data = request.get_json(silent=True) or {}
    lost_id = data.get('lost_id')
    found_id = data.get('found_id')
    answers = data.get('answers', [])
    if not isinstance(answers, list) or not all(isinstance(answer, str) for answer in answers):
        return jsonify({'error': 'Answers must be a list of text.'}), 400
    if len(answers) > 3 or any(len(answer) > 300 for answer in answers):
        return jsonify({'error': 'Answer count or length exceeds the allowed limit.'}), 400
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM items WHERE id=? AND type='lost'", (lost_id,))
    lost_row = c.fetchone()
    c.execute("SELECT * FROM items WHERE id=? AND type='found'", (found_id,))
    found_row = c.fetchone()
    if not lost_row or not found_row:
        conn.close()
        return jsonify({'error': 'A valid lost/found pair is required.'}), 400
    lost, found = dict(lost_row), dict(found_row)
    scored = match_items(lost, found)
    if scored['impossible'] or scored['score'] < MATCH_THRESHOLD:
        conn.close()
        return jsonify({'error': 'These records do not meet the match threshold.'}), 409
    if found.get('match_id') not in (None, lost['id']) and lost.get('match_id') != found['id']:
        conn.close()
        return jsonify({'error': 'These items are not a recorded match.'}), 409
    attempts = found.get('verification_attempts', 0)
    result = orchestrator.run_verification(found, answers, attempts)
    if result['status'] != 'LOCKED':
        c.execute('UPDATE items SET verification_attempts = verification_attempts + 1 WHERE id=?', (found_id,))
        if result['status'] == 'VERIFIED':
            c.execute("UPDATE items SET status='VERIFIED_FOR_PICKUP' WHERE id IN (?, ?)",
                      (lost_id, found_id))
        conn.commit()
    conn.close()
    return jsonify(result)

@app.route('/api/recover', methods=['POST'])
def api_recover():
    data = request.get_json(silent=True) or {}
    lost_id = data.get('lost_id')
    found_id = data.get('found_id')
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM items WHERE id=? AND type='lost'", (lost_id,))
    lost_row = c.fetchone()
    c.execute("SELECT * FROM items WHERE id=? AND type='found'", (found_id,))
    found_row = c.fetchone()
    if not lost_row or not found_row:
        conn.close()
        return jsonify({'error': 'A valid lost/found pair is required.'}), 400
    lost, found = dict(lost_row), dict(found_row)
    if lost['status'] != 'VERIFIED_FOR_PICKUP' or found['status'] != 'VERIFIED_FOR_PICKUP':
        conn.close()
        return jsonify({'error': 'Ownership must be verified before recovery.'}), 409
    for _ in range(20):
        code, location, notifications = orchestrator.run_recovery(lost, found)
        try:
            c.execute('INSERT INTO handover_codes (code, created_at) VALUES (?, ?)',
                      (code, datetime.now().isoformat(timespec='seconds')))
            break
        except sqlite3.IntegrityError:
            continue
    else:
        conn.close()
        return jsonify({'error': 'Could not allocate a unique handover code.'}), 503
    # Update status
    c.execute('UPDATE items SET handover_code=?, recovery_location=? WHERE id=?', (code, location, lost_id))
    c.execute('UPDATE items SET handover_code=?, recovery_location=? WHERE id=?', (code, location, found_id))
    conn.commit()
    conn.close()
    return jsonify({'handover_code': code, 'location': location, 'notifications': notifications})

@app.route('/api/recovery/complete', methods=['POST'])
def api_complete_recovery():
    data = request.get_json(silent=True) or {}
    code = data.get('handover_code', '')
    if not isinstance(code, str) or not re.fullmatch(r'LFD-[0-9]{4}', code):
        return jsonify({'error': 'A valid handover code is required.'}), 400
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('SELECT consumed_at FROM handover_codes WHERE code=?', (code,))
    code_row = cursor.fetchone()
    if not code_row or code_row['consumed_at'] is not None:
        conn.close()
        return jsonify({'error': 'Code is invalid, expired, or already used.'}), 404
    cursor.execute("SELECT id FROM items WHERE handover_code=? AND status='VERIFIED_FOR_PICKUP'", (code,))
    rows = cursor.fetchall()
    if len(rows) != 2:
        conn.close()
        return jsonify({'error': 'Code is invalid, expired, or already used.'}), 404
    ids = [row['id'] for row in rows]
    cursor.execute("UPDATE items SET status='RECOVERED', handover_code=NULL WHERE id IN (?, ?)", ids)
    cursor.execute('UPDATE handover_codes SET consumed_at=? WHERE code=? AND consumed_at IS NULL',
                   (datetime.now().isoformat(timespec='seconds'), code))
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
    return 'File too large', 413

@app.errorhandler(400)
def bad_request(e):
    return 'Bad request', 400

@app.errorhandler(404)
def not_found(e):
    return 'Not found', 404

@app.errorhandler(500)
def server_error(e):
    return 'Internal server error', 500

if __name__ == '__main__':
    app.run(debug=False)
