"""
AttendEase - Cryptographic & Biometric Protection Service
Handles:
- Salted PBKDF2-HMAC-SHA256 password hashing and constant-time verification
- Fernet authenticated encryption/decryption of numerical face embeddings
- Key management (secrets / env / protected local biometric key file)
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
from typing import Optional

import numpy as np
from cryptography.fernet import Fernet, InvalidToken


PBKDF2_ITERATIONS = 260_000
KEY_FILE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), ".streamlit", "biometric.key"
)


def hash_password(password: str) -> str:
    """
    Hashes a password using PBKDF2-HMAC-SHA256 with a 16-byte cryptographic salt.
    Format: pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>
    """
    if not password:
        raise ValueError("Password cannot be empty.")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """
    Constant-time password verification supporting salted PBKDF2-HMAC-SHA256
    as well as legacy seeded SHA-256 hashes.
    """
    if not password or not stored_hash:
        return False

    if stored_hash.startswith("pbkdf2_sha256$"):
        try:
            _, iter_str, salt_hex, hash_hex = stored_hash.split("$", 3)
            iterations = int(iter_str)
            salt = bytes.fromhex(salt_hex)
            expected = bytes.fromhex(hash_hex)
            actual = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                salt,
                iterations,
            )
            return hmac.compare_digest(actual, expected)
        except Exception:
            return False

    # Legacy fallback for existing seeded accounts only
    legacy_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
    return hmac.compare_digest(legacy_hash, stored_hash)


def _load_or_create_biometric_key() -> bytes:
    """
    Loads the Fernet key for encrypting stored face embeddings from:
    1. Environment variable ATTENDEASE_BIOMETRIC_KEY
    2. Streamlit secrets BIOMETRIC_KEY (if configured)
    3. Local restricted key file (.streamlit/biometric.key, mode 0600)
    """
    env_key = os.environ.get("ATTENDEASE_BIOMETRIC_KEY", "").strip()
    if env_key:
        return env_key.encode("utf-8")

    try:
        import streamlit as st
        if hasattr(st, "secrets") and "BIOMETRIC_KEY" in st.secrets:
            sec_key = str(st.secrets["BIOMETRIC_KEY"]).strip()
            if sec_key:
                return sec_key.encode("utf-8")
    except Exception:
        pass

    os.makedirs(os.path.dirname(KEY_FILE_PATH), exist_ok=True)
    if os.path.exists(KEY_FILE_PATH):
        with open(KEY_FILE_PATH, "rb") as f:
            key = f.read().strip()
            if key:
                return key

    key = Fernet.generate_key()
    with open(KEY_FILE_PATH, "wb") as f:
        f.write(key)
    try:
        os.chmod(KEY_FILE_PATH, 0o600)
    except Exception:
        pass
    return key


def _get_fernet() -> Fernet:
    key = _load_or_create_biometric_key()
    try:
        return Fernet(key)
    except Exception:
        # Derive valid 32-byte url-safe base64 Fernet key if user provided arbitrary passphrase
        derived = base64.urlsafe_b64encode(hashlib.sha256(key).digest())
        return Fernet(derived)


def encrypt_embedding(embedding: np.ndarray) -> str:
    """
    Serializes a 1D float32 face embedding vector and encrypts it with Fernet (AES-128-CBC + HMAC-SHA256).
    Never returns plain numerical vectors to callers storing to DB.
    """
    vec = np.asarray(embedding, dtype=np.float32).flatten()
    payload = json.dumps({
        "dim": int(vec.shape[0]),
        "vec": base64.b64encode(vec.tobytes()).decode("ascii"),
    }).encode("utf-8")
    token = _get_fernet().encrypt(payload)
    return token.decode("ascii")


def decrypt_embedding(encrypted_payload: str) -> Optional[np.ndarray]:
    """
    Decrypts a stored Fernet-encrypted face embedding back to a float32 numpy vector.
    Executed strictly server-side during verification.
    """
    if not encrypted_payload:
        return None
    try:
        raw = _get_fernet().decrypt(encrypted_payload.encode("ascii"))
        obj = json.loads(raw.decode("utf-8"))
        dim = int(obj["dim"])
        vec_bytes = base64.b64decode(obj["vec"].encode("ascii"))
        vec = np.frombuffer(vec_bytes, dtype=np.float32).copy()
        if vec.shape[0] != dim:
            return None
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec = vec / norm
        return vec
    except (InvalidToken, Exception):
        return None
