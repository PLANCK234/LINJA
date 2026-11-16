"""Credentials in the OS keychain only (AGENTS.md rule 9, ARCHITECTURE §15).

Windows Credential Manager rejects values over 1280 characters (measured in M1),
while a Canvas session cookie is about 3000. Every secret is therefore stored in
chunks: ``<name>#n`` holds the chunk count and ``<name>#0..n-1`` the pieces. The same
scheme is used on every platform so there is one code path to test.
"""

from __future__ import annotations

import keyring
import keyring.errors

SERVICE = "LINJA"
CHUNK = 1000


class SecretError(Exception):
    pass


def _count_key(name: str) -> str:
    return f"{name}#n"


def get(name: str) -> str | None:
    try:
        count_raw = keyring.get_password(SERVICE, _count_key(name))
        if count_raw is None:
            return None
        parts: list[str] = []
        for i in range(int(count_raw)):
            piece = keyring.get_password(SERVICE, f"{name}#{i}")
            if piece is None:
                raise SecretError(f"secret '{name}' is incomplete in the keychain (chunk {i} missing)")
            parts.append(piece)
        return "".join(parts)
    except keyring.errors.KeyringError as err:
        raise SecretError(f"keychain unavailable: {type(err).__name__}") from err


def set(name: str, value: str) -> None:
    if not value:
        raise SecretError("refusing to store an empty secret")
    delete(name)
    chunks = [value[i : i + CHUNK] for i in range(0, len(value), CHUNK)]
    try:
        for i, piece in enumerate(chunks):
            keyring.set_password(SERVICE, f"{name}#{i}", piece)
        # Count last: a crash midway leaves no count, so get() sees "absent", not a torn value.
        keyring.set_password(SERVICE, _count_key(name), str(len(chunks)))
    except keyring.errors.KeyringError as err:
        raise SecretError(f"could not write to the keychain: {type(err).__name__}") from err


def delete(name: str) -> None:
    try:
        count_raw = keyring.get_password(SERVICE, _count_key(name))
        if count_raw is None:
            return
        keyring.delete_password(SERVICE, _count_key(name))
        for i in range(int(count_raw)):
            try:
                keyring.delete_password(SERVICE, f"{name}#{i}")
            except keyring.errors.PasswordDeleteError:
                pass  # already gone; deleting is idempotent
    except keyring.errors.KeyringError as err:
        raise SecretError(f"could not delete from the keychain: {type(err).__name__}") from err


def canvas_secret_name(host: str, auth: str) -> str:
    return f"canvas:{host}:{auth}"
