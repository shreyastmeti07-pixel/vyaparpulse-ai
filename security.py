"""Security helpers: bcrypt hashing, input sanitization, and OTP/login rate limiting."""

import hashlib
import re
import time
from collections import defaultdict
from threading import Lock
import bcrypt

GSTIN_REGEX = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")
MOBILE_REGEX = re.compile(r"^\d{10}$")


def hash_password(password: str) -> str:
    """Hash a password or PIN with bcrypt."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify bcrypt hash, with backwards-compatible fallback for legacy PBKDF2 hashes."""
    if not stored_hash:
        return False
    if stored_hash.startswith(("$2a$", "$2b$", "$2y$")):
        try:
            return bcrypt.checkpw(password.encode("utf-8"), stored_hash.encode("utf-8"))
        except Exception:
            return False
    legacy_salt = "vyaparplus_2026_salt"
    legacy_hex = hashlib.pbkdf2_hmac("sha256", password.encode(), legacy_salt.encode(), 100000).hex()
    return legacy_hex == stored_hash


def sanitize_text(value: str, max_len: int = 200) -> str:
    """Strip control characters and trim whitespace."""
    if value is None:
        return ""
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", str(value)).strip()
    return cleaned[:max_len]


def is_valid_gstin(gstin: str) -> bool:
    if not gstin:
        return True
    return bool(GSTIN_REGEX.match(gstin.strip().upper()))


class RateLimiter:
    """Thread-safe sliding-window rate limiter with temporary lockout."""

    def __init__(self, max_attempts: int, window_seconds: int, lockout_seconds: int):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.lockout_seconds = lockout_seconds
        self._attempts: dict[str, list[float]] = defaultdict(list)
        self._locked_until: dict[str, float] = {}
        self._lock = Lock()

    def check_allowed(self, key: str) -> tuple[bool, int]:
        now = time.time()
        with self._lock:
            locked_until = self._locked_until.get(key, 0.0)
            if locked_until > now:
                return False, max(1, int(locked_until - now))
            recent = [t for t in self._attempts[key] if now - t < self.window_seconds]
            self._attempts[key] = recent
            if len(recent) >= self.max_attempts:
                self._locked_until[key] = now + self.lockout_seconds
                return False, self.lockout_seconds
            return True, 0

    def record_attempt(self, key: str) -> None:
        now = time.time()
        with self._lock:
            recent = [t for t in self._attempts[key] if now - t < self.window_seconds]
            recent.append(now)
            self._attempts[key] = recent
            if len(recent) >= self.max_attempts:
                self._locked_until[key] = now + self.lockout_seconds

    def reset(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)
            self._locked_until.pop(key, None)


otp_send_limiter = RateLimiter(max_attempts=3, window_seconds=600, lockout_seconds=900)
otp_verify_limiter = RateLimiter(max_attempts=5, window_seconds=600, lockout_seconds=900)
login_limiter = RateLimiter(max_attempts=5, window_seconds=600, lockout_seconds=600)
