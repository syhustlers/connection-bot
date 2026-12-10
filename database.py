import os
import gzip
import shutil
import sqlite3
from datetime import datetime
from urllib.parse import quote as _url_quote


def _resolve_db_path():
    env_path = (os.environ.get("DB_PATH") or "").strip()
    if env_path:
        return env_path
    if os.path.isdir("/data") and os.access("/data", os.W_OK):
        return "/data/bot_database.db"
    return os.path.abspath("bot_database.db")


DB_PATH = _resolve_db_path()


class _AutoCloseConnection(sqlite3.Connection):
    """`with get_conn() as conn:` commits/rolls back AND closes the connection."""
    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


def get_conn():
    parent_dir = os.path.dirname(DB_PATH)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False, factory=_AutoCloseConnection)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn


def init_db():
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                joined_at TEXT,
                country TEXT,
                language TEXT DEFAULT 'sw',
                activated INTEGER DEFAULT 0
            )
        """)
        c.execute("PRAGMA table_info(users)")
        cols = {row[1] for row in c.fetchall()}
        if "activated" not in cols:
            c.execute("ALTER TABLE users ADD COLUMN activated INTEGER DEFAULT 0")
        if "language" not in cols:
            c.execute("ALTER TABLE users ADD COLUMN language TEXT DEFAULT 'sw'")
        if "country" not in cols:
            c.execute("ALTER TABLE users ADD COLUMN country TEXT")
        if "blocked" not in cols:
            c.execute("ALTER TABLE users ADD COLUMN blocked INTEGER DEFAULT 0")
        if "requested_country" not in cols:
            c.execute("ALTER TABLE users ADD COLUMN requested_country TEXT")
        if "joined_at" not in cols:
            c.execute("ALTER TABLE users ADD COLUMN joined_at TEXT")
            if "joined_date" in cols:
                c.execute("UPDATE users SET joined_at = joined_date WHERE joined_at IS NULL")

        c.execute("""
            CREATE TABLE IF NOT EXISTS referrals (
                referrer_id TEXT,
                referred_id TEXT PRIMARY KEY,
                created_at TEXT
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS seen_images (
                user_id TEXT,
                image_url TEXT,
                PRIMARY KEY (user_id, image_url)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS profile_media (
                image_key TEXT PRIMARY KEY,
                file_id TEXT NOT NULL,
                unique_id TEXT,
                extra INTEGER DEFAULT 0,
                channel_id TEXT
            )
        """)
        c.execute("PRAGMA table_info(profile_media)")
        pm_cols = {row[1] for row in c.fetchall()}
        if "channel_id" not in pm_cols:
            c.execute("ALTER TABLE profile_media ADD COLUMN channel_id TEXT")
        c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        c.execute("""
            CREATE TABLE IF NOT EXISTS channel_approved (
                user_id TEXT PRIMARY KEY,
                approved_at TEXT
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS broadcast_clicks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT,
                target_url TEXT,
                clicked_at TEXT
            )
        """)
        c.execute("PRAGMA table_info(broadcast_clicks)")
        bc_cols = {row[1] for row in c.fetchall()}
        if "broadcast_id" not in bc_cols:
            c.execute("ALTER TABLE broadcast_clicks ADD COLUMN broadcast_id INTEGER")
        c.execute("CREATE INDEX IF NOT EXISTS idx_clicks_broadcast ON broadcast_clicks (broadcast_id)")
        c.execute("""
            CREATE TABLE IF NOT EXISTS broadcasts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT,
                preview TEXT,
                recipients INTEGER DEFAULT 0,
                sent INTEGER DEFAULT 0,
                failed INTEGER DEFAULT 0,
                status TEXT DEFAULT 'running'
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS tracked_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT,
                chat_id INTEGER,
                message_id INTEGER,
                sent_at REAL
            )
        """)
        c.execute("PRAGMA table_info(tracked_messages)")
        tm_cols = {row[1] for row in c.fetchall()}
        if "sent_at" not in tm_cols:
            c.execute("ALTER TABLE tracked_messages ADD COLUMN sent_at REAL")
            if "created_ts" in tm_cols:
                c.execute("UPDATE tracked_messages SET sent_at = created_ts WHERE sent_at IS NULL")

        c.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                user_id TEXT,
                phone TEXT,
                amount TEXT,
                status TEXT
            )
        """)
        conn.commit()


