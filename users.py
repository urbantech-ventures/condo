"""
User management module for yacy-search.

Provides authentication, session management, and saved comparison
persistence backed by a local SQLite database (users.db).
"""

import hashlib
import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "users.db")

SESSION_LIFETIME = timedelta(days=7)
SESSION_LIFETIME_LONG = timedelta(days=30)
DEFAULT_SNAPSHOT_INTERVAL_DAYS = 49  # 7 weeks


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# ---------------------------------------------------------------------------
# Schema / bootstrap
# ---------------------------------------------------------------------------

def init_db():
    """Create all tables and seed the default admin account if the users
    table is empty."""
    conn = _connect()
    cur = conn.cursor()

    cur.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            username    TEXT    NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            salt        TEXT    NOT NULL,
            role        TEXT    NOT NULL DEFAULT 'user',
            created_at  TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sessions (
            token       TEXT PRIMARY KEY,
            user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at  TEXT    NOT NULL,
            expires_at  TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS saved_comparisons (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name        TEXT    NOT NULL,
            pinned_hosts TEXT   NOT NULL,
            created_at  TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS comparison_snapshots (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            comparison_id   INTEGER NOT NULL REFERENCES saved_comparisons(id) ON DELETE CASCADE,
            snapshot_at     TEXT    NOT NULL,
            data            TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS user_categories (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name        TEXT    NOT NULL,
            keywords    TEXT    NOT NULL DEFAULT '[]',
            created_at  TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS user_profiles (
            user_id     INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            email       TEXT    NOT NULL DEFAULT '',
            interests   TEXT    NOT NULL DEFAULT '[]',
            email_freq  TEXT    NOT NULL DEFAULT 'weekly',
            last_email  TEXT    NOT NULL DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS email_config (
            key         TEXT PRIMARY KEY,
            value       TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS notifications (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            comparison_id   INTEGER REFERENCES saved_comparisons(id) ON DELETE CASCADE,
            type            TEXT    NOT NULL,
            message         TEXT    NOT NULL,
            data            TEXT    NOT NULL DEFAULT '{}',
            read            INTEGER NOT NULL DEFAULT 0,
            created_at      TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS invite_codes (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            code            TEXT    NOT NULL UNIQUE,
            features        TEXT    NOT NULL DEFAULT '[]',
            created_by      INTEGER NOT NULL REFERENCES users(id),
            redeemed_by     INTEGER REFERENCES users(id),
            created_at      TEXT    NOT NULL,
            redeemed_at     TEXT,
            expires_at      TEXT,
            max_uses        INTEGER NOT NULL DEFAULT 1,
            use_count       INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS user_features (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            feature         TEXT    NOT NULL,
            granted_at      TEXT    NOT NULL,
            granted_via     INTEGER REFERENCES invite_codes(id),
            UNIQUE(user_id, feature)
        );
    """)

    row = cur.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
    if row["cnt"] == 0:
        _create_user_internal(cur, "admin", "admin", role="admin")

    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Password helpers
# ---------------------------------------------------------------------------

def hash_password(password: str, salt: str) -> str:
    """Return the hex SHA-256 digest of *salt* + *password*."""
    return hashlib.sha256((salt + password).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# User CRUD
# ---------------------------------------------------------------------------

def _create_user_internal(cur, username, password, role="user"):
    """Insert a user row using an existing cursor (no commit)."""
    salt = secrets.token_hex(16)
    pw_hash = hash_password(password, salt)
    now = datetime.now(timezone.utc).isoformat()
    cur.execute(
        "INSERT INTO users (username, password_hash, salt, role, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (username, pw_hash, salt, role, now),
    )
    return {
        "id": cur.lastrowid,
        "username": username,
        "role": role,
        "created_at": now,
    }


def create_user(username: str, password: str, role: str = "user") -> dict:
    """Create a new user and return a dict with id, username, role,
    created_at.  Raises sqlite3.IntegrityError on duplicate username."""
    conn = _connect()
    cur = conn.cursor()
    result = _create_user_internal(cur, username, password, role)
    conn.commit()
    conn.close()
    return result


def verify_password(username: str, password: str):
    """Return a user dict (id, username, role) if credentials are valid,
    otherwise ``None``."""
    conn = _connect()
    row = conn.execute(
        "SELECT id, username, password_hash, salt, role FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    conn.close()

    if row is None:
        return None

    expected = hash_password(password, row["salt"])
    if not secrets.compare_digest(expected, row["password_hash"]):
        return None

    return {"id": row["id"], "username": row["username"], "role": row["role"]}


def list_users() -> list:
    """Return all users (without password hashes or salts)."""
    conn = _connect()
    rows = conn.execute(
        "SELECT id, username, role, created_at FROM users ORDER BY id"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_user(user_id: int, username: str, role: str):
    """Update username and role for a given user id."""
    conn = _connect()
    conn.execute(
        "UPDATE users SET username = ?, role = ? WHERE id = ?",
        (username, role, user_id),
    )
    conn.commit()
    conn.close()


def change_password(user_id: int, new_password: str):
    """Set a new password (with fresh salt) for an existing user."""
    salt = secrets.token_hex(16)
    pw_hash = hash_password(new_password, salt)
    conn = _connect()
    conn.execute(
        "UPDATE users SET password_hash = ?, salt = ? WHERE id = ?",
        (pw_hash, salt, user_id),
    )
    conn.commit()
    conn.close()


def delete_user(user_id: int):
    """Delete a user and (via CASCADE) all their sessions, comparisons, and
    snapshots."""
    conn = _connect()
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

def _cleanup_expired(conn):
    """Remove all sessions past their expiry time."""
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
    conn.commit()


def create_session(user_id: int, long_lived: bool = False) -> str:
    """Create a new session token for *user_id* and return it.
    If *long_lived* is True, session lasts 30 days instead of 7."""
    token = secrets.token_hex(32)
    now = datetime.now(timezone.utc)
    lifetime = SESSION_LIFETIME_LONG if long_lived else SESSION_LIFETIME
    expires = now + lifetime
    conn = _connect()
    conn.execute(
        "INSERT INTO sessions (token, user_id, created_at, expires_at) "
        "VALUES (?, ?, ?, ?)",
        (token, user_id, now.isoformat(), expires.isoformat()),
    )
    conn.commit()
    conn.close()
    return token


def get_session(token: str):
    """Return ``{id, username, role}`` for the user owning *token*, or
    ``None`` if the token is missing / expired.  Expired sessions are
    cleaned up as a side-effect."""
    conn = _connect()
    _cleanup_expired(conn)

    row = conn.execute(
        "SELECT u.id, u.username, u.role, s.expires_at "
        "FROM sessions s JOIN users u ON s.user_id = u.id "
        "WHERE s.token = ?",
        (token,),
    ).fetchone()
    conn.close()

    if row is None:
        return None

    expires = datetime.fromisoformat(row["expires_at"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < datetime.now(timezone.utc):
        return None

    return {"id": row["id"], "username": row["username"], "role": row["role"]}


def delete_session(token: str):
    """Explicitly invalidate a session."""
    conn = _connect()
    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Saved comparisons
# ---------------------------------------------------------------------------

def save_comparison(user_id: int, name: str, pinned_hosts: list,
                    interval_days: int = None) -> int:
    """Persist a named comparison and return its row id."""
    if interval_days is None:
        interval_days = DEFAULT_SNAPSHOT_INTERVAL_DAYS
    conn = _connect()
    # Ensure column exists (migration for existing DBs)
    try:
        conn.execute("ALTER TABLE saved_comparisons ADD COLUMN interval_days INTEGER NOT NULL DEFAULT 49")
    except sqlite3.OperationalError:
        pass  # column already exists
    now = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        "INSERT INTO saved_comparisons (user_id, name, pinned_hosts, created_at, interval_days) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, name, json.dumps(pinned_hosts), now, interval_days),
    )
    comp_id = cur.lastrowid
    conn.commit()
    conn.close()
    return comp_id


def list_comparisons(user_id: int) -> list:
    """Return all saved comparisons for a user."""
    conn = _connect()
    rows = conn.execute(
        "SELECT sc.id, sc.name, sc.pinned_hosts, sc.created_at, "
        "COALESCE(sc.interval_days, 49) AS interval_days, "
        "COUNT(cs.id) AS snapshot_count "
        "FROM saved_comparisons sc "
        "LEFT JOIN comparison_snapshots cs ON cs.comparison_id = sc.id "
        "WHERE sc.user_id = ? "
        "GROUP BY sc.id ORDER BY sc.created_at DESC",
        (user_id,),
    ).fetchall()
    conn.close()
    results = []
    for r in rows:
        d = dict(r)
        d["pinned_hosts"] = json.loads(d["pinned_hosts"])
        results.append(d)
    return results


def update_comparison_interval(comparison_id: int, user_id: int, interval_days: int):
    """Update the snapshot interval for a comparison owned by user_id."""
    conn = _connect()
    conn.execute(
        "UPDATE saved_comparisons SET interval_days = ? WHERE id = ? AND user_id = ?",
        (interval_days, comparison_id, user_id),
    )
    conn.commit()
    conn.close()


def get_comparison(comparison_id: int, user_id: int):
    """Return a single comparison dict or ``None`` if not found / not
    owned by *user_id*."""
    conn = _connect()
    row = conn.execute(
        "SELECT id, user_id, name, pinned_hosts, created_at "
        "FROM saved_comparisons WHERE id = ? AND user_id = ?",
        (comparison_id, user_id),
    ).fetchone()
    conn.close()

    if row is None:
        return None

    d = dict(row)
    d["pinned_hosts"] = json.loads(d["pinned_hosts"])
    return d


def delete_comparison(comparison_id: int, user_id: int):
    """Delete a comparison (and its snapshots via CASCADE) if owned by
    *user_id*."""
    conn = _connect()
    conn.execute(
        "DELETE FROM saved_comparisons WHERE id = ? AND user_id = ?",
        (comparison_id, user_id),
    )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Comparison snapshots
# ---------------------------------------------------------------------------

def add_snapshot(comparison_id: int, data_json: str):
    """Append a point-in-time snapshot to an existing comparison."""
    now = datetime.now(timezone.utc).isoformat()
    conn = _connect()
    conn.execute(
        "INSERT INTO comparison_snapshots (comparison_id, snapshot_at, data) "
        "VALUES (?, ?, ?)",
        (comparison_id, now, data_json),
    )
    conn.commit()
    conn.close()


def get_history(comparison_id: int, user_id: int) -> list:
    """Return all snapshots for a comparison, provided the comparison
    belongs to *user_id*."""
    conn = _connect()
    # Verify ownership first.
    owner = conn.execute(
        "SELECT id FROM saved_comparisons WHERE id = ? AND user_id = ?",
        (comparison_id, user_id),
    ).fetchone()

    if owner is None:
        conn.close()
        return []

    rows = conn.execute(
        "SELECT id, comparison_id, snapshot_at, data "
        "FROM comparison_snapshots WHERE comparison_id = ? ORDER BY snapshot_at",
        (comparison_id,),
    ).fetchall()
    conn.close()

    results = []
    for r in rows:
        d = dict(r)
        d["data"] = json.loads(d["data"])
        results.append(d)
    return results


# ---------------------------------------------------------------------------
# User categories
# ---------------------------------------------------------------------------

def save_user_category(user_id: int, name: str, keywords: list) -> int:
    """Create a personal category for a user. Returns the row id."""
    conn = _connect()
    now = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        "INSERT INTO user_categories (user_id, name, keywords, created_at) "
        "VALUES (?, ?, ?, ?)",
        (user_id, name, json.dumps(keywords), now),
    )
    cid = cur.lastrowid
    conn.commit()
    conn.close()
    return cid


def list_user_categories(user_id: int) -> list:
    """Return all custom categories for a user."""
    conn = _connect()
    rows = conn.execute(
        "SELECT id, name, keywords, created_at "
        "FROM user_categories WHERE user_id = ? ORDER BY created_at DESC",
        (user_id,),
    ).fetchall()
    conn.close()
    results = []
    for r in rows:
        d = dict(r)
        d["keywords"] = json.loads(d["keywords"])
        results.append(d)
    return results


def update_user_category(cat_id: int, user_id: int, name: str, keywords: list):
    """Update a user category's name and keywords."""
    conn = _connect()
    conn.execute(
        "UPDATE user_categories SET name = ?, keywords = ? WHERE id = ? AND user_id = ?",
        (name, json.dumps(keywords), cat_id, user_id),
    )
    conn.commit()
    conn.close()


def delete_user_category(cat_id: int, user_id: int):
    """Delete a user category owned by user_id."""
    conn = _connect()
    conn.execute(
        "DELETE FROM user_categories WHERE id = ? AND user_id = ?",
        (cat_id, user_id),
    )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------

def create_notification(user_id: int, comparison_id: int, ntype: str,
                        message: str, data: dict = None) -> int:
    """Create a notification and return its id."""
    conn = _connect()
    now = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        "INSERT INTO notifications (user_id, comparison_id, type, message, data, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, comparison_id, ntype, message, json.dumps(data or {}), now),
    )
    nid = cur.lastrowid
    conn.commit()
    conn.close()
    return nid


def list_notifications(user_id: int, limit: int = 50) -> list:
    """Return recent notifications for a user."""
    conn = _connect()
    rows = conn.execute(
        "SELECT id, comparison_id, type, message, data, read, created_at "
        "FROM notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()
    conn.close()
    results = []
    for r in rows:
        d = dict(r)
        d["data"] = json.loads(d["data"])
        d["read"] = bool(d["read"])
        results.append(d)
    return results


def count_unread(user_id: int) -> int:
    """Return number of unread notifications."""
    conn = _connect()
    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM notifications WHERE user_id = ? AND read = 0",
        (user_id,),
    ).fetchone()
    conn.close()
    return row["cnt"]


def mark_read(notification_id: int, user_id: int):
    """Mark a single notification as read."""
    conn = _connect()
    conn.execute(
        "UPDATE notifications SET read = 1 WHERE id = ? AND user_id = ?",
        (notification_id, user_id),
    )
    conn.commit()
    conn.close()


def mark_all_read(user_id: int):
    """Mark all notifications as read for a user."""
    conn = _connect()
    conn.execute(
        "UPDATE notifications SET read = 1 WHERE user_id = ?",
        (user_id,),
    )
    conn.commit()
    conn.close()


def get_all_saved_comparisons() -> list:
    """Return all saved comparisons across all users (for background thread)."""
    conn = _connect()
    rows = conn.execute(
        "SELECT sc.id, sc.user_id, sc.name, sc.pinned_hosts, "
        "COALESCE(sc.interval_days, 49) AS interval_days "
        "FROM saved_comparisons sc"
    ).fetchall()
    conn.close()
    results = []
    for r in rows:
        d = dict(r)
        d["pinned_hosts"] = json.loads(d["pinned_hosts"])
        results.append(d)
    return results


def get_latest_snapshot(comparison_id: int):
    """Return the most recent snapshot for a comparison, or None."""
    conn = _connect()
    row = conn.execute(
        "SELECT id, comparison_id, snapshot_at, data "
        "FROM comparison_snapshots WHERE comparison_id = ? "
        "ORDER BY snapshot_at DESC LIMIT 1",
        (comparison_id,),
    ).fetchone()
    conn.close()
    if row is None:
        return None
    d = dict(row)
    d["data"] = json.loads(d["data"])
    return d


# ---------------------------------------------------------------------------
# User profiles (email, interests, frequency)
# ---------------------------------------------------------------------------

def get_profile(user_id: int) -> dict:
    conn = _connect()
    row = conn.execute(
        "SELECT user_id, email, interests, email_freq, last_email "
        "FROM user_profiles WHERE user_id = ?", (user_id,)
    ).fetchone()
    conn.close()
    if row is None:
        return {"user_id": user_id, "email": "", "interests": [], "email_freq": "weekly", "last_email": ""}
    d = dict(row)
    d["interests"] = json.loads(d["interests"])
    return d


def save_profile(user_id: int, email: str, interests: list, email_freq: str):
    conn = _connect()
    conn.execute(
        "INSERT INTO user_profiles (user_id, email, interests, email_freq) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET email=?, interests=?, email_freq=?",
        (user_id, email, json.dumps(interests), email_freq,
         email, json.dumps(interests), email_freq),
    )
    conn.commit()
    conn.close()


def update_last_email(user_id: int):
    now = datetime.now(timezone.utc).isoformat()
    conn = _connect()
    conn.execute(
        "UPDATE user_profiles SET last_email = ? WHERE user_id = ?",
        (now, user_id),
    )
    conn.commit()
    conn.close()


def get_users_due_for_email() -> list:
    """Return users whose email is due based on their frequency setting."""
    conn = _connect()
    rows = conn.execute(
        "SELECT u.id, u.username, p.email, p.interests, p.email_freq, p.last_email "
        "FROM users u JOIN user_profiles p ON u.id = p.user_id "
        "WHERE p.email != ''"
    ).fetchall()
    conn.close()

    now = datetime.now(timezone.utc)
    due = []
    for r in rows:
        d = dict(r)
        d["interests"] = json.loads(d["interests"])
        last = d["last_email"]
        if not last:
            due.append(d)
            continue
        last_dt = datetime.fromisoformat(last)
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        freq = d["email_freq"]
        if freq == "daily" and (now - last_dt).total_seconds() >= 86400:
            due.append(d)
        elif freq == "weekly" and (now - last_dt).total_seconds() >= 604800:
            due.append(d)
        elif freq == "monthly" and (now - last_dt).total_seconds() >= 2592000:
            due.append(d)
    return due


# ---------------------------------------------------------------------------
# Email config (admin)
# ---------------------------------------------------------------------------

def get_email_config() -> dict:
    conn = _connect()
    rows = conn.execute("SELECT key, value FROM email_config").fetchall()
    conn.close()
    cfg = {
        "smtp_host": "127.0.0.1",
        "smtp_port": "2525",
        "smtp_user": "",
        "smtp_pass": "",
        "smtp_tls": "false",
        "from_addr": "noreply@example.invalid",
        "enabled": "false",
    }
    for r in rows:
        cfg[r["key"]] = r["value"]
    return cfg


def save_email_config(cfg: dict):
    conn = _connect()
    for k, v in cfg.items():
        conn.execute(
            "INSERT INTO email_config (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=?",
            (k, v, v),
        )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Invite Codes & Feature Gates
# ---------------------------------------------------------------------------

# All available features that can be gated
FEATURES = {
    'search':       'Search & Pin',
    'finance':      'Financial Data & Terminal',
    'comparisons':  'Saved Comparisons & Snapshots',
    'discovery':    'Site Discovery & AI',
    'email':        'Email Digest & Notifications',
    'categories':   'Custom Categories',
}


def generate_invite_code(admin_user_id: int, features: list, max_uses: int = 1,
                         expires_days: int = 30) -> dict:
    """Generate an invite code with specified feature access.
    Returns the invite code record."""
    code = secrets.token_urlsafe(12)  # 16-char URL-safe code
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(days=expires_days)).isoformat() if expires_days else None
    conn = _connect()
    conn.execute(
        "INSERT INTO invite_codes (code, features, created_by, created_at, expires_at, max_uses) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (code, json.dumps(features), admin_user_id, now.isoformat(), expires, max_uses),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM invite_codes WHERE code = ?", (code,)).fetchone()
    conn.close()
    d = dict(row)
    d['features'] = json.loads(d['features'])
    return d


def validate_invite_code(code: str) -> dict | None:
    """Check if an invite code is valid (exists, not expired, not fully used).
    Returns the code record or None."""
    conn = _connect()
    row = conn.execute("SELECT * FROM invite_codes WHERE code = ?", (code,)).fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    # Check expiry
    if d['expires_at']:
        exp = datetime.fromisoformat(d['expires_at'])
        if datetime.now(timezone.utc) > exp:
            return None
    # Check uses
    if d['use_count'] >= d['max_uses']:
        return None
    d['features'] = json.loads(d['features'])
    return d


def redeem_invite_code(code: str, user_id: int) -> bool:
    """Redeem an invite code for a user, granting all its features.
    Returns True on success, False if code invalid."""
    invite = validate_invite_code(code)
    if not invite:
        return False
    now = datetime.now(timezone.utc).isoformat()
    conn = _connect()
    # Increment use count and record redemption
    conn.execute(
        "UPDATE invite_codes SET use_count = use_count + 1, redeemed_by = ?, redeemed_at = ? "
        "WHERE code = ?",
        (user_id, now, code),
    )
    # Grant features
    for feature in invite['features']:
        conn.execute(
            "INSERT OR IGNORE INTO user_features (user_id, feature, granted_at, granted_via) "
            "VALUES (?, ?, ?, ?)",
            (user_id, feature, now, invite['id']),
        )
    conn.commit()
    conn.close()
    return True


def get_user_features(user_id: int) -> list:
    """Get list of feature names this user has access to."""
    conn = _connect()
    # Check if admin — admins get all features
    user = conn.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
    if user and user['role'] == 'admin':
        conn.close()
        return list(FEATURES.keys())
    rows = conn.execute(
        "SELECT feature FROM user_features WHERE user_id = ?", (user_id,)
    ).fetchall()
    conn.close()
    return [r['feature'] for r in rows]


def has_feature(user_id: int, feature: str) -> bool:
    """Check if a user has access to a specific feature."""
    return feature in get_user_features(user_id)


def grant_feature(user_id: int, feature: str, invite_code_id: int = None):
    """Directly grant a feature to a user (admin action)."""
    now = datetime.now(timezone.utc).isoformat()
    conn = _connect()
    conn.execute(
        "INSERT OR IGNORE INTO user_features (user_id, feature, granted_at, granted_via) "
        "VALUES (?, ?, ?, ?)",
        (user_id, feature, now, invite_code_id),
    )
    conn.commit()
    conn.close()


def revoke_feature(user_id: int, feature: str):
    """Remove a feature from a user."""
    conn = _connect()
    conn.execute(
        "DELETE FROM user_features WHERE user_id = ? AND feature = ?",
        (user_id, feature),
    )
    conn.commit()
    conn.close()


def set_user_features(user_id: int, features: list):
    """Replace all features for a user with the given list."""
    now = datetime.now(timezone.utc).isoformat()
    conn = _connect()
    conn.execute("DELETE FROM user_features WHERE user_id = ?", (user_id,))
    for f in features:
        conn.execute(
            "INSERT INTO user_features (user_id, feature, granted_at) VALUES (?, ?, ?)",
            (user_id, f, now),
        )
    conn.commit()
    conn.close()


def list_invite_codes(include_expired: bool = False) -> list:
    """List all invite codes (for admin panel)."""
    conn = _connect()
    if include_expired:
        rows = conn.execute(
            "SELECT ic.*, u.username AS created_by_name "
            "FROM invite_codes ic LEFT JOIN users u ON ic.created_by = u.id "
            "ORDER BY ic.created_at DESC"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT ic.*, u.username AS created_by_name "
            "FROM invite_codes ic LEFT JOIN users u ON ic.created_by = u.id "
            "WHERE ic.expires_at IS NULL OR ic.expires_at > ? "
            "ORDER BY ic.created_at DESC",
            (datetime.now(timezone.utc).isoformat(),),
        ).fetchall()
    conn.close()
    results = []
    for r in rows:
        d = dict(r)
        d['features'] = json.loads(d['features'])
        results.append(d)
    return results


def delete_invite_code(code_id: int):
    """Delete an invite code."""
    conn = _connect()
    conn.execute("DELETE FROM invite_codes WHERE id = ?", (code_id,))
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# WorkOS Auth Abstraction (prepared for future integration)
# ---------------------------------------------------------------------------
# When WORKOS_API_KEY and WORKOS_CLIENT_ID are set in the environment,
# auth functions will delegate to WorkOS. Otherwise, the current SQLite
# auth system is used.
#
# To enable WorkOS:
#   1. Set WORKOS_API_KEY, WORKOS_CLIENT_ID in .env
#   2. Configure redirect URI in WorkOS dashboard
#   3. The login flow changes from username/password to OAuth redirect
#
# Functions prepared for WorkOS override:
#   - get_auth_provider() -> 'local' | 'workos'
#   - get_workos_login_url(redirect_uri) -> str
#   - handle_workos_callback(code) -> user dict
#   - sync_workos_user(workos_user) -> local user dict

def get_auth_provider() -> str:
    """Return the active auth provider: 'local' or 'workos'."""
    if os.environ.get('WORKOS_API_KEY') and os.environ.get('WORKOS_CLIENT_ID'):
        return 'workos'
    return 'local'


def get_workos_login_url(redirect_uri: str) -> str | None:
    """Get the WorkOS AuthKit authorization URL.
    Returns None if WorkOS is not configured."""
    if get_auth_provider() != 'workos':
        return None
    try:
        from workos import WorkOSClient
        client = WorkOSClient(
            api_key=os.environ['WORKOS_API_KEY'],
            client_id=os.environ['WORKOS_CLIENT_ID'],
        )
        return client.user_management.get_authorization_url(
            provider='authkit',
            redirect_uri=redirect_uri,
        )
    except Exception as e:
        print(f'[AUTH] WorkOS login URL failed: {e}', flush=True)
        return None


def handle_workos_callback(code: str) -> dict | None:
    """Exchange a WorkOS auth code for a user session.
    Creates or syncs the local user record.
    Returns a user dict {id, username, role} or None on failure."""
    if get_auth_provider() != 'workos':
        return None
    try:
        from workos import WorkOSClient
        client = WorkOSClient(
            api_key=os.environ['WORKOS_API_KEY'],
            client_id=os.environ['WORKOS_CLIENT_ID'],
        )
        auth_response = client.user_management.authenticate_with_code(
            code=code,
        )
        workos_user = auth_response.user
        return sync_workos_user(workos_user)
    except Exception as e:
        print(f'[AUTH] WorkOS callback failed: {e}', flush=True)
        return None


def sync_workos_user(workos_user) -> dict | None:
    """Create or update a local user from a WorkOS user object.
    Maps WorkOS user ID to local user via username."""
    email = workos_user.email or ''
    # Use email prefix as username, or WorkOS ID as fallback
    username = email.split('@')[0] if email else workos_user.id
    conn = _connect()
    row = conn.execute("SELECT id, username, role FROM users WHERE username = ?",
                       (username,)).fetchone()
    if row:
        conn.close()
        return dict(row)
    # Create new local user with a random password (won't be used with WorkOS)
    cur = conn.cursor()
    user = _create_user_internal(cur, username, secrets.token_hex(32), role='user')
    # Save email to profile
    cur.execute(
        "INSERT OR REPLACE INTO user_profiles (user_id, email) VALUES (?, ?)",
        (user['id'], email),
    )
    conn.commit()
    conn.close()
    return user


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import tempfile

    # Use a temporary database so we never touch the real one.
    _original_db_path = DB_PATH
    with tempfile.TemporaryDirectory() as tmpdir:
        DB_PATH = os.path.join(tmpdir, "test_users.db")

        print("--- init_db (seeds admin) ---")
        init_db()
        users = list_users()
        assert len(users) == 1
        assert users[0]["username"] == "admin"
        assert users[0]["role"] == "admin"
        print(f"  users: {users}")

        print("\n--- verify_password (admin/admin) ---")
        u = verify_password("admin", "admin")
        assert u is not None
        assert u["username"] == "admin"
        print(f"  verified: {u}")

        print("\n--- verify_password (bad password) ---")
        assert verify_password("admin", "wrong") is None
        print("  correctly rejected")

        print("\n--- create_user ---")
        new = create_user("alice", "s3cret", role="user")
        assert new["username"] == "alice"
        print(f"  created: {new}")

        print("\n--- list_users ---")
        users = list_users()
        assert len(users) == 2
        print(f"  users: {users}")

        print("\n--- update_user ---")
        update_user(new["id"], "alice_updated", "editor")
        u2 = list_users()
        alice = [u for u in u2 if u["id"] == new["id"]][0]
        assert alice["username"] == "alice_updated"
        assert alice["role"] == "editor"
        print(f"  updated: {alice}")

        print("\n--- change_password ---")
        change_password(new["id"], "new_pass")
        assert verify_password("alice_updated", "new_pass") is not None
        assert verify_password("alice_updated", "s3cret") is None
        print("  password changed OK")

        print("\n--- sessions ---")
        admin = verify_password("admin", "admin")
        token = create_session(admin["id"])
        print(f"  token: {token[:16]}...")
        sess = get_session(token)
        assert sess is not None
        assert sess["username"] == "admin"
        print(f"  session user: {sess}")
        delete_session(token)
        assert get_session(token) is None
        print("  session deleted OK")

        print("\n--- saved comparisons ---")
        comp_id = save_comparison(admin["id"], "test comp", ["host-a", "host-b"])
        print(f"  comparison id: {comp_id}")
        comps = list_comparisons(admin["id"])
        assert len(comps) == 1
        assert comps[0]["pinned_hosts"] == ["host-a", "host-b"]
        print(f"  list: {comps}")

        got = get_comparison(comp_id, admin["id"])
        assert got is not None
        assert got["name"] == "test comp"
        print(f"  get: {got}")

        print("\n--- snapshots ---")
        snap_data = json.dumps({"scores": [1, 2, 3]})
        add_snapshot(comp_id, snap_data)
        add_snapshot(comp_id, json.dumps({"scores": [4, 5, 6]}))
        history = get_history(comp_id, admin["id"])
        assert len(history) == 2
        assert history[0]["data"]["scores"] == [1, 2, 3]
        print(f"  history ({len(history)} snapshots): {history}")

        # ownership guard
        assert get_history(comp_id, 9999) == []
        assert get_comparison(comp_id, 9999) is None
        print("  ownership guard OK")

        print("\n--- delete_comparison ---")
        delete_comparison(comp_id, admin["id"])
        assert list_comparisons(admin["id"]) == []
        print("  deleted OK")

        print("\n--- delete_user (cascade) ---")
        delete_user(new["id"])
        assert len(list_users()) == 1
        print("  user deleted OK")

        print("\n=== ALL TESTS PASSED ===")

    DB_PATH = _original_db_path
