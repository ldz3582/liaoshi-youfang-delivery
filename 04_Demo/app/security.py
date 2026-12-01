# -*- coding: utf-8 -*-
"""密码与会话。只存 PBKDF2 哈希 + 随机盐，不存明文。"""

import hashlib
import secrets

ITERATIONS = 120_000


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 bytes.fromhex(salt), ITERATIONS)
    return digest.hex(), salt


def verify_password(password, password_hash, salt):
    digest, _ = hash_password(password, salt)
    return secrets.compare_digest(digest, password_hash)


def new_token():
    return secrets.token_urlsafe(32)
