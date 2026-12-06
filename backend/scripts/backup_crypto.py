"""
Encrypting backup files (AES-256-GCM, streamed in chunks).

The key is GIGEZEE_BACKUP_KEY: 32 random bytes, base64url-encoded. Make one
with  python scripts/backup_crypto.py --new-key  and keep it somewhere other
than the app's own settings (a password manager, the backup host's secret
store). Whoever holds the app's DATABASE_URL then still can't read old
backups, and whoever holds a backup file can't read it without the key.

File layout: b"GZBK1" + 8-byte chunk size, then for each chunk a 12-byte
random nonce and the ciphertext (with its 16-byte tag). Each chunk is bound
to its position and to whether it is the last one, so chunks can't be
reordered, dropped or truncated without the restore failing.
"""

import base64
import os
import secrets
import struct
import sys
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"GZBK1"
CHUNK = 1024 * 1024
TAG = 16


class BackupKeyError(Exception):
    pass


def load_key(value: str = None) -> bytes:
    raw = (value if value is not None else os.getenv("GIGEZEE_BACKUP_KEY", "")).strip()

    if not raw:
        raise BackupKeyError("GIGEZEE_BACKUP_KEY is not set.")

    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except ValueError:
        raise BackupKeyError("GIGEZEE_BACKUP_KEY isn't valid base64.")

    if len(key) != 32:
        raise BackupKeyError("GIGEZEE_BACKUP_KEY must be 32 bytes (make one with --new-key).")

    return key


def _aad(index: int, last: bool) -> bytes:
    return struct.pack(">Q?", index, last)


def encrypt_file(source: Path, target: Path, key: bytes) -> None:
    cipher = AESGCM(key)

    with open(source, "rb") as plain, open(target, "wb") as out:
        out.write(MAGIC + struct.pack(">Q", CHUNK))
        index = 0
        chunk = plain.read(CHUNK)

        while True:
            following = plain.read(CHUNK)
            last = not following
            nonce = secrets.token_bytes(12)
            out.write(nonce + cipher.encrypt(nonce, chunk, _aad(index, last)))

            if last:
                break

            chunk = following
            index += 1


def decrypt_file(source: Path, target: Path, key: bytes) -> None:
    cipher = AESGCM(key)

    with open(source, "rb") as sealed, open(target, "wb") as out:
        header = sealed.read(len(MAGIC) + 8)

        if not header.startswith(MAGIC):
            raise BackupKeyError(f"{source.name} isn't an encrypted GigEzee backup.")

        size = struct.unpack(">Q", header[len(MAGIC):])[0]
        record = 12 + size + TAG
        index = 0
        block = sealed.read(record)

        while block:
            following = sealed.read(record)
            last = not following

            try:
                out.write(cipher.decrypt(block[:12], block[12:], _aad(index, last)))
            except Exception:
                raise BackupKeyError("The backup can't be decrypted: wrong key, or the file was changed or cut short.")

            block = following
            index += 1


if __name__ == "__main__":
    if "--new-key" in sys.argv:
        print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("="))
    else:
        print(__doc__)
