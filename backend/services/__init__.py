"""
Shared configuration and path-security helpers for backend services.
"""

import os
from typing import Optional

DEFAULT_BASE_CAMPAIGN_DIR = "/content/drive/MyDrive/Report Harian/campaign_area"


def get_secret_or_env(key_name: str, default: Optional[str] = None) -> Optional[str]:
    """Membaca konfigurasi dari environment variable atau Google Colab Secrets."""
    env_val = os.environ.get(key_name)
    if env_val and env_val.strip():
        return env_val.strip()

    try:
        from google.colab import userdata  # type: ignore

        secret_val = userdata.get(key_name)
        if secret_val and str(secret_val).strip():
            return str(secret_val).strip()
    except Exception:
        pass

    return default


def get_base_campaign_dir() -> str:
    """Mengembalikan path root folder campaign dari env/secrets atau default Google Drive."""
    return get_secret_or_env("BASE_CAMPAIGN_DIR", DEFAULT_BASE_CAMPAIGN_DIR) or DEFAULT_BASE_CAMPAIGN_DIR


def safe_join_path(base_dir: str, *parts: str) -> str:
    """
    Menggabungkan path secara aman dan mencegah Path Traversal keluar dari base_dir.

    Melempar ValueError jika terdapat null byte, komponen kosong/absolut,
    atau hasil resolusi keluar dari direktori dasar.
    """
    if not isinstance(base_dir, str) or not base_dir.strip() or "\x00" in base_dir:
        raise ValueError("Direktori dasar tidak valid.")

    if not parts:
        raise ValueError("Komponen path target tidak boleh kosong.")

    clean_parts = []
    for part in parts:
        if not isinstance(part, str):
            raise ValueError("Komponen path harus berupa string.")
        if "\x00" in part:
            raise ValueError("Null byte terdeteksi pada path.")
        stripped = part.strip()
        if not stripped:
            raise ValueError("Komponen path tidak boleh kosong.")
        if os.path.isabs(stripped) or stripped.startswith(("/", "\\")):
            raise ValueError("Akses path di luar direktori dasar ditolak.")
        clean_parts.append(stripped)

    base_real = os.path.realpath(base_dir)
    target_real = os.path.realpath(os.path.join(base_real, *clean_parts))

    try:
        common = os.path.commonpath([base_real, target_real])
    except ValueError as exc:
        raise ValueError("Akses path di luar direktori dasar ditolak.") from exc

    if common != base_real:
        raise ValueError("Akses path di luar direktori dasar ditolak.")

    return target_real


__all__ = [
    "DEFAULT_BASE_CAMPAIGN_DIR",
    "get_secret_or_env",
    "get_base_campaign_dir",
    "safe_join_path",
]
