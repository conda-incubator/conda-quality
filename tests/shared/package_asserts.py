# SPDX-License-Identifier: BSD-3-Clause
"""Assertion helpers for on-disk package state, shared across the conda E2E suites."""

from __future__ import annotations

from typing import TYPE_CHECKING

from conda_e2e.utils import package_init_file, site_packages_dir

if TYPE_CHECKING:
    from pathlib import Path

    from conda_e2e.parsers.list import PackageList

# Two local packages that ship the same file, so clobber tests don't depend on
# real-channel metadata (conda-forge's libjpeg-turbo now conflicts with jpeg, for example).
CLOBBER_PACKAGES = ("conda-e2e-clobber-a", "conda-e2e-clobber-b")
CLOBBER_PACKAGE_VERSION = "1.0"
CLOBBER_SHARED_FILE = "site-packages/conda_e2e_clobber/shared.py"
# The bytes each clobber package ships for the overlapping file. Spelled out here so the
# assertion does not recompute the expectation with the code that built the fixture.
CLOBBER_PAYLOADS = {
    b"conda-e2e-clobber-a 1.0\n",
    b"conda-e2e-clobber-b 1.0\n",
}


def require_cached_package_init_file(cache_dir: Path, package_name: str) -> Path:
    """Return the single extracted ``__init__.py`` for ``package_name`` in the package cache."""
    cache_files = list(cache_dir.glob(f"**/{package_name}/__init__.py"))
    assert len(cache_files) == 1, (
        f"Expected one cached {package_name}/__init__.py, got: {cache_files}"
    )
    return cache_files[0]


def assert_package_present(installed: PackageList, package_name: str, env_name: str) -> None:
    """Assert ``package_name`` exists in ``installed`` for ``env_name``."""
    assert package_name in installed, (
        f"{package_name} should be present in {env_name} after install. "
        f"Installed packages: {installed.names}"
    )


def assert_clobber_packages_unpacked(env_path: Path) -> None:
    """Assert each clobber package's own file is unpacked in the environment."""
    for package in CLOBBER_PACKAGES:
        init_file = package_init_file(env_path, package)
        assert init_file.is_file(), f"{package} was not unpacked in {env_path}: {init_file}"


def assert_clobber_payload_installed(env_path: Path) -> None:
    """Assert the overlapping file is on disk with one of the controlled payloads.

    The file is written by whichever package links last, so its bytes must match
    one of the two controlled payloads rather than a single fixed one.
    """
    shared_file = site_packages_dir(env_path) / CLOBBER_SHARED_FILE.removeprefix("site-packages/")
    assert shared_file.is_file(), f"Overlapping payload was not installed at {shared_file}"
    assert shared_file.read_bytes() in CLOBBER_PAYLOADS, (
        f"{shared_file} content does not match either controlled payload: {CLOBBER_PAYLOADS}"
    )