def user_exists(user_id):
    uid = str(user_id)
    with get_conn() as conn:
        row = conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone()
        return row is not None


def add_user(user_id, username, first_name, joined_at):
    uid = str(user_id)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, username, first_name, joined_at, language, activated)
            VALUES (?, ?, ?, ?, 'sw', 0)
            ON CONFLICT(user_id) DO UPDATE SET
                username = COALESCE(excluded.username, users.username),
                first_name = COALESCE(excluded.first_name, users.first_name),
                blocked = 0
            """,
            (uid, username, first_name, joined_at)
        )
        conn.commit()


def set_user_country(user_id, country):
    uid = str(user_id)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, country, language, activated)
            VALUES (?, ?, 'sw', 0)
            ON CONFLICT(user_id) DO UPDATE SET country = excluded.country
            """,
            (uid, country)
        )
        conn.commit()


def get_user_country(user_id):
    uid = str(user_id)
    with get_conn() as conn:
        row = conn.execute("SELECT country FROM users WHERE user_id = ?", (uid,)).fetchone()
        return row[0] if row and row[0] else None


def set_user_language(user_id, language):
    uid = str(user_id)
    lang = "en" if language == "en" else "sw"
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, language, activated)
            VALUES (?, ?, 0)
            ON CONFLICT(user_id) DO UPDATE SET language = excluded.language
            """,
            (uid, lang)
        )
        conn.commit()


def get_user_language(user_id):
    uid = str(user_id)
    with get_conn() as conn:
        row = conn.execute("SELECT language FROM users WHERE user_id = ?", (uid,)).fetchone()
        return row[0] if row and row[0] in ("en", "sw") else "sw"


def set_user_activated(user_id, activated=True):
    uid = str(user_id)
    val = 1 if activated else 0
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, joined_at, language, activated)
            VALUES (?, ?, 'sw', ?)
            ON CONFLICT(user_id) DO UPDATE SET activated = excluded.activated
            """,
            (uid, str(datetime.utcnow()), val)
        )
        conn.commit()


def is_user_activated(user_id):
    uid = str(user_id)
    with get_conn() as conn:
        row = conn.execute("SELECT activated FROM users WHERE user_id = ?", (uid,)).fetchone()
        if row and int(row[0] or 0) == 1:
            return True
        refs = conn.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id = ?", (uid,)).fetchone()
        if refs and int(refs[0] or 0) >= 10:
            return True
        done = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE user_id = ? AND status = 'completed'", (uid,)
        ).fetchone()
        return bool(done and int(done[0] or 0) > 0)


def add_referral_new_user_only(referrer_id, referred_id, existed_before):
    ref_id = str(referrer_id).strip()
    new_id = str(referred_id).strip()
    if existed_before or not ref_id or not new_id or ref_id == new_id:
        return False
    with get_conn() as conn:
        existing_ref = conn.execute("SELECT 1 FROM users WHERE user_id = ?", (ref_id,)).fetchone()
        if not existing_ref:
            return False
        already_counted = conn.execute("SELECT 1 FROM referrals WHERE referred_id = ?", (new_id,)).fetchone()
        if already_counted:
            return False
        conn.execute(
            "INSERT INTO referrals (referrer_id, referred_id, created_at) VALUES (?, ?, ?)",
            (ref_id, new_id, str(datetime.utcnow()))
        )
        conn.commit()
        return True


def get_referral_count(user_id):
    uid = str(user_id)
    with get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id = ?", (uid,)).fetchone()
        return int(row[0] or 0) if row else 0


def get_all_users():
    with get_conn() as conn:
        rows = conn.execute("SELECT user_id FROM users").fetchall()
        return [r[0] for r in rows if r and r[0]]


