"""
SQLite schema and auto-seeding for Lost & Found Detective
"""
import sqlite3
import os
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from config import CAMPUS_ZONES

DB_PATH = 'instance/lostfound.db'

SEED_ITEMS = [
    # LOST items
    {
        'type': 'lost', 'title': 'Wireless Earbuds', 'description': 'Black wireless earbuds in a small matte case',
        'category': 'Electronics', 'color': 'Black', 'brand': 'SoundMagic', 'location': 'Gym',
        'timestamp': (datetime.now() - timedelta(days=2)).isoformat(timespec='minutes'),
        'image': '', 'hidden_detail': 'Case has a scratch on the left side', 'contact': 'alice@example.com'
    },
    {
        'type': 'lost', 'title': 'Water Bottle', 'description': 'Matte black water bottle, 750ml, no stickers',
        'category': 'Accessories', 'color': 'Black', 'brand': 'Hydro Flask', 'location': 'Library',
        'timestamp': (datetime.now() - timedelta(days=2)).isoformat(timespec='minutes'),
        'image': '', 'hidden_detail': 'Initials "J.S." engraved under the cap', 'contact': 'bob@example.com'
    },
    {
        'type': 'lost', 'title': 'Scientific Calculator', 'description': 'Casio fx-991EX, silver, with a blue sticker',
        'category': 'Electronics', 'color': 'Silver', 'brand': 'Casio', 'location': 'Lecture Hall',
        'timestamp': (datetime.now() - timedelta(hours=20)).isoformat(timespec='minutes'),
        'image': '', 'hidden_detail': 'Sticker says "Math Club"', 'contact': 'carol@example.com'
    },
    # FOUND items
    {
        'type': 'found', 'title': 'Earbuds in Black Case', 'description': 'Pair of wireless earbuds, black case, found near gym',
        'category': 'Electronics', 'color': 'Black', 'brand': 'SoundMagic', 'location': 'Gym',
        'timestamp': (datetime.now() - timedelta(days=1, hours=23)).isoformat(timespec='minutes'),
        'image': '', 'hidden_detail': 'Case has a scratch on the left side', 'contact': 'security@campus.edu'
    },
    {
        'type': 'found', 'title': 'Black Water Bottle', 'description': 'Matte black Hydro Flask, found in library',
        'category': 'Accessories', 'color': 'Black', 'brand': 'Hydro Flask', 'location': 'Library',
        'timestamp': (datetime.now() - timedelta(days=1, hours=23)).isoformat(timespec='minutes'),
        'image': '', 'hidden_detail': 'Initials "J.S." engraved under the cap', 'contact': 'security@campus.edu'
    },
    {
        'type': 'found', 'title': 'Calculator', 'description': 'Casio fx-991EX, silver, blue sticker, found in lecture hall',
        'category': 'Electronics', 'color': 'Silver', 'brand': 'Casio', 'location': 'Lecture Hall',
        'timestamp': (datetime.now() - timedelta(hours=18)).isoformat(timespec='minutes'),
        'image': '', 'hidden_detail': 'Sticker says "Math Club"', 'contact': 'security@campus.edu'
    },
    {
        'type': 'found', 'title': 'Calculator Near Lecture Hall',
        'description': 'Casio fx-991EX calculator, silver, found near the lecture hall',
        'category': 'Electronics', 'color': 'Silver', 'brand': '', 'location': 'Parking Lot',
        'timestamp': (datetime.now() - timedelta(hours=19)).isoformat(timespec='minutes'),
        'image': '', 'hidden_detail': 'Blue tape covers battery screw',
        'contact': 'security@campus.edu'
    },
    # False positive: Found before Lost (impossible)
    {
        'type': 'found', 'title': 'Glasses Case', 'description': 'Blue hard-shell glasses case, found in Dorm A',
        'category': 'Accessories', 'color': 'Blue', 'brand': 'Ray-Ban', 'location': 'Dorm A',
        'timestamp': (datetime.now() - timedelta(days=3)).isoformat(timespec='minutes'),
        'image': '', 'hidden_detail': 'Tiny sticker inside: "RB2024"', 'contact': 'security@campus.edu'
    }
]

SEED_IMAGE_MAP = {
    'Wireless Earbuds': 'seed_0.svg',
    'Water Bottle': 'seed_1.svg',
    'Scientific Calculator': 'seed_2.svg',
    'Earbuds in Black Case': 'seed_3.svg',
    'Black Water Bottle': 'seed_4.svg',
    'Calculator': 'seed_5.svg',
    'Calculator Near Lecture Hall': 'seed_6.svg',
    'Glasses Case': 'seed_7.svg',
}

