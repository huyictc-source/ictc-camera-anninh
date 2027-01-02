import json
import sqlite3
from datetime import datetime, timedelta
from app.config import DB_PATH, settings


def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def _ensure_column(conn: sqlite3.Connection, table: str, col: str, definition: str):
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {definition}")


def init_db():
    with get_conn() as conn:
        # 1. Cameras table (multi-camera RTSP/Webcam + ROI + Armed Schedule)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cameras (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                source TEXT NOT NULL,
                sub_source TEXT DEFAULT '',
                enabled INTEGER DEFAULT 1,
                roi_polygon_json TEXT DEFAULT '[]',
                armed_schedule_json TEXT DEFAULT '{}',
                is_primary INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            )
        """)

        # 2. Known Persons (with category: staff | vip | blacklist)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS known_persons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                role TEXT DEFAULT 'Nhân sự',
                category TEXT DEFAULT 'staff',
                image_path TEXT,
                embedding_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        _ensure_column(conn, "known_persons", "category", "TEXT DEFAULT 'staff'")

        # 3. Multi-angle Embeddings per Person
        conn.execute("""
            CREATE TABLE IF NOT EXISTS person_embeddings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_id INTEGER NOT NULL,
                image_path TEXT,
                embedding_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(person_id) REFERENCES known_persons(id) ON DELETE CASCADE
            )
        """)

        # 4. Security Events
        conn.execute("""
            CREATE TABLE IF NOT EXISTS security_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                camera_id INTEGER DEFAULT 1,
                track_id INTEGER,
                camera_name TEXT,
                person_name TEXT,
                is_stranger INTEGER DEFAULT 1,
                event_type TEXT DEFAULT 'stranger',
                similarity REAL DEFAULT 0.0,
                liveness_score REAL DEFAULT 1.0,
                status TEXT DEFAULT 'new',
                snapshot_file TEXT,
                face_crop_file TEXT,
                notified_channels TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                created_ts TEXT DEFAULT ''
            )
        """)
        _ensure_column(conn, "security_events", "camera_id", "INTEGER DEFAULT 1")
        _ensure_column(conn, "security_events", "event_type", "TEXT DEFAULT 'stranger'")
        _ensure_column(conn, "security_events", "liveness_score", "REAL DEFAULT 1.0")
        _ensure_column(conn, "security_events", "status", "TEXT DEFAULT 'new'")
        _ensure_column(conn, "security_events", "created_ts", "TEXT DEFAULT ''")
        _ensure_column(conn, "security_events", "ai_summary", "TEXT DEFAULT ''")
        _ensure_column(conn, "security_events", "dwell_seconds", "REAL DEFAULT 0.0")
        _ensure_column(conn, "security_events", "quality_score", "REAL DEFAULT 0.0")
        _ensure_column(conn, "security_events", "clip_file", "TEXT DEFAULT ''")

        # 5. Audit Logs (Nhat ky kiem toan bao mat)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor TEXT DEFAULT 'Admin',
                role TEXT DEFAULT 'admin',
                action TEXT NOT NULL,
                detail TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)

        # 6. E-Map Pins (Vi tri camera tren so do mat bang)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS emap_pins (
                camera_id INTEGER PRIMARY KEY,
                x_norm REAL NOT NULL,
                y_norm REAL NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)

        # 7. Attendance Logs (Cham cong / Diem danh tu dong ICTC)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS attendance_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                person_id INTEGER NOT NULL,
                person_name TEXT NOT NULL,
                role TEXT DEFAULT 'Nhân sự',
                work_date TEXT NOT NULL,
                first_in TEXT NOT NULL,
                last_out TEXT NOT NULL,
                camera_name TEXT DEFAULT '',
                check_count INTEGER DEFAULT 1,
                status TEXT DEFAULT 'Đúng giờ',
                UNIQUE(person_id, work_date)
            )
        """)

        # Seed default camera if table is empty
        cam_count = conn.execute("SELECT COUNT(*) AS c FROM cameras").fetchone()["c"]
        if cam_count == 0:
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                """INSERT INTO cameras (name, source, sub_source, enabled, roi_polygon_json, armed_schedule_json, is_primary, created_at)
                   VALUES (?, ?, '', 1, '[]', '{}', 1, ?)""",
                (settings.camera_name, str(settings.camera_source), now),
            )

        # Backfill person_embeddings from known_persons if empty for any existing person
        existing_persons = conn.execute("SELECT id, image_path, embedding_json, created_at FROM known_persons").fetchall()
        for p in existing_persons:
            cnt = conn.execute("SELECT COUNT(*) AS c FROM person_embeddings WHERE person_id = ?", (p["id"],)).fetchone()["c"]
            if cnt == 0 and p["embedding_json"]:
                conn.execute(
                    "INSERT INTO person_embeddings (person_id, image_path, embedding_json, created_at) VALUES (?, ?, ?, ?)",
                    (p["id"], p["image_path"], p["embedding_json"], p["created_at"]),
                )

        conn.commit()


