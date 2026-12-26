"""Unit tests for Herdr binary resolution, SHA-256 verification, and zip extraction."""

from __future__ import annotations

import hashlib
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from quadterm_herdr import binary


def test_detect_platform_key_supported():
    assert binary.detect_platform_key("Linux", "x86_64") == "linux-x86_64"
    assert binary.detect_platform_key("Linux", "aarch64") == "linux-aarch64"
    assert binary.detect_platform_key("Darwin", "arm64") == "macos-aarch64"
    assert binary.detect_platform_key("Darwin", "x86_64") == "macos-x86_64"
    assert binary.detect_platform_key("Windows", "AMD64") == "windows-x86_64"


def test_detect_platform_key_unsupported():
    with pytest.raises(binary.UnsupportedPlatformError, match="WSL"):
        binary.detect_platform_key("Windows", "ARM64")
    with pytest.raises(binary.UnsupportedPlatformError):
        binary.detect_platform_key("FreeBSD", "x86_64")


def test_ensure_herdr_binary_explicit_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fake_bin = tmp_path / "herdr"
    fake_bin.write_bytes(b"#!/bin/sh\n")
    monkeypatch.chdir(tmp_path)
    resolved = binary.ensure_herdr_binary(herdr_bin="./herdr")
    assert resolved.is_absolute()
    assert resolved == fake_bin.resolve()


def test_ensure_herdr_binary_explicit_missing(tmp_path: Path):
    with pytest.raises(binary.BinaryError, match="does not exist"):
        binary.ensure_herdr_binary(herdr_bin=tmp_path / "missing")


def test_find_bundled_herdr_binary(tmp_path: Path):
    root = tmp_path / "_bundled"
    install_dir = root / "windows-x86_64"
    install_dir.mkdir(parents=True)
    assert binary.find_bundled_herdr_binary("windows-x86_64", bundled_root=root) is None

    exe = install_dir / "herdr.exe"
    exe.touch()
    assert binary.find_bundled_herdr_binary("windows-x86_64", bundled_root=root) == exe
    assert binary.find_bundled_herdr_binary("linux-x86_64", bundled_root=root) is None
    assert binary.find_bundled_herdr_binary("unknown", bundled_root=root) is None


@pytest.fixture
def bundled_exe(tmp_path, monkeypatch):
    monkeypatch.setattr(binary, "__file__", str(tmp_path / "binary.py"))
    monkeypatch.delenv("QUADTERM_HERDR_BIN", raising=False)
    monkeypatch.setattr(binary, "_download_url", lambda *_: pytest.fail("unexpected download"))
    exe = tmp_path / "_bundled" / "windows-x86_64" / "herdr.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    return exe


@pytest.mark.parametrize("download", [True, False])
def test_bundled_herdr_precedes_cache_and_download(tmp_path, bundled_exe, download):
    cache = tmp_path / "cache"
    cached_exe = cache / "herdr" / binary.HERDR_VERSION / "windows-x86_64" / "herdr.exe"
    cached_exe.parent.mkdir(parents=True)
    cached_exe.touch()
    assert (
        binary.ensure_herdr_binary(
            cache_dir=cache, platform_key="windows-x86_64", download=download
        )
        == bundled_exe
    )


def test_explicit_and_system_herdr_precede_bundle(tmp_path, bundled_exe, monkeypatch):
    explicit = tmp_path / "explicit.exe"
    configured = tmp_path / "configured.exe"
    system = tmp_path / "system.exe"
    explicit.touch()
    configured.touch()
    system.touch()
    monkeypatch.setattr(binary.shutil, "which", lambda _: str(system))
    monkeypatch.setenv("QUADTERM_HERDR_BIN", str(configured))
    kwargs = {"platform_key": "windows-x86_64", "use_system": True, "download": False}

    assert binary.ensure_herdr_binary(herdr_bin=explicit, **kwargs) == explicit.resolve()
    assert binary.ensure_herdr_binary(**kwargs) == configured.resolve()
    monkeypatch.delenv("QUADTERM_HERDR_BIN")
    assert binary.ensure_herdr_binary(**kwargs) == system


@pytest.mark.parametrize("bundle_present", [True, False])
def test_windows_arm64_can_use_bundled_x64_herdr(bundled_exe, monkeypatch, bundle_present):
    monkeypatch.setattr(binary.platform, "system", lambda: "Windows")
    monkeypatch.setattr(binary.platform, "machine", lambda: "ARM64")
    if bundle_present:
        assert binary.ensure_herdr_binary(download=False) == bundled_exe
    else:
        bundled_exe.unlink()
        with pytest.raises(binary.UnsupportedPlatformError, match="windows-aarch64"):
            binary.ensure_herdr_binary()