def get_broadcast_users():
    """Users who have NOT blocked the bot."""
    with get_conn() as conn:
        rows = conn.execute("SELECT user_id FROM users WHERE COALESCE(blocked, 0) = 0").fetchall()
        return [r[0] for r in rows if r and r[0]]


def mark_user_blocked(user_id):
    with get_conn() as conn:
        conn.execute("UPDATE users SET blocked = 1 WHERE user_id = ?", (str(user_id),))
        conn.commit()


def get_blocked_count():
    with get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) FROM users WHERE COALESCE(blocked, 0) = 1").fetchone()
        return int(row[0] or 0) if row else 0


def set_profile_file_id(image_key, file_id, unique_id=None, extra=False, channel_id=None):
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO profile_media (image_key, file_id, unique_id, extra, channel_id)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(image_key) DO UPDATE SET
                file_id = excluded.file_id,
                unique_id = excluded.unique_id,
                channel_id = excluded.channel_id
            """,
            (image_key, file_id, unique_id, 1 if extra else 0, None if channel_id is None else str(channel_id))
        )
        conn.commit()


def get_profile_media_rows():
    """{image_key: (file_id, extra, channel_id)}"""
    with get_conn() as conn:
        rows = conn.execute("SELECT image_key, file_id, extra, channel_id FROM profile_media").fetchall()
        return {r[0]: (r[1], int(r[2] or 0), r[3]) for r in rows}


def delete_profile_media(image_key):
    with get_conn() as conn:
        conn.execute("DELETE FROM profile_media WHERE image_key = ?", (image_key,))
        conn.commit()


def get_setting(key, default=None):
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row and row[0] is not None else default


def set_setting(key, value):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value))
        )
        conn.commit()


def mark_channel_approved(user_id):
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO channel_approved (user_id, approved_at) VALUES (?, ?)",
            (str(user_id), str(datetime.utcnow()))
        )
        conn.commit()


def clear_channel_approved():
    with get_conn() as conn:
        conn.execute("DELETE FROM channel_approved")
        conn.commit()


def is_channel_approved(user_id):
    with get_conn() as conn:
        return conn.execute("SELECT 1 FROM channel_approved WHERE user_id = ?", (str(user_id),)).fetchone() is not None


def get_profile_file_ids():
    with get_conn() as conn:
        rows = conn.execute("SELECT image_key, file_id FROM profile_media").fetchall()
        return {r[0]: r[1] for r in rows}


def get_extra_profile_keys():
    """Pictures added by posting in the channel (not part of the IMAGES list)."""
    with get_conn() as conn:
        rows = conn.execute("SELECT image_key FROM profile_media WHERE extra = 1 ORDER BY rowid").fetchall()
        return [r[0] for r in rows]


def profile_unique_id_exists(unique_id):
    with get_conn() as conn:
        row = conn.execute("SELECT 1 FROM profile_media WHERE unique_id = ?", (unique_id,)).fetchone()
        return row is not None


def get_total_users_count():
    with get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) FROM users").fetchone()
        return int(row[0] or 0) if row else 0


def get_users_by_country_counts():
    tracked = ["Tanzania", "Kenya", "Uganda", "Ghana", "Nigeria", "Zimbabwe", "Ethiopia"]
    counts = {name: 0 for name in tracked}
    counts["Unset"] = 0
    with get_conn() as conn:
        rows = conn.execute("SELECT country, COUNT(*) FROM users GROUP BY country").fetchall()
        for country_val, cnt in rows:
            if country_val in counts:
                counts[country_val] = int(cnt or 0)
            else:
                counts["Unset"] += int(cnt or 0)
    return counts


def get_seen_images(user_id):
    uid = str(user_id)
    with get_conn() as conn:
        rows = conn.execute("SELECT image_url FROM seen_images WHERE user_id = ?", (uid,)).fetchall()
        return {r[0] for r in rows if r and r[0]}


def add_seen_image(user_id, image_url):
    uid = str(user_id)
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO seen_images (user_id, image_url) VALUES (?, ?)",
            (uid, image_url)
        )
        conn.commit()


def reset_seen_images(user_id):
    uid = str(user_id)
    with get_conn() as conn:
        conn.execute("DELETE FROM seen_images WHERE user_id = ?", (uid,))
        conn.commit()


def get_order_details(order_id):
    oid = str(order_id).strip()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT user_id, phone, amount, status FROM orders WHERE order_id = ?",
            (oid,)
        ).fetchone()
        return row


def log_broadcast_click(user_id, target_url, broadcast_id=None):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO broadcast_clicks (user_id, target_url, clicked_at, broadcast_id) VALUES (?, ?, ?, ?)",
            (str(user_id), target_url, str(datetime.utcnow()), broadcast_id)
        )
        conn.commit()


def create_broadcast(preview, recipients):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO broadcasts (created_at, preview, recipients, status) VALUES (?, ?, ?, 'running')",
            (str(datetime.utcnow()), (preview or "")[:120], int(recipients))
        )
        conn.commit()
        return cur.lastrowid


def finish_broadcast(broadcast_id, sent, failed, status):
    with get_conn() as conn:
        conn.execute(
            "UPDATE broadcasts SET sent = ?, failed = ?, status = ? WHERE id = ?",
            (int(sent), int(failed), status, int(broadcast_id))
        )
        conn.commit()


_BROADCAST_SELECT = """
    SELECT b.id, b.created_at, b.preview, b.recipients, b.sent, b.failed, b.status,
           (SELECT COUNT(*) FROM broadcast_clicks c WHERE c.broadcast_id = b.id),
           (SELECT COUNT(DISTINCT CASE WHEN c.user_id != 'unknown' THEN c.user_id END)
              FROM broadcast_clicks c WHERE c.broadcast_id = b.id)
    FROM broadcasts b
