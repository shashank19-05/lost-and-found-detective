"""SQLite schema, indexes, connection lifecycle, and seeding for Lost & Found Detective."""

from datetime import datetime, timedelta
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

from flask import g, has_app_context

from config import ItemStatus, ItemType, MATCH_THRESHOLD

logger = logging.getLogger(__name__)

DB_PATH: str = '/tmp/lostfound.db' if os.environ.get('VERCEL') else 'instance/lostfound.db'

SEED_ITEMS: List[Dict[str, Any]] = [
    {
        'type': ItemType.LOST.value,
        'title': 'Wireless Earbuds',
        'description': 'Black wireless earbuds in a small matte case',
        'category': 'Electronics',
        'color': 'Black',
        'brand': 'SoundMagic',
        'location': 'Gym',
        'timestamp': (datetime.now() - timedelta(days=2)).isoformat(timespec='minutes'),
        'image': '',
        'hidden_detail': 'Case has a scratch on the left side',
        'contact': 'alice@example.com',
    },
    {
        'type': ItemType.LOST.value,
        'title': 'Water Bottle',
        'description': 'Matte black water bottle, 750ml, no stickers',
        'category': 'Accessories',
        'color': 'Black',
        'brand': 'Hydro Flask',
        'location': 'Library',
        'timestamp': (datetime.now() - timedelta(days=2)).isoformat(timespec='minutes'),
        'image': '',
        'hidden_detail': 'Initials "J.S." engraved under the cap',
        'contact': 'bob@example.com',
    },
    {
        'type': ItemType.LOST.value,
        'title': 'Scientific Calculator',
        'description': 'Casio fx-991EX, silver, with a blue sticker',
        'category': 'Electronics',
        'color': 'Silver',
        'brand': 'Casio',
        'location': 'Lecture Hall',
        'timestamp': (datetime.now() - timedelta(hours=20)).isoformat(timespec='minutes'),
        'image': '',
        'hidden_detail': 'Sticker says "Math Club"',
        'contact': 'carol@example.com',
    },
    {
        'type': ItemType.FOUND.value,
        'title': 'Earbuds in Black Case',
        'description': 'Pair of wireless earbuds, black case, found near gym',
        'category': 'Electronics',
        'color': 'Black',
        'brand': 'SoundMagic',
        'location': 'Gym',
        'timestamp': (datetime.now() - timedelta(days=1, hours=23)).isoformat(timespec='minutes'),
        'image': '',
        'hidden_detail': 'Case has a scratch on the left side',
        'contact': 'security@campus.edu',
    },
    {
        'type': ItemType.FOUND.value,
        'title': 'Black Water Bottle',
        'description': 'Matte black Hydro Flask, found in library',
        'category': 'Accessories',
        'color': 'Black',
        'brand': 'Hydro Flask',
        'location': 'Library',
        'timestamp': (datetime.now() - timedelta(days=1, hours=23)).isoformat(timespec='minutes'),
        'image': '',
        'hidden_detail': 'Initials "J.S." engraved under the cap',
        'contact': 'security@campus.edu',
    },
    {
        'type': ItemType.FOUND.value,
        'title': 'Calculator',
        'description': 'Casio fx-991EX, silver, blue sticker, found in lecture hall',
        'category': 'Electronics',
        'color': 'Silver',
        'brand': 'Casio',
        'location': 'Lecture Hall',
        'timestamp': (datetime.now() - timedelta(hours=18)).isoformat(timespec='minutes'),
        'image': '',
        'hidden_detail': 'Sticker says "Math Club"',
        'contact': 'security@campus.edu',
    },
    {
        'type': ItemType.FOUND.value,
        'title': 'Calculator Near Lecture Hall',
        'description': 'Casio fx-991EX calculator, silver, found near the lecture hall',
        'category': 'Electronics',
        'color': 'Silver',
        'brand': '',
        'location': 'Parking Lot',
        'timestamp': (datetime.now() - timedelta(hours=19)).isoformat(timespec='minutes'),
        'image': '',
        'hidden_detail': 'Blue tape covers battery screw',
        'contact': 'security@campus.edu',
    },
    {
        'type': ItemType.FOUND.value,
        'title': 'Glasses Case',
        'description': 'Blue hard-shell glasses case, found in Dorm A',
        'category': 'Accessories',
        'color': 'Blue',
        'brand': 'Ray-Ban',
        'location': 'Dorm A',
        'timestamp': (datetime.now() - timedelta(days=3)).isoformat(timespec='minutes'),
        'image': '',
        'hidden_detail': 'Tiny sticker inside: "RB2024"',
        'contact': 'security@campus.edu',
    },
]

SEED_IMAGE_MAP: Dict[str, str] = {
    'Wireless Earbuds': 'seed_0.svg',
    'Water Bottle': 'seed_1.svg',
    'Scientific Calculator': 'seed_2.svg',
    'Earbuds in Black Case': 'seed_3.svg',
    'Black Water Bottle': 'seed_4.svg',
    'Calculator': 'seed_5.svg',
    'Calculator Near Lecture Hall': 'seed_6.svg',
    'Glasses Case': 'seed_7.svg',
}

