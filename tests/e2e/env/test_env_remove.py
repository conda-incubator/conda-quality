# SPDX-License-Identifier: BSD-3-Clause
"""E2E tests for removing environments with ``conda env remove``."""

from __future__ import annotations

import pytest
from shared.env_asserts import (
    PACKAGE_NAME,
    assert_registered_env_absent,
    assert_registered_env_created,
)
from shared.helpers import list_installed_packages

from conda_e2e.parsers.install import InstallResult as EnvRemoveResult
from conda_e2e.utils import is_same_path, package_init_file

# `env remove` uses a different prompt from `create` and `install`.
REMOVE_CONFIRM_PROMPT = "(y/[n])?"


# =============================================================================
# Positive test cases
# =============================================================================


@pytest.mark.parametrize(
    "target_type",
    [
        pytest.param("name", marks=[pytest.mark.covers(229), pytest.mark.smoke], id="name"),
        pytest.param("prefix", marks=[pytest.mark.covers(230), pytest.mark.smoke], id="prefix"),
    ],
)
def test_env_remove_by_target(conda, make_env, tmp_path, target_type):
    """Run ``conda env remove`` by name (``-n``) or prefix (``-p``), preserving its sibling."""
    if target_type == "name":
        env_name, target = make_env()
        target_args = ("-n", env_name)
    else:
        target = tmp_path / "target-env"
        conda("create", "-p", str(target)).assert_ok()
        target_args = ("-p", str(target))
    _, sibling = make_env()
    sibling_marker = sibling / "sibling-marker.txt"
    marker_contents = b"sibling environment must remain untouched"
    sibling_marker.write_bytes(marker_contents)
    assert_registered_env_created(conda, target)
    assert_registered_env_created(conda, sibling)

    conda("env", "remove", *target_args).assert_ok()

    assert_registered_env_absent(conda, target)
    assert_registered_env_created(conda, sibling)
    assert sibling_marker.read_bytes() == marker_contents, (
        f"Removing {target} should preserve sibling file {sibling_marker}"
    )


@pytest.mark.covers(673)
def test_env_remove_declining_confirmation_preserves_env(conda, make_env):
    """Run ``conda env remove -n`` and preserve the environment and packages when declined."""
    env_name, prefix = make_env()
    conda("install", "-n", env_name, PACKAGE_NAME).assert_ok()
    assert_registered_env_created(conda, prefix)
    packages_before_remove_attempt = list_installed_packages(conda, "-n", env_name)
    assert PACKAGE_NAME in packages_before_remove_attempt, (
        f"Expected {PACKAGE_NAME} installed in {env_name}. "
        f"Got: {packages_before_remove_attempt.names}"
    )
    package_file = package_init_file(prefix, PACKAGE_NAME)
    package_contents_before_remove_attempt = package_file.read_bytes()

    declined = conda(
        "env",
        "remove",
        "-n",
        env_name,
        extra_env={"CONDA_ALWAYS_YES": "no"},
        stdin="n\n",
    ).assert_ok()

    assert REMOVE_CONFIRM_PROMPT in declined.stdout, (
        f"Expected the removal prompt without -y. Got:\n{declined.stdout}"
    )
    assert "CondaSystemExit: Exiting" in declined.stderr, (
        f"Declining should exit cleanly via CondaSystemExit. Got stderr:\n{declined.stderr}"
    )
    assert_registered_env_created(conda, prefix)
    assert package_file.read_bytes() == package_contents_before_remove_attempt, (
        f"Declining removal should preserve the contents of {package_file}"
    )
    packages_after_remove_attempt = list_installed_packages(conda, "-n", env_name)
    assert set(packages_after_remove_attempt) == set(packages_before_remove_attempt), (
        "Declining removal should leave installed packages unchanged"
    )


@pytest.mark.covers(232)
@pytest.mark.smoke
def test_env_remove_yes_flag_skips_confirmation(conda, make_env):
    """Run `conda env remove -n ... -y` to remove a populated environment without prompting."""
    env_name, prefix = make_env()
    conda("install", "-n", env_name, PACKAGE_NAME).assert_ok()
    assert_registered_env_created(conda, prefix)
    package_file = package_init_file(prefix, PACKAGE_NAME)
    assert package_file.is_file(), f"Expected {PACKAGE_NAME} at {package_file}"

    result = conda(
        "env",
        "remove",
        "-n",
        env_name,
        "-y",
        extra_env={"CONDA_ALWAYS_YES": "no"},
        stdin="n\n",
    ).assert_ok()

    assert REMOVE_CONFIRM_PROMPT not in result.stdout, (
        f"-y should skip the confirmation prompt. Got:\n{result.stdout}"
    )
    assert_registered_env_absent(conda, prefix)


@pytest.mark.covers(231)
def test_env_remove_json(conda, make_env):
    """Run `conda env remove -n ... --json` to report the removed environment and packages."""
    env_name, prefix = make_env()
    conda("install", "-n", env_name, PACKAGE_NAME).assert_ok()
    assert_registered_env_created(conda, prefix)
    packages_before_remove = list_installed_packages(conda, "-n", env_name)
    assert PACKAGE_NAME in packages_before_remove, (
        f"Expected {PACKAGE_NAME} installed in {env_name}. Got: {packages_before_remove.names}"
    )
    package_file = package_init_file(prefix, PACKAGE_NAME)
    assert package_file.is_file(), f"Expected {PACKAGE_NAME} at {package_file}"
    before = {(package.name, package.version) for package in packages_before_remove}

    result = conda("env", "remove", "-n", env_name, "--json").assert_ok()

    output = EnvRemoveResult.from_json(result)
    assert output.success
    assert is_same_path(output.prefix, prefix)
    assert not output.link_packages
    assert {(package.name, package.version) for package in output.unlink_packages} == before
    assert_registered_env_absent(conda, prefix)


# =============================================================================
# Negative test cases
# =============================================================================


@pytest.mark.covers(672)
def test_env_remove_rejects_unsupported_option(conda):
    """``conda env remove`` reports unsupported options on stderr."""
    conda("env", "remove", "--not-a-real-option").assert_error(
        code=2,
        contains="unrecognized arguments: --not-a-real-option",
    )
