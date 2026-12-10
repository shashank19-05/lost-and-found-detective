"""
SQLite schema and auto-seeding for Lost & Found Detective
"""
import sqlite3
import os
from datetime import datetime, timedelta
from config import CAMPUS_ZONES, SVG_COLORS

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
        for i, item in enumerate(SEED_ITEMS):
            # Assign SVG color for placeholder
            color = SVG_COLORS[i % len(SVG_COLORS)]
            item['image'] = f'/static/images/seed_{i}.svg'
            c.execute('''
                INSERT INTO items (type, title, description, category, color, brand, location, timestamp, image, hidden_detail, contact)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                item['type'], item['title'], item['description'], item['category'], item['color'],
                item['brand'], item['location'], item['timestamp'], item['image'], item['hidden_detail'], item['contact']
            ))
    conn.commit()
    conn.close()
