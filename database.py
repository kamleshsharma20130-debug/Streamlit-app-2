import sqlite3
import hashlib
import threading
from pathlib import Path
from cryptography.fernet import Fernet
from contextlib import contextmanager
import json
import os
import time

# ================= PATHS =================
BASE_DIR = Path(__file__).parent

DB_PATH = BASE_DIR / "users.db"
KEY_PATH = BASE_DIR / ".encryption_key"

# ================= THREAD LOCK =================
DB_LOCK = threading.Lock()

# ================= SQLITE SETTINGS =================
SQLITE_TIMEOUT = 30

# ================= ENCRYPTION =================
def get_encryption_key():
    """
    Load or create encryption key
    """

    if KEY_PATH.exists():
        try:
            return KEY_PATH.read_bytes()
        except:
            pass

    key = Fernet.generate_key()

    try:
        KEY_PATH.write_bytes(key)
    except:
        pass

    return key


FERNET = Fernet(get_encryption_key())

# ================= DB CONNECTION =================
@contextmanager
def get_db():

    conn = sqlite3.connect(
        DB_PATH,
        timeout=SQLITE_TIMEOUT,
        check_same_thread=False
    )

    conn.row_factory = sqlite3.Row

    try:
        # ================= PERFORMANCE =================
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-20000")
        conn.execute("PRAGMA mmap_size=268435456")
        conn.execute("PRAGMA foreign_keys=ON")

        yield conn

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()

# ================= INIT DATABASE =================
def init_db():

    with DB_LOCK:

        with get_db() as conn:

            cursor = conn.cursor()

            # ================= USERS =================
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # ================= USER CONFIGS =================
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS user_configs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,

                    user_id INTEGER UNIQUE NOT NULL,

                    chat_id TEXT DEFAULT '',
                    name_prefix TEXT DEFAULT '',
                    delay INTEGER DEFAULT 30,

                    cookies_encrypted TEXT DEFAULT '',
                    messages TEXT DEFAULT '',

                    automation_running INTEGER DEFAULT 0,

                    locked_group_name TEXT DEFAULT '',
                    locked_nicknames TEXT DEFAULT '{}',
                    lock_enabled INTEGER DEFAULT 0,

                    admin_thread_id TEXT DEFAULT '',

                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

                    FOREIGN KEY(user_id)
                    REFERENCES users(id)
                    ON DELETE CASCADE
                )
            """)

            # ================= INDEXES =================
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_users_username
                ON users(username)
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_configs_user
                ON user_configs(user_id)
            """)

# ================= PASSWORD HASH =================
def hash_password(password):

    return hashlib.sha256(
        password.encode("utf-8")
    ).hexdigest()

# ================= COOKIE ENCRYPT =================
def encrypt_cookies(cookies):

    if not cookies:
        return ""

    try:
        return FERNET.encrypt(
            cookies.encode()
        ).decode()

    except:
        return ""

# ================= COOKIE DECRYPT =================
def decrypt_cookies(enc):

    if not enc:
        return ""

    try:
        return FERNET.decrypt(
            enc.encode()
        ).decode()

    except:
        return ""

# ================= CREATE USER =================
def create_user(username, password):

    with DB_LOCK:

        try:

            with get_db() as conn:

                cursor = conn.cursor()

                cursor.execute("""
                    INSERT INTO users (
                        username,
                        password_hash
                    )
                    VALUES (?, ?)
                """, (
                    username.strip(),
                    hash_password(password)
                ))

                user_id = cursor.lastrowid

                cursor.execute("""
                    INSERT INTO user_configs (
                        user_id
                    )
                    VALUES (?)
                """, (user_id,))

            return True, "Account created"

        except sqlite3.IntegrityError:
            return False, "Username already exists"

        except Exception as e:
            return False, str(e)

# ================= VERIFY USER =================
def verify_user(username, password):

    with DB_LOCK:

        try:

            with get_db() as conn:

                cursor = conn.cursor()

                cursor.execute("""
                    SELECT id, password_hash
                    FROM users
                    WHERE username = ?
                """, (username.strip(),))

                user = cursor.fetchone()

                if not user:
                    return None

                if user["password_hash"] == hash_password(password):
                    return user["id"]

        except:
            pass

    return None

# ================= GET USER CONFIG =================
def get_user_config(user_id):

    with DB_LOCK:

        try:

            with get_db() as conn:

                cursor = conn.cursor()

                cursor.execute("""
                    SELECT *
                    FROM user_configs
                    WHERE user_id = ?
                """, (user_id,))

                row = cursor.fetchone()

                if not row:
                    return None

                return {
                    "chat_id": row["chat_id"] or "",
                    "name_prefix": row["name_prefix"] or "",
                    "delay": row["delay"] or 30,
                    "cookies": decrypt_cookies(
                        row["cookies_encrypted"]
                    ),
                    "messages": row["messages"] or "",
                    "automation_running": bool(
                        row["automation_running"]
                    ),
                    "locked_group_name":
                        row["locked_group_name"] or "",
                    "locked_nicknames":
                        json.loads(
                            row["locked_nicknames"] or "{}"
                        ),
                    "lock_enabled":
                        bool(row["lock_enabled"]),
                    "admin_thread_id":
                        row["admin_thread_id"] or ""
                }

        except:
            return None

