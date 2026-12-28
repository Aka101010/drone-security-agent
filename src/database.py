"""SQLite index: every frame, object, event and alert, searchable by time or object."""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "index.db"

TABLES = {
    "frames": ["frame_id", "source", "clip_id", "timestamp", "video_second", "image",
               "summary", "altitude_m", "battery_pct", "model"],
    "objects": ["frame_id", "track_id", "type", "colour", "zone", "activity", "role"],
    "events": ["frame_id", "source", "timestamp", "kind", "track_id", "zone", "text"],
    "alerts": ["frame_id", "source", "timestamp", "rule", "severity", "zone", "text",
               "reason", "action", "context"],
}


def connect(path=DB_PATH):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    return db


def create_tables(db):
    """Start with empty tables, so rebuilding never leaves duplicates."""
    for table, columns in TABLES.items():
        db.execute(f"DROP TABLE IF EXISTS {table}")
        db.execute(f"CREATE TABLE {table} ({', '.join(columns)})")
    db.execute("CREATE INDEX frame_time ON frames(timestamp)")
    db.execute("CREATE INDEX object_type ON objects(type)")
    db.execute("CREATE INDEX object_frame ON objects(frame_id)")


def insert(db, table, row):
    columns = TABLES[table]
    values = [str(row[c]) if c == "timestamp" else row.get(c) for c in columns]
    db.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(columns))})", values)


def search_frames(db, obj=None, zone=None, start=None, end=None, source=None):
    """Find frames. obj matches type or colour: "truck", "blue", "blue pickup", "fire"."""
    where, values = ["1=1"], []
    if start:
        where.append("f.timestamp >= ?")
        values.append(str(start))
    if end:
        where.append("f.timestamp <= ?")
        values.append(str(end))
    if source:
        where.append("f.source = ?")
        values.append(source)
    if obj or zone:
        match = ["o.frame_id = f.frame_id"]
        for word in (obj or "").lower().split():
            match.append("lower(o.colour || ' ' || o.type) LIKE ?")
            values.append(f"%{word}%")
        if zone:
            match.append("o.zone = ?")
            values.append(zone)
        where.append(f"EXISTS (SELECT 1 FROM objects o WHERE {' AND '.join(match)})")
    sql = f"SELECT f.* FROM frames f WHERE {' AND '.join(where)} ORDER BY f.timestamp"
    return [dict(r) for r in db.execute(sql, values)]


def list_rows(db, table, source=None):
    if table not in ("events", "alerts"):
        raise ValueError(table)
    sql, values = f"SELECT * FROM {table}", []
    if source:
        sql, values = sql + " WHERE source = ?", [source]
    return [dict(r) for r in db.execute(sql + " ORDER BY timestamp, rowid", values)]