# ================= CAMERAS =================

def list_cameras() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM cameras ORDER BY is_primary DESC, id ASC").fetchall()
        result = []
        for r in rows:
            item = dict(r)
            item["enabled"] = bool(item["enabled"])
            item["is_primary"] = bool(item["is_primary"])
            try:
                item["roi_polygon"] = json.loads(item.pop("roi_polygon_json") or "[]")
            except Exception:
                item["roi_polygon"] = []
            try:
                item["armed_schedule"] = json.loads(item.pop("armed_schedule_json") or "{}")
            except Exception:
                item["armed_schedule"] = {}
            result.append(item)
        return result


def get_camera(camera_id: int) -> dict | None:
    for cam in list_cameras():
        if cam["id"] == camera_id:
            return cam
    return None


def add_camera(name: str, source: str, sub_source: str = "", enabled: bool = True) -> int:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO cameras (name, source, sub_source, enabled, roi_polygon_json, armed_schedule_json, is_primary, created_at)
               VALUES (?, ?, ?, ?, '[]', '{}', 0, ?)""",
            (name, str(source).strip(), str(sub_source).strip(), 1 if enabled else 0, now),
        )
        conn.commit()
        return cur.lastrowid


def update_camera(camera_id: int, updates: dict):
    allowed = {"name", "source", "sub_source", "enabled", "roi_polygon", "armed_schedule", "is_primary"}
    fields = []
    values = []
    for k, v in updates.items():
        if k not in allowed:
            continue
        if k == "roi_polygon":
            fields.append("roi_polygon_json = ?")
            values.append(json.dumps(v))
        elif k == "armed_schedule":
            fields.append("armed_schedule_json = ?")
            values.append(json.dumps(v))
        elif k in ("enabled", "is_primary"):
            fields.append(f"{k} = ?")
            values.append(1 if v else 0)
        else:
            fields.append(f"{k} = ?")
            values.append(str(v).strip())
    if not fields:
        return
    values.append(camera_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE cameras SET {', '.join(fields)} WHERE id = ?", values)
        conn.commit()


def delete_camera(camera_id: int):
    with get_conn() as conn:
        conn.execute("DELETE FROM cameras WHERE id = ?", (camera_id,))
        conn.commit()


# ================= KNOWN PERSONS (MULTI-EMBEDDING) =================

def add_known_person(
    name: str,
    role: str,
    image_path: str,
    embedding: list[float],
    category: str = "staff",
) -> int:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    emb_json = json.dumps(embedding)
    cat = category if category in ("staff", "vip", "blacklist") else "staff"
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO known_persons (name, role, category, image_path, embedding_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (name, role, cat, image_path, emb_json, now),
        )
        person_id = cur.lastrowid
        conn.execute(
            "INSERT INTO person_embeddings (person_id, image_path, embedding_json, created_at) VALUES (?, ?, ?, ?)",
            (person_id, image_path, emb_json, now),
        )
        conn.commit()
        return person_id


def add_person_sample(person_id: int, image_path: str, embedding: list[float]) -> int:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO person_embeddings (person_id, image_path, embedding_json, created_at) VALUES (?, ?, ?, ?)",
            (person_id, image_path, json.dumps(embedding), now),
        )
        conn.commit()
        return cur.lastrowid


def list_known_persons(include_embeddings: bool = True) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM known_persons ORDER BY id DESC").fetchall()
        emb_rows = conn.execute("SELECT * FROM person_embeddings ORDER BY id ASC").fetchall()
        by_person: dict[int, list[dict]] = {}
        for er in emb_rows:
            by_person.setdefault(er["person_id"], []).append({
                "id": er["id"],
                "image_path": er["image_path"],
                "embedding": json.loads(er["embedding_json"]),
                "created_at": er["created_at"],
            })

        result = []
        for r in rows:
            item = dict(r)
            legacy_emb = json.loads(item.pop("embedding_json"))
            samples = by_person.get(item["id"], [])
            item["sample_count"] = max(1, len(samples))
            if include_embeddings:
                item["embeddings"] = [s["embedding"] for s in samples] if samples else [legacy_emb]
                item["embedding"] = item["embeddings"][0]
            result.append(item)
        return result


def update_known_person(person_id: int, name: str | None = None, role: str | None = None, category: str | None = None):
    fields, values = [], []
    if name is not None:
        fields.append("name = ?")
        values.append(name.strip())
    if role is not None:
        fields.append("role = ?")
        values.append(role.strip())
    if category in ("staff", "vip", "blacklist"):
        fields.append("category = ?")
        values.append(category)
    if not fields:
        return
    values.append(person_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE known_persons SET {', '.join(fields)} WHERE id = ?", values)
        conn.commit()


def delete_known_person(person_id: int):
    with get_conn() as conn:
        conn.execute("DELETE FROM known_persons WHERE id = ?", (person_id,))
        conn.commit()


# ================= SECURITY EVENTS & ANALYTICS =================

def log_security_event(
    track_id: int,
    camera_name: str,
    person_name: str,
    is_stranger: bool,
    similarity: float,
    snapshot_file: str,
    face_crop_file: str,
    notified_channels: str = "",
    camera_id: int = 1,
    event_type: str | None = None,
    liveness_score: float = 1.0,
    ai_summary: str = "",
    dwell_seconds: float = 0.0,
    quality_score: float = 0.0,
) -> int:
    now_dt = datetime.now()
    now_disp = now_dt.strftime("%H:%M:%S %d/%m/%Y")
    now_iso = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    ev_type = event_type or ("stranger" if is_stranger else "known")
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO security_events
               (camera_id, track_id, camera_name, person_name, is_stranger, event_type, similarity, liveness_score, status, snapshot_file, face_crop_file, notified_channels, created_at, created_ts, ai_summary, dwell_seconds, quality_score)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                camera_id,
                track_id,
                camera_name,
                person_name,
                1 if is_stranger else 0,
                ev_type,
                round(similarity * 100, 1),
                round(liveness_score * 100, 1),
                snapshot_file,
                face_crop_file,
                notified_channels,
                now_disp,
                now_iso,
                ai_summary,
                round(dwell_seconds, 1),
                round(quality_score, 1),
            ),
        )
        conn.commit()
        return cur.lastrowid


def update_event_ai_summary(event_id: int, ai_summary: str):
    with get_conn() as conn:
        conn.execute("UPDATE security_events SET ai_summary = ? WHERE id = ?", (ai_summary, event_id))
        conn.commit()


def update_event_clip(event_id: int, clip_file: str):
    with get_conn() as conn:
        conn.execute("UPDATE security_events SET clip_file = ? WHERE id = ?", (clip_file, event_id))
        conn.commit()


# ================= AUDIT LOGS & E-MAP =================

def log_audit(action: str, detail: str = "", actor: str = "Admin", role: str = "admin"):
    now = datetime.now().strftime("%H:%M:%S %d/%m/%Y")
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO audit_logs (actor, role, action, detail, created_at) VALUES (?, ?, ?, ?, ?)",
            (actor, role, action, detail, now),
        )
        conn.commit()


def list_audit_logs(limit: int = 80) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


def list_emap_pins() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM emap_pins ORDER BY camera_id ASC").fetchall()
        return [dict(r) for r in rows]


def save_emap_pin(camera_id: int, x_norm: float, y_norm: float):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO emap_pins (camera_id, x_norm, y_norm, updated_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(camera_id) DO UPDATE SET x_norm=excluded.x_norm, y_norm=excluded.y_norm, updated_at=excluded.updated_at""",
            (camera_id, round(x_norm, 4), round(y_norm, 4), now),
        )
        conn.commit()