SEED_IMAGE_FAMILIES = {
    'Wireless Earbuds': 'earbuds',
    'Water Bottle': 'insulated-bottle',
    'Scientific Calculator': 'scientific-calculator',
    'Earbuds in Black Case': 'earbuds',
    'Black Water Bottle': 'insulated-bottle',
    'Calculator': 'scientific-calculator',
    'Calculator Near Lecture Hall': 'scientific-calculator-variant',
    'Glasses Case': 'glasses-case',
}

def seeded_image_metadata(relative_path: str, visual_family: str) -> dict:
    """Extract SVG canvas color and deterministic family signature for demo matches."""
    asset_path = Path(__file__).parent / relative_path
    root = ET.parse(asset_path).getroot()
    view_box = root.get('viewBox', '0 0 0 0').split()
    width, height = view_box[2], view_box[3]
    background = next(
        (node.get('fill') for node in root
         if node.tag.endswith('rect') and node.get('width') == width
         and node.get('height') == height),
        '#ffffff'
    )
    signature = hashlib.sha256(
        f'{visual_family}:{width}x{height}:{background}'.encode('ascii')
    ).hexdigest()[:16]
    return {
        'dimensions': f'{width}x{height}',
        'dominant_color': background,
        'phash': signature,
    }

def get_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute('''
    CREATE TABLE IF NOT EXISTS items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        type TEXT CHECK(type IN ('lost','found')) NOT NULL,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        category TEXT,
        color TEXT,
        brand TEXT,
        location TEXT,
        timestamp TEXT,
        image TEXT,
        image_meta TEXT DEFAULT '{}',
        hidden_detail TEXT,
        contact TEXT,
        status TEXT DEFAULT 'OPEN',
        match_id INTEGER,
        verification_attempts INTEGER DEFAULT 0,
        handover_code TEXT,
        recovery_location TEXT
    )''')
    c.execute('PRAGMA table_info(items)')
    item_columns = {row['name'] for row in c.fetchall()}
    if 'image_meta' not in item_columns:
        c.execute("ALTER TABLE items ADD COLUMN image_meta TEXT DEFAULT '{}'")
    c.execute('''
    CREATE TABLE IF NOT EXISTS activity_trace (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id INTEGER,
        agent TEXT,
        action TEXT,
        reasoning TEXT,
        timestamp TEXT
    )''')
    c.execute('''
    CREATE TABLE IF NOT EXISTS handover_codes (
        code TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        consumed_at TEXT
    )''')
    # Seed only if empty
    c.execute('SELECT COUNT(*) FROM items')
    if c.fetchone()[0] == 0:
        for item in SEED_ITEMS:
            image_filename = SEED_IMAGE_MAP[item['title']]
            item['image'] = f'/static/images/{image_filename}'
            image_meta = seeded_image_metadata(
                f'static/images/{image_filename}', SEED_IMAGE_FAMILIES[item['title']]
            )
            c.execute('''
                INSERT INTO items (type, title, description, category, color, brand, location,
                                   timestamp, image, image_meta, hidden_detail, contact)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                item['type'], item['title'], item['description'], item['category'], item['color'],
                item['brand'], item['location'], item['timestamp'], item['image'], json.dumps(image_meta),
                item['hidden_detail'], item['contact']
            ))
        from agents.matcher_agent import match_items

        seeded = {}
        c.execute('SELECT * FROM items')
        seeded = {row['title']: dict(row) for row in c.fetchall()}
        trace_timestamp = datetime.now().isoformat(timespec='seconds')
        c.execute('''
            INSERT INTO activity_trace (item_id, agent, action, reasoning, timestamp)
            VALUES (?, ?, ?, ?, ?)
        ''', (seeded['Wireless Earbuds']['id'], 'IntakeAgent', 'seed_index',
              'Indexed eight campus listings; private values excluded from the activity trace.',
              trace_timestamp))
        seeded_pairs = [
            ('Wireless Earbuds', 'Earbuds in Black Case'),
            ('Water Bottle', 'Black Water Bottle'),
            ('Scientific Calculator', 'Calculator'),
        ]
        for lost_title, found_title in seeded_pairs:
            match = match_items(seeded[lost_title], seeded[found_title])
            c.execute('''
                INSERT INTO activity_trace (item_id, agent, action, reasoning, timestamp)
                VALUES (?, ?, ?, ?, ?)
            ''', (seeded[lost_title]['id'], 'MatcherAgent', 'seed_candidate',
                f"Potential match: {lost_title} / {found_title} ({match['score']}%); {match['reasoning']}",
                  trace_timestamp))
    conn.commit()
    conn.close()
