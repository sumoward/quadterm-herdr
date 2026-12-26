"""Cross-platform Herdr binary resolution, download, SHA-256 verification, and caching."""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import stat
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path

from quadterm_herdr import HERDR_VERSION

_RELEASE_BASE = f"https://github.com/herdrdev/herdr/releases/download/v{HERDR_VERSION}"
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024


@dataclass(frozen=True)
class HerdrAsset:
    platform_key: str
    filename: str
    url: str
    sha256: str
    is_zip: bool
    exe_name: str


HERDR_ASSETS: dict[str, HerdrAsset] = {
    "linux-x86_64": HerdrAsset(
        platform_key="linux-x86_64",
        filename="herdr-linux-x86_64",
        url=f"{_RELEASE_BASE}/herdr-linux-x86_64",
        sha256="14d9e8bc8b4a9e0118d77c32266f76d461f09b40342eb23752960bd89f59929d",
        is_zip=False,
        exe_name="herdr",
    ),
    "linux-aarch64": HerdrAsset(
        platform_key="linux-aarch64",
        filename="herdr-linux-aarch64",
        url=f"{_RELEASE_BASE}/herdr-linux-aarch64",
        sha256="17d7536f2da50859523680ef279dffcac8e4a235f4e46fe8da6c2ec44141897c",
        is_zip=False,
        exe_name="herdr",
    ),
    "macos-x86_64": HerdrAsset(
        platform_key="macos-x86_64",
        filename="herdr-macos-x86_64",
        url=f"{_RELEASE_BASE}/herdr-macos-x86_64",
        sha256="5fb0a908ec7f6745e3e245738b06bfad56c46391c391ab3c0955fbead01f1369",
        is_zip=False,
        exe_name="herdr",
    ),
    "macos-aarch64": HerdrAsset(
        platform_key="macos-aarch64",
        filename="herdr-macos-aarch64",
        url=f"{_RELEASE_BASE}/herdr-macos-aarch64",
        sha256="fb77c2232a05a8035421382c894392f4174e4e38a18e48af3dd0290157c3a7e2",
        is_zip=False,
        exe_name="herdr",
    ),
    "windows-x86_64": HerdrAsset(
        platform_key="windows-x86_64",
        filename="herdr-windows-x86_64.zip",
        url=f"{_RELEASE_BASE}/herdr-windows-x86_64.zip",
        sha256="d2c6c9c971c43a0bfdde8c692a9a1a7a45c3e4807cd01ae45662b4734fac1cbf",
        is_zip=True,
        exe_name="herdr.exe",
    ),
}


class BinaryError(RuntimeError):
    """Base error for Herdr binary resolution or download failures."""


class UnsupportedPlatformError(BinaryError):
    """Raised when no upstream Herdr release binary exists for this OS/architecture."""


class BinaryNotCachedError(BinaryError):
    """Raised when a cache check finds no installed Herdr binary."""


class ChecksumMismatchError(BinaryError):
    """Raised when a downloaded Herdr archive/binary fails SHA-256 verification."""


def detect_platform_key(
    system: str | None = None,
    machine: str | None = None,
) -> str:
    """Return the upstream Herdr asset key for the given (or current) OS and CPU."""
    raw_sys = (system if system is not None else platform.system()).strip().lower()
    raw_arch = (machine if machine is not None else platform.machine()).strip().lower()

    if raw_sys == "darwin":
        os_key = "macos"
    elif raw_sys.startswith("linux"):
        os_key = "linux"
    elif raw_sys.startswith("win") or raw_sys in {"cygwin", "msys"}:
        os_key = "windows"
    else:
        raise UnsupportedPlatformError(
            f"Unsupported operating system '{raw_sys}'. "
            "Pass --herdr-bin or set QUADTERM_HERDR_BIN to use a local Herdr binary."
        )

    if raw_arch in {"x86_64", "amd64", "x64"}:
        arch_key = "x86_64"
    elif raw_arch in {"aarch64", "arm64"}:
        arch_key = "aarch64"
    else:
        raise UnsupportedPlatformError(
            f"Unsupported CPU architecture '{raw_arch}' on {os_key}. "
            "Pass --herdr-bin or set QUADTERM_HERDR_BIN to use a local Herdr binary."
        )

    key = f"{os_key}-{arch_key}"
    if key not in HERDR_ASSETS:
        hint = ""
        if key == "windows-aarch64":
            hint = (
                " Upstream Herdr v0.9.5 ships windows-x86_64 only; "
                "run under WSL (Linux) or pass --herdr-bin."
            )
        raise UnsupportedPlatformError(
            f"No prebuilt Herdr v{HERDR_VERSION} binary for '{key}'.{hint}"
        )
    return key


def default_cache_dir() -> Path:
    """Return the per-user cache directory for quadterm-herdr."""
    override = os.environ.get("QUADTERM_HERDR_CACHE_DIR")
    if override:
        return Path(override).expanduser()

    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "quadterm-herdr" / "Cache"
        return Path.home() / "AppData" / "Local" / "quadterm-herdr" / "Cache"

    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "quadterm-herdr"

    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    if xdg_cache:
        return Path(xdg_cache).expanduser() / "quadterm-herdr"
    return Path.home() / ".cache" / "quadterm-herdr"


