"""Opt-in build hook for the wheel that ships Herdr on Windows x86-64."""

from __future__ import annotations

import os
import shutil
import sys
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    _staging: TemporaryDirectory[str] | None = None

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        platform_key = os.environ.get("QUADTERM_HERDR_BUNDLE_PLATFORM")
        if platform_key is None:
            return
        if platform_key != "windows-x86_64":
            raise ValueError(
                f"Unsupported QUADTERM_HERDR_BUNDLE_PLATFORM={platform_key!r}; "
                "expected 'windows-x86_64'."
            )
        if version != "standard":
            return

        root = Path(self.root)
        sys.path.insert(0, str(root / "src"))
        try:
            binary = import_module("quadterm_herdr.binary")
        finally:
            sys.path.pop(0)

        asset = binary.HERDR_ASSETS[platform_key]
        self._staging = TemporaryDirectory(prefix="quadterm-herdr-wheel-")
        try:
            staging = Path(self._staging.name)
            archive = staging / asset.filename
            local_archive = os.environ.get("QUADTERM_HERDR_BUNDLE_ARCHIVE")
            if local_archive:
                shutil.copyfile(local_archive, archive)
            else:
                binary._download_url(asset.url, archive)

            digest = binary.sha256_file(archive)
            if digest != asset.sha256:
                raise binary.ChecksumMismatchError(
                    f"SHA-256 mismatch for {asset.filename}: "
                    f"expected {asset.sha256}, got {digest}"
                )

            payload = staging / "payload"
            payload.mkdir()
            binary._safe_extract_zip(archive, payload)
            if not (payload / asset.exe_name).is_file():
                raise binary.BinaryError(f"{asset.exe_name} is missing from {asset.filename}.")
            for name in ("LICENSE", "NOTICE"):
                shutil.copyfile(root / name, payload / name)

            build_data["force_include"][str(payload)] = f"quadterm_herdr/_bundled/{platform_key}"
            build_data["pure_python"] = False
            build_data["tag"] = "py3-none-win_amd64"
        except BaseException:
            self._cleanup()
            raise

    def finalize(self, version: str, build_data: dict[str, Any], artifact_path: str) -> None:
        self._cleanup()

    def _cleanup(self) -> None:
        if self._staging is not None:
            self._staging.cleanup()
            self._staging = None