# ================= ATTENDANCE (CHAM CONG ICTC) =================

def record_attendance(person_id: int, person_name: str, role: str, camera_name: str, work_start_time: str = "08:05"):
    now = datetime.now()
    work_date = now.strftime("%Y-%m-%d")
    now_hms = now.strftime("%H:%M:%S")
    now_hm = now.strftime("%H:%M")
    status = "Đúng giờ" if now_hm <= (work_start_time or "08:05") else "Đi muộn"
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id, check_count FROM attendance_logs WHERE person_id = ? AND work_date = ?",
            (person_id, work_date),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE attendance_logs SET last_out = ?, camera_name = ?, check_count = check_count + 1 WHERE id = ?",
                (now_hms, camera_name, existing["id"]),
            )
        else:
            conn.execute(
                """INSERT INTO attendance_logs
                   (person_id, person_name, role, work_date, first_in, last_out, camera_name, check_count, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)""",
                (person_id, person_name, role, work_date, now_hms, now_hms, camera_name, status),
            )
        conn.commit()


def list_attendance(work_date: str | None = None) -> list[dict]:
    d = work_date or datetime.now().strftime("%Y-%m-%d")
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM attendance_logs WHERE work_date = ? ORDER BY first_in ASC", (d,)
        ).fetchall()
        return [dict(r) for r in rows]


