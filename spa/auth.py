"""Authentication, password hashing, session management, and doctor-patient consent links."""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from typing import Any, Literal, Optional

from .db import AppDatabase, utc_now_iso

Role = Literal["patient", "doctor"]
SESSION_DAYS = 7
SHARE_CODE_HOURS = 24
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


@dataclass(frozen=True)
class AuthUser:
    id: str
    email: str
    role: Role
    display_name: str


def hash_password(password: str) -> str:
    if len(password) < 8:
        raise ValueError("Le mot de passe doit contenir au moins 8 caractères.")
    salt = secrets.token_bytes(16)
    n, r, p = 16384, 8, 1
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${dk.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n_s, r_s, p_s, salt_hex, hash_hex = encoded.split("$")
        if scheme != "scrypt":
            return False
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=32,
        )
        return hmac.compare_digest(dk, bytes.fromhex(hash_hex))
    except (ValueError, TypeError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _new_user_id(role: Role) -> str:
    prefix = "pat" if role == "patient" else "doc"
    return f"{prefix}_{secrets.token_hex(8)}"


def register_user(
    db: AppDatabase,
    email: str,
    password: str,
    role: Role,
    display_name: str = "",
    *,
    user_id: Optional[str] = None,
) -> AuthUser:
    norm_email = (email or "").strip().lower()
    if not _EMAIL_RE.match(norm_email):
        raise ValueError("Adresse courriel invalide.")
    if role not in ("patient", "doctor"):
        raise ValueError("Rôle invalide (patient ou doctor).")
    pw_hash = hash_password(password)
    uid = user_id or _new_user_id(role)
    clean_name = (display_name or "").strip()[:80] or norm_email.split("@")[0]
    now = utc_now_iso()

    with db._lock:
        exists = db._conn.execute("SELECT id FROM users WHERE email=?", (norm_email,)).fetchone()
        if exists:
            raise ValueError("Un compte existe déjà avec ce courriel.")
        db._conn.execute(
            "INSERT INTO users(id, email, password_hash, role, display_name, active, created_at) "
            "VALUES (?,?,?,?,?,1,?)",
            (uid, norm_email, pw_hash, role, clean_name, now),
        )
        if role == "patient":
            db._conn.execute(
                "INSERT OR IGNORE INTO patient_profiles(patient_id, display_name, updated_at) VALUES (?,?,?)",
                (uid, clean_name, now),
            )
        db._conn.commit()
    return AuthUser(id=uid, email=norm_email, role=role, display_name=clean_name)


def authenticate(db: AppDatabase, email: str, password: str) -> Optional[AuthUser]:
    norm_email = (email or "").strip().lower()
    with db._lock:
        row = db._conn.execute(
            "SELECT id, email, password_hash, role, display_name, active FROM users WHERE email=?",
            (norm_email,),
        ).fetchone()
    if not row or not row["active"]:
        return None
    if not verify_password(password or "", row["password_hash"]):
        return None
    return AuthUser(
        id=row["id"],
        email=row["email"],
        role=row["role"],
        display_name=row["display_name"],
    )


def create_session(db: AppDatabase, user_id: str) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    now = dt.datetime.now(dt.timezone.utc)
    expires = (now + dt.timedelta(days=SESSION_DAYS)).isoformat(timespec="seconds")
    with db._lock:
        db._conn.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at, created_at) VALUES (?,?,?,?)",
            (_token_hash(token), user_id, expires, now.isoformat(timespec="seconds")),
        )
        db._conn.commit()
    return token, expires


def get_session_user(db: AppDatabase, token: Optional[str]) -> Optional[AuthUser]:
    if not token:
        return None
    now = utc_now_iso()
    th = _token_hash(token)
    with db._lock:
        row = db._conn.execute(
            "SELECT u.id, u.email, u.role, u.display_name, u.active, s.expires_at "
            "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash=?",
            (th,),
        ).fetchone()
        if not row or not row["active"] or row["expires_at"] < now:
            if row:
                db._conn.execute("DELETE FROM sessions WHERE token_hash=?", (th,))
                db._conn.commit()
            return None
    return AuthUser(
        id=row["id"],
        email=row["email"],
        role=row["role"],
        display_name=row["display_name"],
    )


def revoke_session(db: AppDatabase, token: Optional[str]) -> None:
    if not token:
        return
    with db._lock:
        db._conn.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))
        db._conn.commit()


