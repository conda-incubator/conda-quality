# SPDX-License-Identifier: BSD-3-Clause
"""E2E tests for updating environments with ``conda env update``."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from shared.helpers import list_installed_packages, shipped_file

from conda_e2e.channel import Package, build_local_channel, package_archive_path
from conda_e2e.parsers.env import EnvList

if TYPE_CHECKING:
    from pathlib import Path

    from conda_e2e.parsers.list import PackageList

PACKAGE_A = "probe-a"
PACKAGE_B = "probe-b"
PACKAGE_FILES = {PACKAGE_A: f"{PACKAGE_A}.txt", PACKAGE_B: f"{PACKAGE_B}.txt"}


def _package(name: str, version: str) -> Package:
    """Return the channel package ``name`` at ``version`` shipping its probe file."""
    return Package(name, version, noarch="generic", files=(PACKAGE_FILES[name],))


def _require_version(packages: PackageList, name: str, version: str, *, env: str) -> None:
    """Assert ``name`` is installed at ``version`` in the environment identified by ``env``."""
    record = packages.get(name)
    assert record is not None, f"Expected {name} in {env}. Got: {packages.names}"
    assert record.version == version, f"Expected {name} {version} in {env}. Got: {record.version}"


def _assert_payload(prefix: Path, channel: Path, name: str, version: str) -> None:
    """Assert ``name``'s installed probe file matches the ``version`` payload in ``channel``."""
    package_file = prefix / PACKAGE_FILES[name]
    assert package_file.read_bytes() == shipped_file(
        package_archive_path(channel, _package(name, version)), PACKAGE_FILES[name]
    ), f"{name} must install the {version} payload at {package_file}"


def _assert_installed(
    conda, channel: Path, prefix: Path, target_args: tuple[str, ...], name: str, version: str
) -> None:
    """Assert ``name`` is installed at ``version`` with its matching payload."""
    _require_version(list_installed_packages(conda, *target_args), name, version, env=str(prefix))
    _assert_payload(prefix, channel, name, version)


