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


def test_visual_fingerprint_similarity_without_reopening_files(tmp_path, monkeypatch):
    from PIL import Image, ImageDraw
    from agents.intake_agent import analyze_image, normalize_tokens

    img_a_path = tmp_path / 'a.png'
    img_b_path = tmp_path / 'b.png'
    img_c_path = tmp_path / 'c.png'

    img_a = Image.new('RGB', (64, 64), (20, 40, 140))
    ImageDraw.Draw(img_a).rectangle([16, 16, 48, 48], fill=(240, 240, 240))
    img_a.save(img_a_path)

    img_b = Image.new('RGB', (64, 64), (24, 44, 144))
    ImageDraw.Draw(img_b).rectangle([16, 16, 48, 48], fill=(235, 235, 235))
    img_b.save(img_b_path)

    img_c = Image.new('RGB', (64, 64), (220, 30, 30))
    ImageDraw.Draw(img_c).ellipse([4, 4, 24, 24], fill=(10, 10, 10))
    img_c.save(img_c_path)

    fp_a = analyze_image(str(img_a_path))
    fp_b = analyze_image(str(img_b_path))
    fp_c = analyze_image(str(img_c_path))
    assert fp_a['color_bucket'] == fp_b['color_bucket']
    assert fp_a['color_bucket'] != fp_c['color_bucket']
    assert len(fp_a['phash']) == 16
    assert len(fp_a['vector']) == 5

    # Ensure MatcherAgent never reopens image files on disk
    def forbid_open(*_args, **_kwargs):
        raise AssertionError('MatcherAgent must not reopen image files')

    monkeypatch.setattr(Image, 'open', forbid_open)

    tokens = normalize_tokens('Blue notebook with white label')
    lost = {
        'description': 'Blue notebook with white label',
        'normalized_tokens': tokens,
        'location': 'Library',
        'timestamp': '2026-12-08T10:00',
        'visual_fingerprint': fp_a,
    }
    found_similar = {
        'description': 'Blue notebook white label',
        'normalized_tokens': normalize_tokens('Blue notebook white label'),
        'location': 'Library',
        'timestamp': '2026-12-08T11:00',
        'visual_fingerprint': fp_b,
    }
    found_different = {
        'description': 'Blue notebook white label',
        'normalized_tokens': normalize_tokens('Blue notebook white label'),
        'location': 'Library',
        'timestamp': '2026-12-08T11:00',
        'visual_fingerprint': fp_c,
    }

    sim_result = match_items(lost, found_similar)
    diff_result = match_items(lost, found_different)
    assert sim_result['signals']['image'] > 90
    assert sim_result['signals']['image'] > diff_result['signals']['image']
    assert sim_result['score'] > diff_result['score']


def test_skips_recovered_items():
    lost = make_item('Black earbuds', {'category': 'Electronics'}, 'Gym', '2026-12-08T10:00')
    found = make_item('Black earbuds', {'category': 'Electronics'}, 'Gym', '2026-12-08T11:00')
    found['status'] = 'RECOVERED'
    result = match_items(lost, found)
    assert result['skipped'] is True
    assert result['score'] == 0.0