SEED_IMAGE_FAMILIES: Dict[str, str] = {
    'Wireless Earbuds': 'earbuds',
    'Water Bottle': 'insulated-bottle',
    'Scientific Calculator': 'scientific-calculator',
    'Earbuds in Black Case': 'earbuds',
    'Black Water Bottle': 'insulated-bottle',
    'Calculator': 'scientific-calculator',
    'Calculator Near Lecture Hall': 'scientific-calculator-variant',
    'Glasses Case': 'glasses-case',
}


def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    """Parse a #RRGGBB hex string into an RGB integer tuple."""
    cleaned = hex_color.lstrip('#')
    if len(cleaned) != 6:
        return (255, 255, 255)
    try:
        return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
    except ValueError:
        return (255, 255, 255)


def seeded_image_metadata(relative_path: str, visual_family: str) -> Dict[str, Any]:
    """Extract SVG canvas color, bucket, hash, and deterministic feature vector for demo matches."""
    from agents.intake_agent import build_visual_vector, rgb_to_bucket

    asset_path = Path(__file__).parent / relative_path
    root = ET.parse(asset_path).getroot()
    view_box = root.get('viewBox', '0 0 320 200').split()
    width_str, height_str = view_box[2], view_box[3]
    width = int(float(width_str))
    height = int(float(height_str))
    background = next(
        (
            node.get('fill')
            for node in root
            if node.tag.endswith('rect')
            and node.get('width') == width_str
            and node.get('height') == height_str
            and node.get('fill')
        ),
        '#ffffff',
    )
    r, g_val, b = _hex_to_rgb(background)
    signature = hashlib.sha256(
        f'{visual_family}:{width_str}x{height_str}:{background}'.encode('ascii')
    ).hexdigest()[:16]
    return {
        'dimensions': f'{width_str}x{height_str}',
        'dominant_color': background,
        'color_rgb': [r, g_val, b],
        'color_bucket': rgb_to_bucket(r, g_val, b),
        'phash': signature,
        'vector': build_visual_vector(r, g_val, b, width, height),
        'source': 'svg',
    }


