"""Exercise the wheel build hook without fetching a release."""

from __future__ import annotations

import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from hatchling.builders.wheel import WheelBuilder

from quadterm_herdr import binary

ROOT = Path(__file__).resolve().parents[1]
PLATFORM = "windows-x86_64"
BUNDLE = f"quadterm_herdr/_bundled/{PLATFORM}"
PAYLOAD = {
    "herdr.exe": b"MZ-fake-herdr",
    "conpty/conpty.dll": b"MZ-fake-conpty",
    "conpty/x64/OpenConsole.exe": b"MZ-fake-openconsole",
    "THIRD-PARTY-NOTICES/ConPTY-NOTICE.md": b"ConPTY notices",
}


@pytest.fixture
def archive(tmp_path):
    path = tmp_path / "herdr.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name, contents in PAYLOAD.items():
            zf.writestr(name, contents)
    return path


def build_wheel(output_dir: Path) -> Path:
    return Path(next(WheelBuilder(str(ROOT)).build(directory=str(output_dir))))


def test_default_wheel_does_not_bundle(tmp_path, monkeypatch):
    monkeypatch.delenv("QUADTERM_HERDR_BUNDLE_PLATFORM", raising=False)
    monkeypatch.setenv("QUADTERM_HERDR_BUNDLE_ARCHIVE", str(tmp_path / "missing.zip"))
    monkeypatch.setattr(binary, "_download_url", lambda *_: pytest.fail("unexpected download"))
    wheel = build_wheel(tmp_path)
    assert wheel.name.endswith("-py3-none-any.whl")
    with zipfile.ZipFile(wheel) as zf:
        assert not any("/_bundled/" in name for name in zf.namelist())


@pytest.mark.parametrize("use_local_archive", [True, False])
def test_build_windows_wheel(tmp_path, monkeypatch, archive, use_local_archive):
    asset = binary.HERDR_ASSETS[PLATFORM]
    monkeypatch.setitem(
        binary.HERDR_ASSETS, PLATFORM, replace(asset, sha256=binary.sha256_file(archive))
    )
    monkeypatch.setenv("QUADTERM_HERDR_BUNDLE_PLATFORM", PLATFORM)

    def fake_download(url, dest):
        assert not use_local_archive
        assert url == asset.url
        dest.write_bytes(archive.read_bytes())

    monkeypatch.setattr(binary, "_download_url", fake_download)
    if use_local_archive:
        monkeypatch.setenv("QUADTERM_HERDR_BUNDLE_ARCHIVE", str(archive))
    else:
        monkeypatch.delenv("QUADTERM_HERDR_BUNDLE_ARCHIVE", raising=False)

    wheel = build_wheel(tmp_path)
    assert wheel.name.endswith("-py3-none-win_amd64.whl")
    with zipfile.ZipFile(wheel) as zf:
        metadata = next(name for name in zf.namelist() if name.endswith(".dist-info/WHEEL"))
        assert b"Root-Is-Purelib: false" in zf.read(metadata)
        for name, contents in PAYLOAD.items():
            assert zf.read(f"{BUNDLE}/{name}") == contents
        for name in ("LICENSE", "NOTICE"):
            assert zf.read(f"{BUNDLE}/{name}") == (ROOT / name).read_bytes()


def test_build_windows_wheel_rejects_bad_checksum(tmp_path, monkeypatch, archive):
    monkeypatch.setenv("QUADTERM_HERDR_BUNDLE_PLATFORM", PLATFORM)
    monkeypatch.setenv("QUADTERM_HERDR_BUNDLE_ARCHIVE", str(archive))
    with pytest.raises(binary.ChecksumMismatchError, match="SHA-256 mismatch"):
        build_wheel(tmp_path)
    assert not list(tmp_path.glob("*.whl"))


def test_build_windows_wheel_rejects_unknown_platform(tmp_path, monkeypatch):
    monkeypatch.setenv("QUADTERM_HERDR_BUNDLE_PLATFORM", "linux-x86_64")
    with pytest.raises(ValueError, match="Unsupported QUADTERM_HERDR_BUNDLE_PLATFORM"):
        build_wheel(tmp_path)