"""


def get_recent_broadcasts(limit=8):
    with get_conn() as conn:
        return conn.execute(_BROADCAST_SELECT + " ORDER BY b.id DESC LIMIT ?", (int(limit),)).fetchall()


def get_broadcast_click_detail(broadcast_id):
    """-> (summary_row or None, [(target_url, total_clicks, unique_users), ...])"""
    with get_conn() as conn:
        head = conn.execute(_BROADCAST_SELECT + " WHERE b.id = ?", (int(broadcast_id),)).fetchone()
        links = conn.execute(
            """
            SELECT target_url, COUNT(*),
                   COUNT(DISTINCT CASE WHEN user_id != 'unknown' THEN user_id END)
            FROM broadcast_clicks WHERE broadcast_id = ?
            GROUP BY target_url ORDER BY COUNT(*) DESC LIMIT 15
            """,
            (int(broadcast_id),)
        ).fetchall()
        return head, links


def get_untracked_click_total():
    """Clicks that are not tied to any broadcast (old links)."""
    with get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) FROM broadcast_clicks WHERE broadcast_id IS NULL").fetchone()
        return int(row[0] or 0) if row else 0


def set_user_requested_country(user_id, country_name):
    with get_conn() as conn:
        conn.execute("UPDATE users SET requested_country = ? WHERE user_id = ?", (country_name, str(user_id)))
        conn.commit()


def get_top_requested_countries(limit=10):
    """[(country_name, users), ...] most requested first (case-insensitive grouping)."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT MIN(requested_country), COUNT(*) FROM users
            WHERE requested_country IS NOT NULL AND requested_country != ''
            GROUP BY LOWER(requested_country)
            ORDER BY COUNT(*) DESC, MIN(requested_country) ASC LIMIT ?
            """,
            (int(limit),)
        ).fetchall()
        return [(r[0], int(r[1])) for r in rows]


def get_requested_countries_total():
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM users WHERE requested_country IS NOT NULL AND requested_country != ''"
        ).fetchone()
        return int(row[0] or 0) if row else 0


def track_user_message(user_id, chat_id, message_id, sent_at):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO tracked_messages (user_id, chat_id, message_id, sent_at) VALUES (?, ?, ?, ?)",
            (str(user_id), int(chat_id), int(message_id), float(sent_at))
        )
        conn.commit()


def get_expired_messages(cutoff_ts):
    with get_conn() as conn:
        return conn.execute(
            "SELECT id, user_id, chat_id, message_id FROM tracked_messages WHERE sent_at <= ?",
            (float(cutoff_ts),)
        ).fetchall()


def delete_tracked_messages_by_ids(row_ids):
    if not row_ids:
        return
    placeholders = ",".join("?" for _ in row_ids)
    with get_conn() as conn:
        conn.execute(f"DELETE FROM tracked_messages WHERE id IN ({placeholders})", list(row_ids))
        conn.commit()



# =====================================================================
#  BACKUP / RESTORE (used by the admin panel)
# =====================================================================
MAX_RESTORE_UNPACKED_BYTES = 600 * 1024 * 1024


def _count(conn, table, where=""):
    try:
        return int(conn.execute(f"SELECT COUNT(*) FROM {table} {where}").fetchone()[0])
    except sqlite3.Error:
        return None


def _summary_from_conn(conn, size_bytes):
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return {
        "users": _count(conn, "users"),
        "activated": _count(conn, "users", "WHERE activated = 1"),
        "blocked": _count(conn, "users", "WHERE blocked = 1"),
        "profile_pictures": _count(conn, "profile_media") if "profile_media" in tables else 0,
        "seen_images": _count(conn, "seen_images"),
        "referrals": _count(conn, "referrals"),
        "size_bytes": size_bytes,
        "has_users_table": "users" in tables,
    }


def db_summary(path):
    """Check a database FILE (read-only) and count its main data. Raises ValueError if unusable."""
    conn = sqlite3.connect("file:%s?mode=ro" % _url_quote(os.path.abspath(path)), uri=True, timeout=30)
    try:
        try:
            check = conn.execute("PRAGMA integrity_check").fetchone()[0]
        except sqlite3.DatabaseError as exc:
            raise ValueError("Faili si database sahihi ya SQLite.") from exc
        if check != "ok":
            raise ValueError("Database imeharibika: " + str(check)[:100])
        summary = _summary_from_conn(conn, os.path.getsize(path))
        if not summary["has_users_table"]:
            raise ValueError("Hii si database ya bot hii (hakuna jedwali la users).")
        return summary
    finally:
        conn.close()


def live_db_summary():
    with get_conn() as conn:
        size = os.path.getsize(DB_PATH) if os.path.exists(DB_PATH) else 0
        return _summary_from_conn(conn, size)


def create_backup_copy(dest_path):
    """Consistent single-file copy of the LIVE database (includes data still sitting in the WAL)."""
    src = sqlite3.connect(DB_PATH, timeout=60)
    try:
        dst = sqlite3.connect(dest_path)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
            dst.commit()
        finally:
            dst.close()
    finally:
        src.close()


def compress_file(src_path, dst_path):
    with open(src_path, "rb") as fin, gzip.open(dst_path, "wb", compresslevel=9) as fout:
        shutil.copyfileobj(fin, fout)


def prepare_plain_db(uploaded_path, out_path):
    """Accepts .db or .db.gz and writes a plain SQLite file to out_path."""
    with open(uploaded_path, "rb") as fh:
        magic = fh.read(2)
    if magic == b"\x1f\x8b":
        written = 0
        with gzip.open(uploaded_path, "rb") as fin, open(out_path, "wb") as fout:
            while True:
                chunk = fin.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_RESTORE_UNPACKED_BYTES:
                    raise ValueError("Faili ni kubwa mno baada ya kufunguliwa.")
                fout.write(chunk)
    else:
        shutil.copyfile(uploaded_path, out_path)
    return out_path


def restore_from_file(plain_db_path):
    """Replace everything in the live database with the backup. A safety copy of the current data is kept."""
    db_summary(plain_db_path)  # validates (raises ValueError if bad)
    if os.path.exists(DB_PATH):
        create_backup_copy(DB_PATH + ".before_restore")
    src = sqlite3.connect(plain_db_path, timeout=60)
    try:
        dst = sqlite3.connect(DB_PATH, timeout=60)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    init_db()  # adds any newer columns/tables to an older backup