def _open_connection(db_path: str) -> sqlite3.Connection:
    """Open a configured SQLite connection with FK enforcement and WAL when file-backed."""
    is_memory = db_path == ':memory:' or db_path.startswith('file::memory:')
    if not is_memory:
        db_dir = os.path.dirname(db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    conn.execute('PRAGMA busy_timeout = 5000')
    if not is_memory:
        conn.execute('PRAGMA journal_mode = WAL')
    return conn


def get_db() -> sqlite3.Connection:
    """Return a request-scoped SQLite connection via Flask g, or a new one outside app context."""
    if has_app_context():
        cached_conn: Optional[sqlite3.Connection] = g.get('_db_conn')
        cached_path: Optional[str] = g.get('_db_path')
        if cached_conn is not None and cached_path == DB_PATH:
            return cached_conn
        if cached_conn is not None:
            cached_conn.close()
        conn = _open_connection(DB_PATH)
        g._db_conn = conn
        g._db_path = DB_PATH
        return conn
    return _open_connection(DB_PATH)


def close_db(_exception: Optional[BaseException] = None) -> None:
    """Close the request-scoped SQLite connection on Flask appcontext teardown."""
    conn: Optional[sqlite3.Connection] = g.pop('_db_conn', None)
    g.pop('_db_path', None)
    if conn is not None:
        conn.close()


def _create_schema(cursor: sqlite3.Cursor) -> None:
    """Create tables and performance indexes if they do not exist."""
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_type TEXT CHECK(item_type IN ('lost', 'found')) NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            category TEXT,
            color TEXT,
            brand TEXT,
            location TEXT,
            timestamp TEXT,
            created_at TEXT NOT NULL,
            image TEXT,
            image_meta TEXT DEFAULT '{}',
            visual_fingerprint TEXT DEFAULT '{}',
            normalized_tokens TEXT DEFAULT '[]',
            hidden_detail TEXT,
            contact TEXT,
            status TEXT DEFAULT 'OPEN',
            match_id INTEGER,
            verification_attempts INTEGER DEFAULT 0,
            handover_code TEXT,
            recovery_location TEXT
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS matches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lost_item_id INTEGER NOT NULL,
            found_item_id INTEGER NOT NULL,
            score REAL NOT NULL,
            reasoning TEXT NOT NULL,
            signals_json TEXT NOT NULL DEFAULT '{}',
            weights_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'OPEN',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(lost_item_id, found_item_id),
            FOREIGN KEY (lost_item_id) REFERENCES items(id) ON DELETE CASCADE,
            FOREIGN KEY (found_item_id) REFERENCES items(id) ON DELETE CASCADE
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS agent_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER,
            agent TEXT NOT NULL,
            action TEXT NOT NULL,
            reasoning TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE SET NULL
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER,
            recipient_role TEXT NOT NULL,
            message TEXT NOT NULL,
            location TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE SET NULL
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS handover_codes (
            code TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            consumed_at TEXT
        )
    ''')
    cursor.execute('PRAGMA table_info(items)')
    item_columns = {row['name'] for row in cursor.fetchall()}
    if 'item_type' not in item_columns and 'type' in item_columns:
        cursor.execute('ALTER TABLE items ADD COLUMN item_type TEXT')
        cursor.execute('UPDATE items SET item_type = type WHERE item_type IS NULL')
    if 'created_at' not in item_columns:
        cursor.execute("ALTER TABLE items ADD COLUMN created_at TEXT DEFAULT ''")
        cursor.execute("UPDATE items SET created_at = COALESCE(timestamp, '') WHERE created_at = ''")
    if 'visual_fingerprint' not in item_columns:
        cursor.execute("ALTER TABLE items ADD COLUMN visual_fingerprint TEXT DEFAULT '{}'")
    if 'normalized_tokens' not in item_columns:
        cursor.execute("ALTER TABLE items ADD COLUMN normalized_tokens TEXT DEFAULT '[]'")
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_items_type_status ON items(item_type, status)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_items_created_at ON items(created_at DESC)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_matches_pair ON matches(lost_item_id, found_item_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_matches_status_score ON matches(status, score DESC)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_agent_logs_created_at ON agent_logs(created_at DESC)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_notifications_created_at ON notifications(created_at DESC)')


def _seed_demo_data(cursor: sqlite3.Cursor) -> None:
    """Populate initial demo items, precomputed matches, and agent logs when empty."""
    cursor.execute('SELECT COUNT(*) FROM items')
    if cursor.fetchone()[0] != 0:
        return

    from agents.intake_agent import normalize_tokens
    from agents.matcher_agent import match_items

    now_iso = datetime.now().isoformat(timespec='seconds')
    for item in SEED_ITEMS:
        image_filename = SEED_IMAGE_MAP[item['title']]
        image_url = f'/static/images/{image_filename}'
        fingerprint = seeded_image_metadata(
            f'static/images/{image_filename}',
            SEED_IMAGE_FAMILIES[item['title']],
        )
        tokens = normalize_tokens(item['description'])
        fingerprint_json = json.dumps(fingerprint)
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
                item['type'],
                item['title'],
                item['description'],
                item['category'],
                item['color'],
                item['brand'],
                item['location'],
                item['timestamp'],
                now_iso,
                image_url,
                fingerprint_json,
                fingerprint_json,
                json.dumps(tokens),
                item['hidden_detail'],
                item['contact'],
            ),
        )

    cursor.execute('SELECT * FROM items')
    rows = [dict(row) for row in cursor.fetchall()]
    lost_rows = [row for row in rows if row['item_type'] == ItemType.LOST.value]
    found_rows = [row for row in rows if row['item_type'] == ItemType.FOUND.value]
    seeded_by_title = {row['title']: row for row in rows}

    for lost_row in lost_rows:
        for found_row in found_rows:
            scored = match_items(lost_row, found_row)
            if not scored['impossible'] and scored['score'] >= MATCH_THRESHOLD:
                cursor.execute(
                    '''
                    INSERT OR REPLACE INTO matches (
                        lost_item_id, found_item_id, score, reasoning,
                        signals_json, weights_json, status, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''',
                    (
                        lost_row['id'],
                        found_row['id'],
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
        '''
        INSERT INTO agent_logs (item_id, agent, action, reasoning, created_at)
        VALUES (?, ?, ?, ?, ?)
        ''',
        (
            seeded_by_title['Wireless Earbuds']['id'],
            'IntakeAgent',
            'seed_index',
            'Indexed eight campus listings with precomputed tokens and visual fingerprints; private values excluded.',
            now_iso,
        ),
    )

    seeded_pairs = [
        ('Wireless Earbuds', 'Earbuds in Black Case'),
        ('Water Bottle', 'Black Water Bottle'),
        ('Scientific Calculator', 'Calculator'),
    ]
    for lost_title, found_title in seeded_pairs:
        match = match_items(seeded_by_title[lost_title], seeded_by_title[found_title])
        cursor.execute(
            '''
            INSERT INTO agent_logs (item_id, agent, action, reasoning, created_at)
            VALUES (?, ?, ?, ?, ?)
            ''',
            (
                seeded_by_title[lost_title]['id'],
                'MatcherAgent',
                'seed_candidate',
                f"Potential match: {lost_title} / {found_title} ({match['score']}%); {match['reasoning']}",
                now_iso,
            ),
        )


def init_db() -> None:
    """Initialize SQLite schema, indexes, and seed data if the database is empty."""
    conn = _open_connection(DB_PATH)
    try:
        cursor = conn.cursor()
        _create_schema(cursor)
        _seed_demo_data(cursor)
        conn.commit()
    finally:
        conn.close()
    if has_app_context() and g.get('_db_path') == DB_PATH:
        cached = g.pop('_db_conn', None)
        g.pop('_db_path', None)
        if cached is not None:
            cached.close()