@pytest.mark.parametrize("kind", ["direct", "nested", "directory"])
def test_ensure_herdr_binary_rejects_cached_symlinks(tmp_path: Path, kind: str):
    cache = tmp_path / "cache"
    install_dir = cache / "herdr" / binary.HERDR_VERSION / "linux-x86_64"
    outside = tmp_path / "outside"
    outside.mkdir()
    executable = outside / "herdr"
    executable.touch()
    if kind == "directory":
        link, target = install_dir, outside
    elif kind == "nested":
        link, target = install_dir / "nested" / "herdr", executable
    else:
        link, target = install_dir / "herdr", executable
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(target, target_is_directory=kind == "directory")
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symlinks unavailable: {exc}")
    with pytest.raises(binary.BinaryError, match="Refusing to use a symlink"):
        binary.ensure_herdr_binary(cache_dir=cache, platform_key="linux-x86_64", download=False)


@pytest.mark.parametrize("payload", [b"", b"123456", b"1234567"])
def test_download_is_bounded_while_streaming(tmp_path: Path, monkeypatch, payload: bytes):
    class ChunkedResponse(BytesIO):
        def read(self, size):
            return super().read(min(3, size))

    monkeypatch.setattr(binary, "MAX_DOWNLOAD_BYTES", 6)
    monkeypatch.setattr(
        binary.urllib.request, "urlopen", lambda *args, **kwargs: ChunkedResponse(payload)
    )
    dest = tmp_path / "download"
    if len(payload) > 6:
        with pytest.raises(binary.BinaryError, match="download exceeds"):
            binary._download_url("https://example.invalid/herdr", dest)
        assert dest.read_bytes() == b"123456"
    else:
        binary._download_url("https://example.invalid/herdr", dest)
        assert dest.read_bytes() == payload


def test_ensure_herdr_binary_downloads_and_caches_unix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    payload = b"fake-herdr-elf-binary"
    digest = hashlib.sha256(payload).hexdigest()
    asset = binary.HerdrAsset(
        platform_key="linux-x86_64",
        filename="herdr-linux-x86_64",
        url="https://example.invalid/herdr-linux-x86_64",
        sha256=digest,
        is_zip=False,
        exe_name="herdr",
    )
    monkeypatch.setitem(binary.HERDR_ASSETS, "linux-x86_64", asset)

    calls = 0

    def fake_download(url: str, dest: Path) -> None:
        nonlocal calls
        calls += 1
        dest.write_bytes(payload)

    monkeypatch.setattr(binary, "_download_url", fake_download)

    exe = binary.ensure_herdr_binary(cache_dir=tmp_path, platform_key="linux-x86_64")
    assert exe.is_file()
    assert exe.read_bytes() == payload
    assert calls == 1

    # Second call uses cache without re-downloading
    exe2 = binary.ensure_herdr_binary(cache_dir=tmp_path, platform_key="linux-x86_64")
    assert exe2 == exe
    assert calls == 1


def test_ensure_herdr_binary_extracts_windows_zip_with_conpty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    zip_source = tmp_path / "src.zip"
    with zipfile.ZipFile(zip_source, "w") as zf:
        zf.writestr("herdr.exe", b"MZ-fake-herdr")
        zf.writestr("conpty.dll", b"MZ-fake-conpty")
        zf.writestr("OpenConsole.exe", b"MZ-fake-openconsole")

    digest = hashlib.sha256(zip_source.read_bytes()).hexdigest()
    asset = binary.HerdrAsset(
        platform_key="windows-x86_64",
        filename="herdr-windows-x86_64.zip",
        url="https://example.invalid/herdr-windows-x86_64.zip",
        sha256=digest,
        is_zip=True,
        exe_name="herdr.exe",
    )
    monkeypatch.setitem(binary.HERDR_ASSETS, "windows-x86_64", asset)
    monkeypatch.setattr(
        binary, "_download_url", lambda url, dest: dest.write_bytes(zip_source.read_bytes())
    )

    cache_dir = tmp_path / "cache"
    exe = binary.ensure_herdr_binary(cache_dir=cache_dir, platform_key="windows-x86_64")
    assert exe.name == "herdr.exe"
    assert (exe.parent / "conpty.dll").is_file()
    assert (exe.parent / "OpenConsole.exe").is_file()


def test_ensure_herdr_binary_rejects_bad_checksum(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(binary, "_download_url", lambda url, dest: dest.write_bytes(b"corrupted"))
    with pytest.raises(binary.ChecksumMismatchError):
        binary.ensure_herdr_binary(cache_dir=tmp_path, platform_key="linux-x86_64")


def test_safe_extract_zip_blocks_zip_slip(tmp_path: Path):
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.txt", "pwned")

    dest = tmp_path / "dest"
    dest.mkdir()
    with pytest.raises(binary.BinaryError, match="unsafe zip entry"):
        binary._safe_extract_zip(evil_zip, dest)
