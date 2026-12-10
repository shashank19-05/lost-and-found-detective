import pytest
from app import app
import database
import io

def test_xss_sanitization(tmp_path, monkeypatch):
    monkeypatch.setattr(database, 'DB_PATH', str(tmp_path / 'xss.db'))
    database.init_db()
    client = app.test_client()
    data = {
        'type': 'lost',
        'title': '<script>alert(1)</script>',
        'description': '<b>desc</b>',
        'location': 'Library'
    }
    rv = client.post('/api/intake', data=data)
    assert b'<script>' not in rv.data
    assert b'<b>' not in rv.data
    assert b'alert(1)' not in rv.data

def test_hidden_detail_not_exposed():
    client = app.test_client()
    rv = client.get('/api/items')
    assert b'hidden_detail' not in rv.data
    assert b'contact' not in rv.data
    assert b'hidden_detail' not in client.get('/').data

def test_invalid_file_upload():
    client = app.test_client()
    data = {
        'type': 'lost',
        'title': 'Test',
        'description': 'desc',
        'location': 'Library'
    }
    data['image'] = (io.BytesIO(b'notanimage'), 'test.png')
    rv = client.post('/api/intake', data=data, content_type='multipart/form-data')
    assert rv.status_code == 400

def test_oversized_upload_returns_json_413():
    client = app.test_client()
    data = {
        'type': 'lost', 'title': 'Large photo', 'description': 'oversized photo test',
        'location': 'Library', 'image': (io.BytesIO(b'x' * (2 * 1024 * 1024 + 1)), 'large.png')
    }
    response = client.post('/api/intake', data=data, content_type='multipart/form-data')
    assert response.status_code == 413
    assert response.is_json
    assert response.get_json()['status'] == 413

def test_non_object_json_payloads_return_400():
    client = app.test_client()
    routes = ['/api/match', '/api/verify/questions', '/api/verify',
              '/api/recover', '/api/recovery/complete']
    for route in routes:
        response = client.post(route, json=['not', 'an', 'object'])
        assert response.status_code == 400
        assert response.is_json

def test_invalid_and_empty_intake_fields_return_json_errors():
    client = app.test_client()
    invalid_requests = [
        {},
        {'type': 'lost', 'title': '', 'description': 'item', 'location': 'Library'},
        {'type': 'lost', 'title': 'item', 'description': 'item', 'location': 'Library',
         'timestamp': 'not-a-time'},
        {'type': 'lost', 'title': 'item', 'description': 'item', 'location': 'Library',
         'timestamp': '2999-01-01T10:00'},
        {'type': 'found', 'title': 'item', 'description': 'item', 'location': 'Library'}
    ]
    for data in invalid_requests:
        response = client.post('/api/intake', data=data)
        assert response.status_code == 400
        assert response.is_json
        assert 'error' in response.get_json()

def test_unknown_routes_return_json_errors():
    response = app.test_client().get('/api/not-a-route')
    assert response.status_code == 404
    assert response.is_json
    assert response.get_json()['status'] == 404

def test_demo_seed_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(database, 'DB_PATH', str(tmp_path / 'seed.db'))
    database.init_db()
    client = app.test_client()
    items = client.get('/api/items').get_json()
    matches = client.get('/api/matches').get_json()
    assert len(items) == 8
    assert len(matches) == 4
    assert sum(match['score'] >= 65 for match in matches) == 3
    assert all(match['signals']['image'] > 0 for match in matches)
    assert any(match['found_title'] == 'Calculator Near Lecture Hall' for match in matches)
    expected_images = {
        'Wireless Earbuds': 'seed_0.svg',
        'Water Bottle': 'seed_1.svg',
        'Scientific Calculator': 'seed_2.svg',
        'Earbuds in Black Case': 'seed_3.svg',
        'Black Water Bottle': 'seed_4.svg',
        'Calculator': 'seed_5.svg',
        'Calculator Near Lecture Hall': 'seed_6.svg',
        'Glasses Case': 'seed_7.svg',
    }
    assert {item['title']: item['image'].rsplit('/', 1)[-1] for item in items} == expected_images
    trace = client.get('/api/activity').get_json()
    assert len(trace) == 4
    assert [entry['agent'] for entry in trace] == [
        'IntakeAgent', 'MatcherAgent', 'MatcherAgent', 'MatcherAgent'
    ]
    assert [entry['agent'] for entry in trace].count('IntakeAgent') == 1
    assert [entry['agent'] for entry in trace].count('MatcherAgent') == 3
    assert 'hidden_detail' not in str(trace)
    assert 'Math Club' not in str(trace)
    stats = client.get('/api/stats').get_json()
    assert stats['total_lost'] == 3
    assert stats['total_found'] == 5
    assert stats['active_matches'] == 4
    assert stats['ai_mode'] in {'Gemini AI', 'Local Detective Engine'}
    impossible = client.post('/api/match', json={'lost_id': 3, 'found_id': 8}).get_json()
    assert impossible['impossible'] is True
    assert impossible['score'] == 0

