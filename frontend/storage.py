from __future__ import annotations
<<<<<<< HEAD
=======

>>>>>>> bad4507 (feat: integrate APY XGBoost yield model and sync ledger/explainer)
import hashlib
import hmac
import secrets
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "agrotrace_users.sqlite3"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    with connect() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
              id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
              email TEXT NOT NULL UNIQUE COLLATE NOCASE, salt TEXT NOT NULL,
              password_hash TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS farms (
              id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
              plot_id TEXT NOT NULL, label TEXT NOT NULL, region TEXT NOT NULL,
              lat REAL, lon REAL, area_acres REAL NOT NULL DEFAULT 1,
              soil_ph REAL, nitrogen REAL, phosphorus REAL, potassium REAL,
              notes TEXT DEFAULT '', is_active INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
              UNIQUE(user_id, plot_id)
            );
            CREATE TABLE IF NOT EXISTS plans (
              id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
              farm_id INTEGER, area_acres REAL NOT NULL, budget_inr REAL NOT NULL,
              water_availability TEXT NOT NULL, season TEXT NOT NULL,
              notes TEXT DEFAULT '', source_label TEXT NOT NULL DEFAULT 'Farmer input',
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
              FOREIGN KEY(farm_id) REFERENCES farms(id) ON DELETE SET NULL
            );
            CREATE TABLE IF NOT EXISTS decisions (
              id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
              farm_id INTEGER, plot_label TEXT NOT NULL, region TEXT NOT NULL,
              crop_name TEXT NOT NULL, area_acres REAL NOT NULL,
              decision TEXT NOT NULL, note TEXT DEFAULT '',
              ledger_status TEXT NOT NULL DEFAULT 'Not connected',
              created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
              FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
              FOREIGN KEY(farm_id) REFERENCES farms(id) ON DELETE SET NULL
            );
            """
        )



def _digest(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000).hex()


def create_user(name: str, email: str, password: str):
    salt = secrets.token_bytes(16)
    try:
        with connect() as c:
<<<<<<< HEAD
            cur = c.execute("INSERT INTO users(name,email,salt,password_hash) VALUES(?,?,?,?)",
                            (name.strip(), email.strip().lower(), salt.hex(), _digest(password, salt)))
=======
            c.execute(
                "INSERT INTO users(name,email,salt,password_hash) VALUES(?,?,?,?)",
                (name.strip(), email.strip().lower(), salt.hex(), _digest(password, salt)),
            )
>>>>>>> bad4507 (feat: integrate APY XGBoost yield model and sync ledger/explainer)
            return True, "Account created. You can now sign in."
    except sqlite3.IntegrityError:
        return False, "An account with this email already exists."


def verify_user(email: str, password: str):
    with connect() as c:
<<<<<<< HEAD
        row = c.execute("SELECT id,name,email,salt,password_hash FROM users WHERE email=?",
                        (email.strip().lower(),)).fetchone()
=======
        row = c.execute(
            "SELECT id,name,email,salt,password_hash FROM users WHERE email=?",
            (email.strip().lower(),),
        ).fetchone()
>>>>>>> bad4507 (feat: integrate APY XGBoost yield model and sync ledger/explainer)
    if not row or not hmac.compare_digest(_digest(password, bytes.fromhex(row[3])), row[4]):
        return None
    return {"id": row[0], "name": row[1], "email": row[2]}


def get_farms(user_id: int):
    with connect() as c:
        return [
            dict(r)
            for r in c.execute(
                "SELECT * FROM farms WHERE user_id=? ORDER BY is_active DESC, label",
                (user_id,),
            )
        ]



def save_farm(user_id: int, farm: dict):
    with connect() as c:
        c.execute("UPDATE farms SET is_active=0 WHERE user_id=?", (user_id,))
<<<<<<< HEAD
        c.execute("""INSERT INTO farms(user_id,plot_id,label,region,lat,lon,area_acres,soil_ph,nitrogen,phosphorus,potassium,notes,is_active)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1)
          ON CONFLICT(user_id,plot_id) DO UPDATE SET label=excluded.label,region=excluded.region,lat=excluded.lat,lon=excluded.lon,
          area_acres=excluded.area_acres,soil_ph=excluded.soil_ph,nitrogen=excluded.nitrogen,phosphorus=excluded.phosphorus,
          potassium=excluded.potassium,notes=excluded.notes,is_active=1""",
                  (user_id, farm['plot_id'], farm['label'], farm['region'], farm.get('lat'), farm.get('lon'), farm['area_acres'], farm.get('soil_ph'), farm.get('nitrogen'), farm.get('phosphorus'), farm.get('potassium'), farm.get('notes', '')))
=======
        c.execute(
            """INSERT INTO farms(user_id,plot_id,label,region,lat,lon,area_acres,soil_ph,nitrogen,phosphorus,potassium,notes,is_active)
              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1)
              ON CONFLICT(user_id,plot_id) DO UPDATE SET label=excluded.label,region=excluded.region,lat=excluded.lat,lon=excluded.lon,
              area_acres=excluded.area_acres,soil_ph=excluded.soil_ph,nitrogen=excluded.nitrogen,phosphorus=excluded.phosphorus,
              potassium=excluded.potassium,notes=excluded.notes,is_active=1""",
            (
                user_id,
                farm["plot_id"],
                farm["label"],
                farm["region"],
                farm.get("lat"),
                farm.get("lon"),
                farm["area_acres"],
                farm.get("soil_ph"),
                farm.get("nitrogen"),
                farm.get("phosphorus"),
                farm.get("potassium"),
                farm.get("notes", ""),
            ),
        )
>>>>>>> bad4507 (feat: integrate APY XGBoost yield model and sync ledger/explainer)


def set_active_farm(user_id: int, farm_id: int):
    with connect() as c:
        c.execute(
<<<<<<< HEAD
            "UPDATE farms SET is_active=CASE WHEN id=? THEN 1 ELSE 0 END WHERE user_id=?", (farm_id, user_id))
=======
            "UPDATE farms SET is_active=CASE WHEN id=? THEN 1 ELSE 0 END WHERE user_id=?",
            (farm_id, user_id),
        )
>>>>>>> bad4507 (feat: integrate APY XGBoost yield model and sync ledger/explainer)


def delete_farm(user_id: int, farm_id: int):
    with connect() as c:
<<<<<<< HEAD
        c.execute("DELETE FROM farms WHERE id=? AND user_id=?",
                  (farm_id, user_id))
=======
        c.execute("DELETE FROM farms WHERE id=? AND user_id=?", (farm_id, user_id))
>>>>>>> bad4507 (feat: integrate APY XGBoost yield model and sync ledger/explainer)


def save_plan(user_id: int, farm_id, area: float, budget: float, water: str, season: str, notes: str):
    with connect() as c:
<<<<<<< HEAD
        c.execute("INSERT INTO plans(user_id,farm_id,area_acres,budget_inr,water_availability,season,notes) VALUES(?,?,?,?,?,?,?)",
                  (user_id, farm_id, area, budget, water, season, notes))
=======
        c.execute(
            "INSERT INTO plans(user_id,farm_id,area_acres,budget_inr,water_availability,season,notes) VALUES(?,?,?,?,?,?,?)",
            (user_id, farm_id, area, budget, water, season, notes),
        )
>>>>>>> bad4507 (feat: integrate APY XGBoost yield model and sync ledger/explainer)


def get_plans(user_id: int, limit=30):
    with connect() as c:
<<<<<<< HEAD
        return [dict(r) for r in c.execute("SELECT p.*, f.label AS plot_label FROM plans p LEFT JOIN farms f ON f.id=p.farm_id WHERE p.user_id=? ORDER BY p.id DESC LIMIT ?", (user_id, limit))]

=======
        return [
            dict(r)
            for r in c.execute(
                "SELECT p.*, f.label AS plot_label FROM plans p LEFT JOIN farms f ON f.id=p.farm_id WHERE p.user_id=? ORDER BY p.id DESC LIMIT ?",
                (user_id, limit),
            )
        ]
>>>>>>> bad4507 (feat: integrate APY XGBoost yield model and sync ledger/explainer)


def save_decision(
    user_id: int,
    farm_id,
    plot_label: str,
    region: str,
    crop_name: str,
    area: float,
    decision: str,
    note: str,
    ledger_status: str = "Not connected — local record only",
):
    with connect() as c:
<<<<<<< HEAD
        c.execute("INSERT INTO decisions(user_id,farm_id,plot_label,region,crop_name,area_acres,decision,note,ledger_status) VALUES(?,?,?,?,?,?,?,?,?)",
                  (user_id, farm_id, plot_label, region, crop_name, area, decision, note, "Not connected — local record only"))
=======
        c.execute(
            "INSERT INTO decisions(user_id,farm_id,plot_label,region,crop_name,area_acres,decision,note,ledger_status) VALUES(?,?,?,?,?,?,?,?,?)",
            (user_id, farm_id, plot_label, region, crop_name, area, decision, note, ledger_status),
        )
>>>>>>> bad4507 (feat: integrate APY XGBoost yield model and sync ledger/explainer)


def get_decisions(user_id: int, limit=200):
    with connect() as c:
<<<<<<< HEAD
        return [dict(r) for r in c.execute("SELECT * FROM decisions WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit))]
=======
        return [
            dict(r)
            for r in c.execute(
                "SELECT * FROM decisions WHERE user_id=? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            )
        ]


def get_regional_approvals(region: str, limit: int = 50) -> list[dict]:
    """Return approved crop decisions across ALL users matching either district name or region_code."""
    clean = (region or "").strip()
    tail = clean.rsplit("-", 1)[-1].strip() if "-" in clean else clean
    with connect() as c:
        rows = c.execute(
            """
            SELECT
                d.created_at,
                u.name AS farmer_name,
                d.plot_label,
                d.region,
                d.crop_name,
                d.area_acres,
                d.ledger_status
            FROM decisions d
            JOIN users u ON u.id = d.user_id
            WHERE (
                LOWER(TRIM(d.region)) = LOWER(?)
                OR LOWER(TRIM(d.region)) = LOWER(?)
            )
              AND LOWER(TRIM(d.decision)) = 'approved'
            ORDER BY d.id DESC
            LIMIT ?
            """,
            (clean, tail, limit),
        ).fetchall()
        return [dict(r) for r in rows]
>>>>>>> bad4507 (feat: integrate APY XGBoost yield model and sync ledger/explainer)


def delete_decision(user_id: int, decision_id: int):
    with connect() as c:
<<<<<<< HEAD
        c.execute("DELETE FROM decisions WHERE id=? AND user_id=?",
                  (decision_id, user_id))


init_db()
# ==========================================
# AGROTRACE ADMIN DASHBOARD FUNCTIONS
# ==========================================


def get_admin_stats():
    """Return overall AgroTrace platform statistics."""

    with connect() as c:
        users = c.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]

        farms = c.execute(
            "SELECT COUNT(*) FROM farms"
        ).fetchone()[0]

        plans = c.execute(
            "SELECT COUNT(*) FROM plans"
        ).fetchone()[0]

        decisions = c.execute(
            "SELECT COUNT(*) FROM decisions"
        ).fetchone()[0]

        active_farms = c.execute(
            "SELECT COUNT(*) FROM farms WHERE is_active=1"
        ).fetchone()[0]

    return {
        "users": users,
        "farms": farms,
        "plans": plans,
        "decisions": decisions,
        "active_farms": active_farms
    }


def get_all_users_admin(search="", limit=500):
    """
    Admin-only data retrieval.
    Never return password hashes or salts.
    """

    with connect() as c:
        query = """
            SELECT
                u.id,
                u.name,
                u.email,
                u.created_at,
                COUNT(DISTINCT f.id) AS farm_count,
                COUNT(DISTINCT p.id) AS plan_count,
                COUNT(DISTINCT d.id) AS decision_count

            FROM users u

            LEFT JOIN farms f ON u.id = f.user_id
            LEFT JOIN plans p ON u.id = p.user_id
            LEFT JOIN decisions d ON u.id = d.user_id

            WHERE (
                u.name LIKE ?
                OR u.email LIKE ?
            )

            GROUP BY u.id, u.name, u.email, u.created_at

            ORDER BY u.id DESC
            LIMIT ?
        """

        keyword = f"%{search.strip()}%"

        rows = c.execute(
            query,
            (keyword, keyword, max(1, min(int(limit), 1000)))
        ).fetchall()

        return [dict(row) for row in rows]
=======
        c.execute("DELETE FROM decisions WHERE id=? AND user_id=?", (decision_id, user_id))


init_db()
>>>>>>> bad4507 (feat: integrate APY XGBoost yield model and sync ledger/explainer)
