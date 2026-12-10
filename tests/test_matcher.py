import pytest
from agents.matcher_agent import match_items

def make_item(desc, tags, loc, ts, meta=None):
    return {
        'description': desc,
        'tags': tags,
        'location': loc,
        'timestamp': ts,
        'image_meta': meta or {}
    }

def test_strong_match():
    lost = make_item('Black wireless earbuds', {'category':'Electronics','color':'Black'}, 'Gym', '2026-12-08T10:00', {'dominant_color':'#000000','phash':'abcd'})
    found = make_item('Pair of wireless earbuds, black case', {'category':'Electronics','color':'Black'}, 'Gym', '2026-12-09T10:00', {'dominant_color':'#000000','phash':'abcd'})
    result = match_items(lost, found)
    assert result['score'] > 80
    assert not result['impossible']
    assert set(result['signals']) == {'description', 'image', 'location', 'timestamp'}
    assert result['weights'] == {'description': 40, 'image': 20, 'location': 20, 'timestamp': 20}
    assert all(0 <= value <= 100 for value in result['signals'].values())

def test_weak_match():
    lost = make_item('Silver calculator', {'category':'Electronics','color':'Silver'}, 'Lecture Hall', '2026-12-08T10:00')
    found = make_item('Calculator', {'category':'Electronics','color':'Blue'}, 'Lecture Hall', '2026-12-09T10:00')
    result = match_items(lost, found)
    assert 20 < result['score'] < 80
    assert not result['impossible']

def test_impossible_timestamp():
    lost = make_item('Brown wallet', {'category':'Accessories','color':'Brown'}, 'Cafeteria', '2026-12-09T10:00')
    found = make_item('Wallet', {'category':'Accessories','color':'Brown'}, 'Cafeteria', '2026-12-08T10:00')
    result = match_items(lost, found)
    assert result['score'] == 0
    assert result['impossible']

def test_location_proximity():
    lost = make_item('Water bottle', {'category':'Accessories','color':'Black'}, 'Library', '2026-12-08T10:00')
    found = make_item('Black bottle', {'category':'Accessories','color':'Black'}, 'Main Quad', '2026-12-09T10:00')
    result = match_items(lost, found)
    assert result['score'] > 0
