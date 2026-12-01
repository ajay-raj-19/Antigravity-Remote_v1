from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import os
import sys


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def is_dpapi_available() -> bool:
    return sys.platform == "win32" and os.environ.get("AG_REMOTE_DISABLE_DPAPI") != "1"


def protect_secret(plaintext: str) -> dict[str, str]:
    """Protect a UTF-8 secret with Windows DPAPI; fail closed unless plaintext is explicitly opted in."""
    raw = plaintext.encode("utf-8")
    if is_dpapi_available():
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        in_buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
        in_blob = _DATA_BLOB(len(raw), in_buf)
        out_blob = _DATA_BLOB()
        if not crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            "AntigravityRemoteSecret",
            None,
            None,
            None,
            0x01,  # CRYPTPROTECT_UI_FORBIDDEN
            ctypes.byref(out_blob),
        ):
            raise RuntimeError("Windows DPAPI CryptProtectData failed.")
        try:
            encrypted = bytes(ctypes.string_at(out_blob.pbData, out_blob.cbData))
        finally:
            kernel32.LocalFree(out_blob.pbData)
        return {
            "encoding": "dpapi",
            "value": base64.b64encode(encrypted).decode("ascii"),
        }
    if os.environ.get("AG_REMOTE_ALLOW_PLAINTEXT_SECRETS") == "1":
        return {"encoding": "plain", "value": plaintext}
    raise RuntimeError("Secure secret storage unavailable; refusing plaintext fallback.")


def unprotect_secret(blob: dict[str, str] | str) -> str:
    """Recover a secret written by protect_secret (supports legacy plaintext strings)."""
    if isinstance(blob, str):
        return blob
    encoding = blob.get("encoding", "plain")
    value = blob.get("value", "")
    if encoding != "dpapi":
        return value
    if sys.platform != "win32":
        raise RuntimeError("DPAPI-protected secret cannot be decrypted outside Windows.")
    raw = base64.b64decode(value)
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    in_blob = _DATA_BLOB(len(raw), in_buf)
    out_blob = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0x01,
        ctypes.byref(out_blob),
    ):
        raise RuntimeError("Windows DPAPI CryptUnprotectData failed.")
    try:
        decrypted = bytes(ctypes.string_at(out_blob.pbData, out_blob.cbData))
    finally:
        kernel32.LocalFree(out_blob.pbData)
    return decrypted.decode("utf-8")