# ================= UPDATE USER CONFIG =================
def update_user_config(
    user_id,
    chat_id,
    name_prefix,
    delay,
    cookies,
    messages
):

    with DB_LOCK:

        try:

            encrypted = encrypt_cookies(cookies)

            with get_db() as conn:

                cursor = conn.cursor()

                cursor.execute("""
                    UPDATE user_configs
                    SET
                        chat_id = ?,
                        name_prefix = ?,
                        delay = ?,
                        cookies_encrypted = ?,
                        messages = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE user_id = ?
                """, (
                    chat_id,
                    name_prefix,
                    delay,
                    encrypted,
                    messages,
                    user_id
                ))

            return True

        except:
            return False

# ================= AUTOMATION STATE =================
def set_automation_running(user_id, running):

    with DB_LOCK:

        try:

            with get_db() as conn:

                conn.execute("""
                    UPDATE user_configs
                    SET
                        automation_running = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE user_id = ?
                """, (
                    1 if running else 0,
                    user_id
                ))

            return True

        except:
            return False

def get_automation_running(user_id):

    with DB_LOCK:

        try:

            with get_db() as conn:

                cursor = conn.cursor()

                cursor.execute("""
                    SELECT automation_running
                    FROM user_configs
                    WHERE user_id = ?
                """, (user_id,))

                row = cursor.fetchone()

                return bool(
                    row["automation_running"]
                ) if row else False

        except:
            return False

# ================= LOCK CONFIG =================
def update_lock_config(
    user_id,
    chat_id,
    locked_group_name,
    locked_nicknames,
    cookies=None
):

    with DB_LOCK:

        try:

            nick_json = json.dumps(
                locked_nicknames
            )

            with get_db() as conn:

                cursor = conn.cursor()

                if cookies is not None:

                    enc = encrypt_cookies(cookies)

                    cursor.execute("""
                        UPDATE user_configs
                        SET
                            chat_id = ?,
                            locked_group_name = ?,
                            locked_nicknames = ?,
                            cookies_encrypted = ?,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE user_id = ?
                    """, (
                        chat_id,
                        locked_group_name,
                        nick_json,
                        enc,
                        user_id
                    ))

                else:

                    cursor.execute("""
                        UPDATE user_configs
                        SET
                            chat_id = ?,
                            locked_group_name = ?,
                            locked_nicknames = ?,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE user_id = ?
                    """, (
                        chat_id,
                        locked_group_name,
                        nick_json,
                        user_id
                    ))

            return True

        except:
            return False

# ================= GET LOCK CONFIG =================
def get_lock_config(user_id):

    with DB_LOCK:

        try:

            with get_db() as conn:

                cursor = conn.cursor()

                cursor.execute("""
                    SELECT *
                    FROM user_configs
                    WHERE user_id = ?
                """, (user_id,))

                row = cursor.fetchone()

                if not row:
                    return None

                return {
                    "chat_id":
                        row["chat_id"] or "",

                    "locked_group_name":
                        row["locked_group_name"] or "",

                    "locked_nicknames":
                        json.loads(
                            row["locked_nicknames"] or "{}"
                        ),

                    "lock_enabled":
                        bool(row["lock_enabled"]),

                    "cookies":
                        decrypt_cookies(
                            row["cookies_encrypted"]
                        )
                }

        except:
            return None

# ================= LOCK ENABLE =================
def set_lock_enabled(user_id, enabled):

    with DB_LOCK:

        try:

            with get_db() as conn:

                conn.execute("""
                    UPDATE user_configs
                    SET
                        lock_enabled = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE user_id = ?
                """, (
                    1 if enabled else 0,
                    user_id
                ))

            return True

        except:
            return False

def get_lock_enabled(user_id):

    with DB_LOCK:

        try:

            with get_db() as conn:

                cursor = conn.cursor()

                cursor.execute("""
                    SELECT lock_enabled
                    FROM user_configs
                    WHERE user_id = ?
                """, (user_id,))

                row = cursor.fetchone()

                return bool(
                    row["lock_enabled"]
                ) if row else False

        except:
            return False

# ================= USERNAME =================
def get_username(user_id):

    with DB_LOCK:

        try:

            with get_db() as conn:

                cursor = conn.cursor()

                cursor.execute("""
                    SELECT username
                    FROM users
                    WHERE id = ?
                """, (user_id,))

                row = cursor.fetchone()

                return row["username"] if row else None

        except:
            return None

# ================= ADMIN THREAD =================
def get_admin_e2ee_thread_id(user_id=None):

    return "10008018..."

def set_admin_e2ee_thread_id(
    user_id,
    thread_id
):

    with DB_LOCK:

        try:

            with get_db() as conn:

                conn.execute("""
                    UPDATE user_configs
                    SET admin_thread_id = ?
                    WHERE user_id = ?
                """, (
                    thread_id,
                    user_id
                ))

            return True

        except:
            return False

# ================= DATABASE OPTIMIZER =================
def optimize_database():

    try:

        with get_db() as conn:

            conn.execute("VACUUM")
            conn.execute("PRAGMA optimize")

    except:
        pass

# ================= AUTO INIT =================
init_db()

# ================= AUTO OPTIMIZE =================
try:
    optimize_database()
except:
    pass