def sha256_file(path: Path) -> str:
    """Compute the lowercase hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _find_executable_in_dir(target_dir: Path, exe_name: str) -> Path | None:
    direct = target_dir / exe_name
    if direct.is_symlink():
        raise BinaryError(f"Refusing to use a symlink as the Herdr executable: {direct}")
    if direct.is_file():
        return direct
    for candidate in sorted(target_dir.rglob(exe_name)):
        if candidate.is_symlink():
            raise BinaryError(f"Refusing to use a symlink as the Herdr executable: {candidate}")
        if candidate.is_file():
            return candidate
    return None


def find_bundled_herdr_binary(
    platform_key: str, *, bundled_root: Path | None = None
) -> Path | None:
    """Find the Herdr executable installed with the wheel, if present."""
    asset = HERDR_ASSETS.get(platform_key)
    if asset is None:
        return None
    root = bundled_root if bundled_root is not None else Path(__file__).parent / "_bundled"
    target_dir = root / platform_key
    if not target_dir.is_dir():
        return None
    return _find_executable_in_dir(target_dir, asset.exe_name)


def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            member_path = (dest_dir / member.filename).resolve()
            try:
                member_path.relative_to(dest_resolved)
            except ValueError as exc:
                raise BinaryError(
                    f"Refusing to extract unsafe zip entry outside target directory: "
                    f"{member.filename}"
                ) from exc
        zf.extractall(dest_dir)


def _download_url(url: str, dest: Path) -> None:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"quadterm-herdr/{HERDR_VERSION}"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp, dest.open("wb") as out:
        total = 0
        while chunk := resp.read(1024 * 1024):
            total += len(chunk)
            if total > MAX_DOWNLOAD_BYTES:
                raise BinaryError(f"Herdr download exceeds the {MAX_DOWNLOAD_BYTES}-byte limit.")
            out.write(chunk)


def ensure_herdr_binary(
    *,
    herdr_bin: str | Path | None = None,
    use_system: bool = False,
    cache_dir: Path | None = None,
    platform_key: str | None = None,
    download: bool = True,
    status_stream=None,
) -> Path:
    """Locate or download and verify the Herdr binary, returning its executable path."""
    explicit = herdr_bin or os.environ.get("QUADTERM_HERDR_BIN")
    try:
        if explicit:
            explicit_path = Path(explicit).expanduser().resolve()
            if not explicit_path.is_file():
                raise BinaryError(f"Configured Herdr binary does not exist: {explicit_path}")
            return explicit_path

        if use_system:
            found = shutil.which("herdr")
            if found:
                return Path(found)
    except (OSError, RuntimeError) as exc:
        source = explicit or "PATH"
        raise BinaryError(f"Could not locate Herdr binary from {source}: {exc}") from exc

    try:
        if platform_key is None:
            try:
                key = detect_platform_key()
            except UnsupportedPlatformError:
                if os.name == "nt" or platform.system().strip().lower().startswith("win"):
                    bundled = find_bundled_herdr_binary("windows-x86_64")
                    if bundled is not None:
                        return bundled
                raise
        else:
            key = platform_key
        if key not in HERDR_ASSETS:
            raise UnsupportedPlatformError(f"Unknown Herdr platform key: {key}")
        bundled = find_bundled_herdr_binary(key)
        if bundled is not None:
            return bundled
    except OSError as exc:
        raise BinaryError(f"Could not inspect the bundled Herdr binary: {exc}") from exc

    asset = HERDR_ASSETS[key]
    try:
        root = cache_dir if cache_dir is not None else default_cache_dir()
        install_dir = root / "herdr" / HERDR_VERSION / asset.platform_key
        for directory in (root / "herdr", install_dir.parent, install_dir):
            if directory.is_symlink():
                raise BinaryError(f"Refusing to use a symlink in the Herdr cache: {directory}")
        if install_dir.is_dir():
            existing = _find_executable_in_dir(install_dir, asset.exe_name)
            if existing is not None:
                return existing
    except (OSError, RuntimeError) as exc:
        raise BinaryError(f"Could not inspect the Herdr cache: {exc}") from exc

    if not download:
        raise BinaryNotCachedError(
            f"Herdr v{HERDR_VERSION} ({asset.platform_key}) is not cached at {install_dir}."
        )

    if status_stream is not None:
        print(
            f"Downloading Herdr v{HERDR_VERSION} ({asset.platform_key})...",
            file=status_stream,
            flush=True,
        )

    try:
        return _install_herdr_binary(asset, install_dir)
    except (OSError, HTTPException, zipfile.BadZipFile) as exc:
        raise BinaryError(
            f"Could not download or install {asset.filename} in {install_dir}: {exc}"
        ) from exc


def _install_herdr_binary(asset: HerdrAsset, install_dir: Path) -> Path:
    install_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_root = Path(tempfile.mkdtemp(prefix="quadterm-herdr-", dir=install_dir.parent))
    try:
        download_path = staging_root / asset.filename
        _download_url(asset.url, download_path)

        actual_sha = sha256_file(download_path)
        if actual_sha.lower() != asset.sha256.lower():
            raise ChecksumMismatchError(
                f"SHA-256 mismatch for {asset.filename}: expected {asset.sha256}, got {actual_sha}"
            )

        payload_dir = staging_root / "payload"
        payload_dir.mkdir(parents=True, exist_ok=True)

        if asset.is_zip:
            _safe_extract_zip(download_path, payload_dir)
        else:
            dest_exe = payload_dir / asset.exe_name
            shutil.move(str(download_path), str(dest_exe))
            dest_exe.chmod(dest_exe.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        exe_in_payload = _find_executable_in_dir(payload_dir, asset.exe_name)
        if exe_in_payload is None:
            raise BinaryError(
                f"Expected executable '{asset.exe_name}' was not found in {asset.filename}."
            )

        if install_dir.exists():
            shutil.rmtree(install_dir)
        os.replace(payload_dir, install_dir)

        final_exe = _find_executable_in_dir(install_dir, asset.exe_name)
        if final_exe is None:
            raise BinaryError(f"Failed to locate installed Herdr binary in {install_dir}.")
        return final_exe
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)