def _write_environment_file(
    path: Path, channel: Path, dependencies: list[str], *, name: str | None = None
) -> None:
    """Write a YAML environment definition on ``channel`` requesting ``dependencies``."""
    lines = ["channels:", f"  - {channel.as_uri()}", "dependencies:"]
    lines.extend(f"  - {spec}" for spec in dependencies)
    if name is not None:
        lines.insert(0, f"name: {name}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def update_channel(tmp_path: Path) -> Path:
    """Build a local channel with ``probe-a`` 1.0 and 2.0 plus ``probe-b`` 1.0."""
    return build_local_channel(
        tmp_path / "channel",
        [_package(PACKAGE_A, "1.0"), _package(PACKAGE_A, "2.0"), _package(PACKAGE_B, "1.0")],
    )


@pytest.fixture
def update_env_with_unlisted_package(conda, make_env, update_channel, tmp_path):
    """Create an env with ``probe-a`` and ``probe-b`` 1.0 and a file requesting ``probe-a`` 2.0."""
    env_name, prefix = make_env()
    channel_arg = f"{update_channel.as_uri()}::"
    conda(
        "install",
        "-n",
        env_name,
        f"{channel_arg}{PACKAGE_A}=1.0",
        f"{channel_arg}{PACKAGE_B}=1.0",
    ).assert_ok()
    packages = list_installed_packages(conda, "-n", env_name)
    _require_version(packages, PACKAGE_A, "1.0", env=env_name)
    _require_version(packages, PACKAGE_B, "1.0", env=env_name)
    _assert_payload(prefix, update_channel, PACKAGE_B, "1.0")
    environment_file = tmp_path / "environment.yml"
    _write_environment_file(environment_file, update_channel, [f"{PACKAGE_A}=2.0"], name=env_name)
    return env_name, prefix, environment_file


# =============================================================================
# Positive test cases
# =============================================================================


@pytest.mark.covers(241)
def test_env_update_from_file(conda, make_env, update_channel, tmp_path):
    """Run ``conda env update -f`` to update the environment named in the file."""
    env_name, prefix = make_env()
    conda("install", "-n", env_name, f"{update_channel.as_uri()}::{PACKAGE_A}=1.0").assert_ok()
    _assert_installed(conda, update_channel, prefix, ("-n", env_name), PACKAGE_A, "1.0")
    environment_file = tmp_path / "environment.yml"
    _write_environment_file(environment_file, update_channel, [f"{PACKAGE_A}=2.0"], name=env_name)

    conda("env", "update", "-f", str(environment_file)).assert_ok()

    updated = list_installed_packages(conda, "-n", env_name)
    assert sorted(updated.names) == [PACKAGE_A], (
        f"Update must not add or remove packages. Got: {updated.names}"
    )
    _require_version(updated, PACKAGE_A, "2.0", env=env_name)
    _assert_payload(prefix, update_channel, PACKAGE_A, "2.0")


@pytest.mark.parametrize(
    "target_type",
    [
        pytest.param("name", marks=pytest.mark.covers(242), id="name"),
        pytest.param("prefix", marks=pytest.mark.covers(243), id="prefix"),
    ],
)
def test_env_update_by_target(conda, make_env, update_channel, tmp_path, target_type):
    """Run ``conda env update`` by name (``-n``) or prefix (``-p``), preserving the file's env."""
    if target_type == "name":
        target_name, target = make_env()
        target_args = ("-n", target_name)
    else:
        target = tmp_path / "target-env"
        conda("create", "-p", str(target)).assert_ok()
        target_args = ("-p", str(target))
    file_env_name, file_env = make_env()
    file_env_args = ("-n", file_env_name)
    channel_arg = f"{update_channel.as_uri()}::"
    conda("install", *target_args, f"{channel_arg}{PACKAGE_A}=1.0").assert_ok()
    conda("install", *file_env_args, f"{channel_arg}{PACKAGE_A}=1.0").assert_ok()
    _assert_installed(conda, update_channel, target, target_args, PACKAGE_A, "1.0")
    _assert_installed(conda, update_channel, file_env, file_env_args, PACKAGE_A, "1.0")
    environment_file = tmp_path / "environment.yml"
    _write_environment_file(
        environment_file, update_channel, [f"{PACKAGE_A}=2.0"], name=file_env_name
    )

    conda("env", "update", *target_args, "-f", str(environment_file)).assert_ok()

    _assert_installed(conda, update_channel, target, target_args, PACKAGE_A, "2.0")
    _assert_installed(conda, update_channel, file_env, file_env_args, PACKAGE_A, "1.0")


@pytest.mark.covers(677)
def test_env_update_keeps_packages_not_in_file(
    conda, update_env_with_unlisted_package, update_channel
):
    """Update without ``--prune`` and leave packages the file does not list untouched."""
    env_name, prefix, environment_file = update_env_with_unlisted_package

    conda("env", "update", "-f", str(environment_file)).assert_ok()

    updated = list_installed_packages(conda, "-n", env_name)
    _require_version(updated, PACKAGE_A, "2.0", env=env_name)
    _assert_payload(prefix, update_channel, PACKAGE_A, "2.0")
    _require_version(updated, PACKAGE_B, "1.0", env=env_name)
    _assert_payload(prefix, update_channel, PACKAGE_B, "1.0")


@pytest.mark.covers(244)
def test_env_update_prune_removes_packages_not_in_file(
    conda, update_env_with_unlisted_package, update_channel
):
    """Remove packages the file does not list from the package list and disk with ``--prune``."""
    env_name, prefix, environment_file = update_env_with_unlisted_package
    package_file = prefix / "site-packages" / PACKAGE_B / "__init__.py"
    assert package_file.is_file(), f"Expected {PACKAGE_B} at {package_file}"

    conda("env", "update", "-n", env_name, "-f", str(environment_file), "--prune").assert_ok()

    updated = list_installed_packages(conda, "-n", env_name)
    _require_version(updated, PACKAGE_A, "2.0", env=env_name)
    _assert_payload(prefix, update_channel, PACKAGE_A, "2.0")
    assert PACKAGE_B not in updated, f"--prune must remove {PACKAGE_B}. Got: {updated.names}"
    assert not (prefix / PACKAGE_FILES[PACKAGE_B]).exists(), (
        f"--prune must remove {PACKAGE_FILES[PACKAGE_B]} from disk"
    )
    assert not package_file.exists(), f"--prune must remove {package_file} from disk"


@pytest.mark.covers(678)
def test_env_update_file_spellings_equivalent(conda, make_env, update_channel, tmp_path):
    """Verify ``-f`` and ``--file`` produce the same updated environment."""
    short_name, short_prefix = make_env()
    long_name, long_prefix = make_env()
    channel_arg = f"{update_channel.as_uri()}::"
    conda("install", "-n", short_name, f"{channel_arg}{PACKAGE_A}=1.0").assert_ok()
    conda("install", "-n", long_name, f"{channel_arg}{PACKAGE_A}=1.0").assert_ok()
    _require_version(
        list_installed_packages(conda, "-n", short_name), PACKAGE_A, "1.0", env=short_name
    )
    _require_version(
        list_installed_packages(conda, "-n", long_name), PACKAGE_A, "1.0", env=long_name
    )
    short_file = tmp_path / "short.yml"
    long_file = tmp_path / "long.yml"
    _write_environment_file(short_file, update_channel, [f"{PACKAGE_A}=2.0"], name=short_name)
    _write_environment_file(long_file, update_channel, [f"{PACKAGE_A}=2.0"], name=long_name)

    conda("env", "update", "-f", str(short_file)).assert_ok()
    conda("env", "update", "--file", str(long_file)).assert_ok()

    short_installed = list_installed_packages(conda, "-n", short_name)
    long_installed = list_installed_packages(conda, "-n", long_name)
    short_state = (
        {(record.name, record.version) for record in short_installed},
        (short_prefix / PACKAGE_FILES[PACKAGE_A]).read_bytes(),
    )
    long_state = (
        {(record.name, record.version) for record in long_installed},
        (long_prefix / PACKAGE_FILES[PACKAGE_A]).read_bytes(),
    )
    expected_state = (
        {(PACKAGE_A, "2.0")},
        shipped_file(
            package_archive_path(update_channel, _package(PACKAGE_A, "2.0")),
            PACKAGE_FILES[PACKAGE_A],
        ),
    )
    assert short_state == expected_state, (
        f"-f must update {PACKAGE_A} to 2.0. Got: {short_installed.names}"
    )
    assert long_state == short_state, (
        f"--file must match -f. Packages: {long_installed.names} vs {short_installed.names}"
    )


# =============================================================================
# Edge cases
# =============================================================================


@pytest.mark.covers(679)
def test_env_update_yaml_name_overrides_active_env(
    conda, conda_shell, make_env, update_channel, tmp_conda_root
):
    """Run ``conda env update -f`` from an activated env and update the env the file names."""
    active_name, active_prefix = make_env()
    named_name, named_prefix = make_env()
    channel_arg = f"{update_channel.as_uri()}::"
    conda("install", "-n", active_name, f"{channel_arg}{PACKAGE_A}=1.0").assert_ok()
    conda("install", "-n", named_name, f"{channel_arg}{PACKAGE_A}=1.0").assert_ok()
    _require_version(
        list_installed_packages(conda, "-n", active_name), PACKAGE_A, "1.0", env=active_name
    )
    _require_version(
        list_installed_packages(conda, "-n", named_name), PACKAGE_A, "1.0", env=named_name
    )
    environment_file = tmp_conda_root / "environment.yml"
    _write_environment_file(environment_file, update_channel, [f"{PACKAGE_A}=2.0"], name=named_name)

    conda_shell.run_in_activated_env(active_name, "conda env update -f environment.yml").assert_ok()

    _assert_installed(conda, update_channel, named_prefix, ("-n", named_name), PACKAGE_A, "2.0")
    _assert_installed(conda, update_channel, active_prefix, ("-n", active_name), PACKAGE_A, "1.0")


# =============================================================================
# Negative test cases
# =============================================================================


@pytest.mark.covers(680)
def test_env_update_rejects_unsupported_option(conda):
    """``conda env update`` reports unsupported options on stderr."""
    conda("env", "update", "--not-a-real-option").assert_error(
        code=2,
        contains="unrecognized arguments: --not-a-real-option",
    )


@pytest.mark.covers(681)
def test_env_update_without_target_fails(conda, envs_dir, tmp_path):
    """Reject a YAML file without a name when no target is specified."""
    environment_file = tmp_path / "environment.yml"
    environment_file.write_text(f"dependencies:\n  - {PACKAGE_A}\n", encoding="utf-8")
    before = EnvList.from_json(conda("env", "list", "--json").assert_ok())
    before_dirs = set(envs_dir.iterdir())

    conda("env", "update", "-f", str(environment_file)).assert_error(
        code=1, contains="Provide an environment name via --name or -n"
    )

    after = EnvList.from_json(conda("env", "list", "--json").assert_ok())
    assert set(after.prefixes) == set(before.prefixes), "Registered environment prefixes changed"
    assert set(envs_dir.iterdir()) == before_dirs, f"Entries in {envs_dir} changed"
