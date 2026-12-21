# SPDX-License-Identifier: BSD-3-Clause
"""Helpers shared across the conda E2E suites."""

from __future__ import annotations

from textwrap import dedent
from typing import TYPE_CHECKING, Any

from shared.package_asserts import (
    CLOBBER_PACKAGE_VERSION,
    CLOBBER_PACKAGES,
    CLOBBER_SHARED_FILE,
)

from conda_e2e.channel import Package, build_local_channel
from conda_e2e.parsers.list import PackageList
from conda_e2e.parsers.search import SearchResult

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

import pytest
from packaging.version import Version

# Confirmation prompt conda prints before applying a transaction.
PROCEED_PROMPT = "Proceed ([y]/n)?"


def build_clobber_channel(channel_dir: Path) -> Path:
    """Build a local channel whose two packages ship the same file."""
    return build_local_channel(
        channel_dir,
        [
            Package(
                name,
                CLOBBER_PACKAGE_VERSION,
                depends=("python",),
                files=(CLOBBER_SHARED_FILE,),
            )
            for name in CLOBBER_PACKAGES
        ],
    )


def write_clobber_condarc(condarc: Path, channel: Path, path_conflict: str) -> None:
    """Write a .condarc that selects the local channel and sets path_conflict."""
    condarc.write_text(
        dedent(f"""\
        channels:
          - {channel.as_uri()}
          - defaults
        path_conflict: {path_conflict}
        """)
    )


def has_package_archives(cache_dir: Path) -> bool:
    """Check whether the package cache contains downloaded archives."""
    if not cache_dir.exists():
        return False
    return any(cache_dir.glob("*.tar.bz2")) or any(cache_dir.glob("*.conda"))


def list_installed_packages(conda: Callable, *target: str) -> PackageList:
    """Return parsed JSON ``conda list`` output for a target env name/path.

    Args:
        conda: The conda runner fixture.
        target: The environment selector conda expects, e.g. ``("-n", name)``
            or ``("-p", str(prefix))``.
    """
    return PackageList.from_json(conda("list", *target, "--json").assert_ok())


def search_versions(conda: Callable, package_name: str) -> list[str]:
    """Return all available versions for ``package_name``, sorted ascending."""
    search_result = SearchResult.from_json(conda("search", package_name, "--json").assert_ok())
    return sorted({record.version for record in search_result.get(package_name)}, key=Version)


def pick_second_newest_and_latest(conda: Callable, package_name: str) -> tuple[str, str]:
    """Return ``(old_version, latest_version)`` for ``package_name``, picked dynamically.

    ``old_version`` is the second-newest available version, so it's guaranteed to
    be older than ``latest_version`` (validated below) without hardcoding a version
    that could age out.
    """
    versions = search_versions(conda, package_name)
    if len(versions) < 2:
        pytest.fail(f"need at least 2 {package_name} versions to pick from")
    old_version, latest_version = versions[-2], versions[-1]
    if Version(old_version) >= Version(latest_version):
        pytest.fail(
            f"{package_name}: expected old_version ({old_version}) to be older than "
            f"latest_version ({latest_version})"
        )
    return old_version, latest_version


def freeze_env(env_path: Path) -> None:
    """Mark an environment frozen by creating conda's ``conda-meta/frozen`` marker file."""
    (env_path / "conda-meta" / "frozen").touch()


def drop_base_last_activated(payload: dict[str, Any]) -> None:
    """Remove the base env's ``last_activated`` from conda's JSON output, in place.

    Base is the host's conda install, and anything that activates it updates this
    time: every ``conda_shell`` run on any worker (the shell hook activates base) and
    any host terminal that activates base. Tests that compare two JSON outputs drop
    it, because it can change between the commands.
    """
    for details in payload.get("envs_details", {}).values():
        if details.get("base"):
            details.pop("last_activated", None)
