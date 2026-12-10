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

def test_demo_seed_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(database, 'DB_PATH', str(tmp_path / 'seed.db'))
    database.init_db()
    client = app.test_client()
    items = client.get('/api/items').get_json()
    matches = client.get('/api/matches').get_json()
    assert len(items) == 8
    assert len(matches) == 4
    assert sum(match['score'] >= 55 for match in matches) == 3
    assert any(match['found_title'] == 'Calculator Near Lecture Hall' for match in matches)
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

    for attempt in range(3):
        response = client.post('/api/verify', json={
            'lost_id': lost_id, 'found_id': found_id, 'answers': ['incorrect', 'response']
        })
        assert response.get_json()['status'] == 'REJECTED'
    locked = client.post('/api/verify', json={
        'lost_id': lost_id, 'found_id': found_id, 'answers': ['silver', 'star']
    })
    assert locked.get_json()['status'] == 'LOCKED'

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
             'private_clue':'blue triangle sticker'}
    rv = client.post('/api/intake', data=found)
    assert rv.status_code == 201
    found_id = rv.get_json()['id']
    # Match
    rv = client.post('/api/match', json={'lost_id':lost_id,'found_id':found_id})
    assert rv.status_code == 200
    rv = client.post('/api/verify/questions', json={'lost_id':lost_id,'found_id':found_id})
    assert rv.status_code == 200
    assert b'blue triangle sticker' not in rv.data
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
    rv = client.post('/api/recovery/complete', json={'handover_code':handover_code})
    assert rv.status_code == 200
    assert rv.get_json()['status'] == 'RECOVERED'
    assert client.post('/api/recovery/complete', json={'handover_code':handover_code}).status_code == 404