def list_attendance_month(year_month: str | None = None) -> list[dict]:
    ym = year_month or datetime.now().strftime("%Y-%m")
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM attendance_logs WHERE work_date LIKE ? ORDER BY work_date DESC, first_in ASC",
            (f"{ym}%",),
        ).fetchall()
        return [dict(r) for r in rows]


def get_event(event_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM security_events WHERE id = ?", (event_id,)).fetchone()
        return dict(row) if row else None


def update_event_status(event_id: int, status: str, person_name: str | None = None):
    if status not in ("new", "acknowledged", "ignored", "enrolled"):
        return
    with get_conn() as conn:
        if person_name:
            conn.execute(
                "UPDATE security_events SET status = ?, person_name = ?, is_stranger = 0, event_type = 'known' WHERE id = ?",
                (status, person_name, event_id),
            )
        else:
            conn.execute("UPDATE security_events SET status = ? WHERE id = ?", (status, event_id))
        conn.commit()


def list_recent_events(
    limit: int = 50,
    event_type: str | None = None,
    camera_id: int | None = None,
    status: str | None = None,
    query: str | None = None,
) -> list[dict]:
    clauses = []
    params: list = []
    if event_type and event_type != "all":
        if event_type == "alerts":
            clauses.append("event_type IN ('stranger', 'spoofing', 'blacklist', 'loitering', 'fire_smoke', 'person_no_face', 'camera_tamper', 'fall_detected', 'pet_detected', 'phone_usage', 'sleeping_desk', 'desk_absence', 'wifi_csi_motion', 'tamper_fusion')")
        else:
            clauses.append("event_type = ?")
            params.append(event_type)
    if camera_id:
        clauses.append("camera_id = ?")
        params.append(camera_id)
    if status and status != "all":
        clauses.append("status = ?")
        params.append(status)
    if query:
        clauses.append("(person_name LIKE ? OR camera_name LIKE ? OR created_at LIKE ? OR ai_summary LIKE ?)")
        like = f"%{query.strip()}%"
        params.extend([like, like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM security_events {where_sql} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
        return [dict(r) for r in rows]


def get_analytics_summary(days: int = 7) -> dict:
    today_prefix = datetime.now().strftime("%Y-%m-%d")
    since_iso = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d 00:00:00")
    with get_conn() as conn:
        total_events = conn.execute("SELECT COUNT(*) AS c FROM security_events").fetchone()["c"]
        today_strangers = conn.execute(
            "SELECT COUNT(*) AS c FROM security_events WHERE event_type IN ('stranger','spoofing','blacklist','loitering','fire_smoke','person_no_face','camera_tamper','fall_detected','pet_detected','phone_usage','sleeping_desk','desk_absence','wifi_csi_motion','tamper_fusion') AND (created_ts LIKE ? OR created_ts = '')",
            (f"{today_prefix}%",),
        ).fetchone()["c"]
        today_known = conn.execute(
            "SELECT COUNT(*) AS c FROM security_events WHERE event_type = 'known' AND created_ts LIKE ?",
            (f"{today_prefix}%",),
        ).fetchone()["c"]
        unread_alerts = conn.execute(
            "SELECT COUNT(*) AS c FROM security_events WHERE status = 'new' AND event_type IN ('stranger','spoofing','blacklist','loitering','fire_smoke','person_no_face','camera_tamper','fall_detected','pet_detected','phone_usage','sleeping_desk','desk_absence','wifi_csi_motion','tamper_fusion')"
        ).fetchone()["c"]
        spoof_count = conn.execute(
            "SELECT COUNT(*) AS c FROM security_events WHERE event_type = 'spoofing'"
        ).fetchone()["c"]

        # Hourly distribution for last 24h / today
        hourly = [{"hour": h, "alerts": 0, "known": 0} for h in range(24)]
        rows = conn.execute(
            "SELECT event_type, created_ts, created_at FROM security_events WHERE created_ts >= ? OR created_ts = ''",
            (since_iso,),
        ).fetchall()
        for r in rows:
            hour = None
            ts = r["created_ts"] or ""
            if len(ts) >= 13:
                try:
                    hour = int(ts[11:13])
                except ValueError:
                    hour = None
            elif r["created_at"] and len(r["created_at"]) >= 2:
                try:
                    hour = int(r["created_at"][:2])
                except ValueError:
                    hour = None
            if hour is not None and 0 <= hour < 24:
                if r["event_type"] in ("stranger", "spoofing", "blacklist"):
                    hourly[hour]["alerts"] += 1
                else:
                    hourly[hour]["known"] += 1

        # Breakdown by camera
        cam_rows = conn.execute(
            """SELECT camera_name,
                      SUM(CASE WHEN event_type IN ('stranger','spoofing','blacklist') THEN 1 ELSE 0 END) AS alerts,
                      SUM(CASE WHEN event_type = 'known' THEN 1 ELSE 0 END) AS known,
                      COUNT(*) AS total
               FROM security_events
               GROUP BY camera_name
               ORDER BY alerts DESC"""
        ).fetchall()

        known_total = conn.execute("SELECT COUNT(*) AS c FROM known_persons").fetchone()["c"]
        blacklist_total = conn.execute("SELECT COUNT(*) AS c FROM known_persons WHERE category = 'blacklist'").fetchone()["c"]

        return {
            "total_events": total_events,
            "today_strangers": today_strangers,
            "today_known": today_known,
            "unread_alerts": unread_alerts,
            "spoof_count": spoof_count,
            "known_total": known_total,
            "blacklist_total": blacklist_total,
            "hourly": hourly,
            "by_camera": [dict(c) for c in cam_rows],
        }


def cleanup_old_events(retention_days: int) -> list[str]:
    if retention_days <= 0:
        return []
    cutoff = (datetime.now() - timedelta(days=retention_days)).strftime("%Y-%m-%d %H:%M:%S")
    removed_files = []
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, snapshot_file, face_crop_file FROM security_events WHERE created_ts != '' AND created_ts < ?",
            (cutoff,),
        ).fetchall()
        for r in rows:
            if r["snapshot_file"]:
                removed_files.append(r["snapshot_file"])
            if r["face_crop_file"]:
                removed_files.append(r["face_crop_file"])
        conn.execute("DELETE FROM security_events WHERE created_ts != '' AND created_ts < ?", (cutoff,))
        conn.commit()
    return removed_files