# ------------------------------------------------------------------ consent links
def create_share_code(db: AppDatabase, patient_id: str) -> dict[str, str]:
    code = "WA3Y-" + "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))
    now = dt.datetime.now(dt.timezone.utc)
    expires = (now + dt.timedelta(hours=SHARE_CODE_HOURS)).isoformat(timespec="seconds")
    with db._lock:
        db._conn.execute(
            "INSERT INTO share_codes(code, patient_id, expires_at, created_at) VALUES (?,?,?,?)",
            (code, patient_id, expires, now.isoformat(timespec="seconds")),
        )
        db._conn.commit()
    return {"code": code, "expires_at": expires}


def redeem_share_code(db: AppDatabase, doctor_id: str, raw_code: str) -> str:
    code = (raw_code or "").strip().upper()
    if not code:
        raise ValueError("Code de partage requis.")
    now = utc_now_iso()
    with db._lock:
        row = db._conn.execute(
            "SELECT code, patient_id, expires_at, used_by_doctor_id FROM share_codes WHERE code=?",
            (code,),
        ).fetchone()
        if not row:
            raise ValueError("Code de partage invalide.")
        if row["used_by_doctor_id"]:
            raise ValueError("Ce code de partage a déjà été utilisé.")
        if row["expires_at"] < now:
            raise ValueError("Ce code de partage a expiré.")
        patient_id = row["patient_id"]
        if patient_id == doctor_id:
            raise ValueError("Un utilisateur ne peut pas se lier à lui-même.")
        db._conn.execute(
            "UPDATE share_codes SET used_by_doctor_id=?, used_at=? WHERE code=?",
            (doctor_id, now, code),
        )
        db._conn.execute(
            "INSERT INTO doctor_patient_links(doctor_id, patient_id, status, share_code, created_at, revoked_at) "
            "VALUES (?,?,'active',?,?,NULL) "
            "ON CONFLICT(doctor_id, patient_id) DO UPDATE SET status='active', share_code=excluded.share_code, "
            "created_at=excluded.created_at, revoked_at=NULL",
            (doctor_id, patient_id, code, now),
        )
        db._conn.commit()
    return patient_id


def link_doctor_patient(db: AppDatabase, doctor_id: str, patient_id: str, code: str = "") -> None:
    now = utc_now_iso()
    with db._lock:
        db._conn.execute(
            "INSERT INTO doctor_patient_links(doctor_id, patient_id, status, share_code, created_at, revoked_at) "
            "VALUES (?,?,'active',?,?,NULL) "
            "ON CONFLICT(doctor_id, patient_id) DO UPDATE SET status='active', revoked_at=NULL",
            (doctor_id, patient_id, code or None, now),
        )
        db._conn.commit()


def has_active_link(db: AppDatabase, doctor_id: str, patient_id: str) -> bool:
    with db._lock:
        row = db._conn.execute(
            "SELECT 1 FROM doctor_patient_links WHERE doctor_id=? AND patient_id=? AND status='active'",
            (doctor_id, patient_id),
        ).fetchone()
    return row is not None


def list_doctor_patients(db: AppDatabase, doctor_id: str) -> list[dict[str, Any]]:
    with db._lock:
        rows = db._conn.execute(
            "SELECT u.id AS patient_id, COALESCE(NULLIF(p.display_name,''), u.display_name) AS display_name, "
            "u.email, p.age, p.diabetes_type, p.region, l.created_at AS linked_at "
            "FROM doctor_patient_links l "
            "JOIN users u ON u.id = l.patient_id "
            "LEFT JOIN patient_profiles p ON p.patient_id = l.patient_id "
            "WHERE l.doctor_id=? AND l.status='active' AND u.active=1 "
            "ORDER BY l.created_at DESC",
            (doctor_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def list_patient_doctors(db: AppDatabase, patient_id: str) -> list[dict[str, Any]]:
    with db._lock:
        rows = db._conn.execute(
            "SELECT u.id AS doctor_id, u.display_name, u.email, l.created_at AS linked_at "
            "FROM doctor_patient_links l "
            "JOIN users u ON u.id = l.doctor_id "
            "WHERE l.patient_id=? AND l.status='active' AND u.active=1 "
            "ORDER BY l.created_at DESC",
            (patient_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def revoke_doctor_access(db: AppDatabase, patient_id: str, doctor_id: str) -> bool:
    now = utc_now_iso()
    with db._lock:
        cur = db._conn.execute(
            "UPDATE doctor_patient_links SET status='revoked', revoked_at=? "
            "WHERE patient_id=? AND doctor_id=? AND status='active'",
            (now, patient_id, doctor_id),
        )
        db._conn.commit()
    return cur.rowcount > 0
