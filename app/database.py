import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@contextmanager
def connect(path):
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize(path, seed=True):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        db.execute('''CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL COLLATE NOCASE UNIQUE,
            category TEXT NOT NULL,
            description TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        )''')
        db.execute('CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY)')
        # Remember seeding separately so deleting every document keeps the library empty.
        if seed and not db.execute("SELECT 1 FROM metadata WHERE key = 'seeded'").fetchone():
            documents = json.loads((ROOT / 'sample_documents.json').read_text())
            db.executemany('INSERT OR IGNORE INTO documents (name, category, description, content) VALUES (:name, :category, :description, :content)', documents)
            db.execute("INSERT INTO metadata (key) VALUES ('seeded')")


def list_documents(path):
    with connect(path) as db:
        return [dict(row) for row in db.execute('SELECT * FROM documents ORDER BY id')]