def test_verification_attempts_lock_out(tmp_path, monkeypatch):
    monkeypatch.setattr(database, 'DB_PATH', str(tmp_path / 'lockout.db'))
    database.init_db()
    client = app.test_client()
    lost_response = client.post('/api/intake', data={
        'type': 'lost', 'title': 'Keychain', 'description': 'red keychain with star charm',
        'location': 'Library'
    })
    found_response = client.post('/api/intake', data={
        'type': 'found', 'title': 'Keychain', 'description': 'red keychain with star charm',
        'location': 'Library', 'private_clue': 'tiny silver star charm'
    })
    lost_id = lost_response.get_json()['id']
    found_id = found_response.get_json()['id']
    questions = client.post('/api/verify/questions', json={
        'lost_id': lost_id, 'found_id': found_id
    })
    assert questions.status_code == 200

    for attempt in range(3):
        response = client.post('/api/verify', json={
            'lost_id': lost_id, 'found_id': found_id, 'answers': ['incorrect', 'response']
        })
        assert response.get_json()['status'] == 'REJECTED'
    locked = client.post('/api/verify', json={
        'lost_id': lost_id, 'found_id': found_id, 'answers': ['silver', 'star']
    })
    assert locked.status_code == 429
    assert locked.get_json()['status'] == 429
    assert 'error' in locked.get_json()

def test_end_to_end_workflow(tmp_path, monkeypatch):
    monkeypatch.setattr(database, 'DB_PATH', str(tmp_path / 'workflow.db'))
    database.init_db()
    client = app.test_client()
    # Intake lost
    lost = {'type':'lost','title':'TestLost','description':'blue triangle keychain','location':'Library'}
    rv = client.post('/api/intake', data=lost)
    assert rv.status_code == 201
    lost_id = rv.get_json()['id']
    # Intake found
    found = {'type':'found','title':'TestFound','description':'blue triangle keychain','location':'Library',
             'private_clue':'blue triangle sticker', 'contact':'owner@example.test'}
    rv = client.post('/api/intake', data=found)
    assert rv.status_code == 201
    found_id = rv.get_json()['id']
    immediate_matches = rv.get_json()['matches']
    assert any(match['lost_id'] == lost_id and match['found_id'] == found_id
               for match in immediate_matches)
    # Match
    rv = client.post('/api/match', json={'lost_id':lost_id,'found_id':found_id})
    assert rv.status_code == 200
    rv = client.post('/api/verify/questions', json={'lost_id':lost_id,'found_id':found_id})
    assert rv.status_code == 200
    assert b'blue triangle sticker' not in rv.data
    trace = client.get(f'/api/activity/{found_id}').get_json()
    assert [entry['agent'] for entry in trace[:2]] == ['IntakeAgent', 'MatcherAgent']
    assert any('TestLost' in entry['reasoning'] and 'TestFound' in entry['reasoning']
               for entry in trace if entry['agent'] == 'MatcherAgent')
    assert 'blue triangle sticker' not in str(trace)
    assert 'owner@example.test' not in str(trace)
    assert 'blue triangle sticker' not in client.get('/api/items').get_data(as_text=True)
    assert 'owner@example.test' not in client.get('/api/items').get_data(as_text=True)
    assert any(match['lost_id'] == lost_id and match['found_id'] == found_id
               for match in client.get('/api/matches').get_json())
    # Verify
    rv = client.post('/api/verify', json={'lost_id':lost_id,'found_id':found_id,
                                          'answers':['blue','triangle']})
    assert rv.status_code == 200
    assert rv.get_json()['status'] == 'VERIFIED'
    # Recover
    rv = client.post('/api/recover', json={'lost_id':lost_id,'found_id':found_id})
    assert rv.status_code == 200
    assert rv.get_json()['handover_code'].startswith('LFD-')
    handover_code = rv.get_json()['handover_code']
    repeated_recovery = client.post('/api/recover', json={'lost_id':lost_id,'found_id':found_id})
    assert repeated_recovery.status_code == 200
    assert repeated_recovery.get_json()['handover_code'] == handover_code
    assert handover_code not in str(client.get('/api/activity').get_json())
    rv = client.post('/api/recovery/complete', json={'handover_code':handover_code})
    assert rv.status_code == 200
    assert rv.get_json()['status'] == 'RECOVERED'
    assert client.post('/api/recovery/complete', json={'handover_code':handover_code}).status_code == 404
    assert client.post('/api/verify/questions', json={
        'lost_id': lost_id, 'found_id': found_id
    }).status_code == 409
    assert client.post('/api/verify', json={
        'lost_id': lost_id, 'found_id': found_id, 'answers': ['blue', 'triangle']
    }).status_code == 409
    assert client.post('/api/recover', json={
        'lost_id': lost_id, 'found_id': found_id
    }).status_code == 409
    duplicate_claim = client.post('/api/verify/questions', json={
        'lost_id': lost_id, 'found_id': found_id
    })
    assert duplicate_claim.status_code == 409
