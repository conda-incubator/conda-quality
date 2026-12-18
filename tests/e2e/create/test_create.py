# SPDX-License-Identifier: BSD-3-Clause
"""E2E tests for conda create — Target Environment and top-level options."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

import pytest
from create_asserts import (
    ENVIRONMENT_YML_FILE,
    FILE_PACKAGE,
    PACKAGE_NAME,
    REQUIREMENTS_FILE,
    REQUIREMENTS_PACKAGES,
    assert_env_not_created,
    assert_modules_resolve_in_env,
    assert_package_importable,
    require_package_init_files,
)
from shared.helpers import (
    CLOBBER_PACKAGES,
    build_clobber_channel,
    list_installed_packages,
    pick_second_newest_and_latest,
    write_clobber_condarc,
)
from shared.package_asserts import (
    assert_clobber_packages_unpacked,
    assert_clobber_payload_installed,
    assert_package_present,
)

from conda_e2e.channel import Package, build_local_channel
from conda_e2e.parsers.env import EnvList
from conda_e2e.utils import (
    IS_WINDOWS,
    env_exists,
    env_prefix,
    package_init_file,
    unique_env_name,
)

# =============================================================================
# Target Environment Specification (-n, -p)
# =============================================================================


@pytest.mark.covers(151, 153)
@pytest.mark.smoke
@pytest.mark.parametrize("target_type", ["name", "prefix"])
def test_create_env(conda, envs_dir, tmp_path, target_type):
    """``conda create -n NAME`` and ``-p PATH`` both create a working environment.

    The env must land at the chosen location (under ``envs_dirs`` for -n, at the
    exact path for -p), be registered by prefix in both env-list output modes,
    and contain the requested package.
    """
    env_name = unique_env_name()
    target, prefix = {
        "name": (("-n", env_name), env_prefix(envs_dir, env_name)),
        "prefix": (("-p", str(tmp_path / "prefix-env")), tmp_path / "prefix-env"),
    }[target_type]

    assert not env_exists(prefix), f"Environment shouldn't exist yet: {prefix}"
    conda("create", *target, PACKAGE_NAME).assert_ok()

    assert env_exists(prefix), f"Expected env directory at {prefix}"

    listed = EnvList.from_stdout(conda("env", "list").assert_ok())
    assert listed.get_by_prefix(prefix) is not None, (
        f"{prefix} not in reported envs: {listed.prefixes}"
    )

    listed_json = EnvList.from_json(conda("env", "list", "--json").assert_ok())
    assert listed_json.get_by_prefix(prefix) is not None, (
        f"{prefix} not in reported envs (--json): {listed_json.prefixes}"
    )

    installed = list_installed_packages(conda, *target)
    assert PACKAGE_NAME in installed, f"{PACKAGE_NAME} should be installed. Got: {installed.names}"

    assert_package_importable(conda, PACKAGE_NAME, *target)


@pytest.mark.covers(152)
@pytest.mark.smoke
def test_create_multiple_packages(conda):
    """``conda create`` with python and several packages installs every requested spec."""
    env_name = unique_env_name()
    python_version = "3.12"
    # six is not currently in flask's dependency tree, so its presence proves the
    # second spec was honored rather than pulled in transitively.
    packages = (PACKAGE_NAME, "six")

    conda("create", "-n", env_name, f"python={python_version}", *packages).assert_ok()

    installed = list_installed_packages(conda, "-n", env_name)
    missing = [name for name in ("python", *packages) if name not in installed]
    assert not missing, (
        f"All requested packages should be installed. Missing: {missing}. Got: {installed.names}"
    )
    python = installed.get("python")
    assert python.version.startswith(f"{python_version}."), (
        f"python should honor the python={python_version} spec. Got: {python.version}"
    )
    for package in packages:
        assert_package_importable(conda, package, "-n", env_name)


# =============================================================================
# options (--clone, --file)
# =============================================================================


@pytest.mark.covers(154, 155)
@pytest.mark.smoke
@pytest.mark.parametrize("source_type", ["name", "path"])
def test_create_clone(conda, envs_dir, tmp_path, source_type):
    """``conda create --clone`` clones an environment by name or by prefix path.

    The source env is seeded with an older (non-latest) version of the package:
    a broken clone that silently installs the latest version instead of copying
    the source's would otherwise be indistinguishable, since both resolve to the
    same records when the source is already at the latest version.
    """
    source_name = unique_env_name()
    clone_name = unique_env_name()
    source_target = {
        "name": ("-n", source_name),
        "path": ("-p", str(tmp_path / "source-env")),
    }[source_type]
    clone_source = source_target[1]
    source_version, _ = pick_second_newest_and_latest(conda, PACKAGE_NAME)

    # Create source environment at a non-latest version
    conda("create", *source_target, f"{PACKAGE_NAME}={source_version}").assert_ok()
    source_packages = list_installed_packages(conda, *source_target)

    conda("create", "-n", clone_name, "--clone", clone_source).assert_ok()

    clone_packages = list_installed_packages(conda, "-n", clone_name)

    source_records = {package.name: package for package in source_packages}
    clone_records = {package.name: package for package in clone_packages}
    common_names = source_records.keys() & clone_records.keys()
    differing = [name for name in common_names if source_records[name] != clone_records[name]]
    assert clone_records == source_records, (
        f"Clone should reproduce every source package exactly (version, build, channel). "
        f"Source-only: {source_records.keys() - clone_records.keys()}, "
        f"Clone-only: {clone_records.keys() - source_records.keys()}, "
        f"Differing: {differing}"
    )
    source_record = source_records[PACKAGE_NAME]
    assert source_record.version == source_version, (
        f"Source env should have {PACKAGE_NAME}=={source_version}. Got: {source_record.version}"
    )

    # Check that the package files landed in the clone. Importing would test the
    # channel's dependency resolution: the pinned old build can pull an incompatible
    # dependency (flask 2.0.3 with werkzeug 3.x), which breaks the import in the
    # source env too, so a clone can't fix it.
    clone_flask_init = package_init_file(env_prefix(envs_dir, clone_name), PACKAGE_NAME)
    assert clone_flask_init.is_file(), f"Clone should unpack {PACKAGE_NAME} at {clone_flask_init}"


@pytest.mark.covers(185)
def test_create_from_requirements_file(conda):
    """``conda create --file`` creates an environment with every package it lists."""
    env_name = unique_env_name()

    conda("create", "-n", env_name, "--file", str(REQUIREMENTS_FILE)).assert_ok()

    installed = list_installed_packages(conda, "-n", env_name)
    missing = set(REQUIREMENTS_PACKAGES) - set(installed.names)
    assert not missing, f"packages from {REQUIREMENTS_FILE.name} not installed: {missing}"


@pytest.mark.covers(197)
def test_create_from_environment_yml(conda, envs_dir):
    """``conda create --file environment.yml`` creates env, ignoring the name field.

    The environment.yml's ``name: should-be-ignored`` field must be ignored: the
    -n flag determines the env name, and no env named after the ignored field
    should exist.
    """
    env_name = unique_env_name()

    conda("create", "-n", env_name, "--file", str(ENVIRONMENT_YML_FILE)).assert_ok()

    assert_env_not_created(envs_dir, "should-be-ignored")
    installed = list_installed_packages(conda, "-n", env_name)
    assert FILE_PACKAGE in installed, (
        f"{FILE_PACKAGE} from {ENVIRONMENT_YML_FILE.name} should be installed. "
        f"Got: {installed.names}"
    )


@pytest.mark.covers(187)
def test_create_from_multiple_files(conda, envs_dir, tmp_path):
    """``conda create --file a --file b`` merges specs from repeated ``--file`` flags.

    Note: conda refuses to mix file formats (requirements.txt + cep-24), so the
    merge is exercised with two requirements files. The mixed-format rejection is
    covered by ``test_create_from_mixed_file_formats_fails``.
    """
    click_package = "click"
    six_package = "six"
    reqs_a = tmp_path / "reqs-a.txt"
    reqs_a.write_text(f"{click_package}\n")
    reqs_b = tmp_path / "reqs-b.txt"
    reqs_b.write_text(f"{six_package}\n")
    env_name = unique_env_name()

    conda("create", "-n", env_name, "--file", str(reqs_a), "--file", str(reqs_b)).assert_ok()

    env_path = env_prefix(envs_dir, env_name)
    installed = list_installed_packages(conda, "-n", env_name)
    for package in (click_package, six_package):
        assert_package_present(installed, package, env_name)
    assert_modules_resolve_in_env(conda, env_name, env_path, click_package, six_package)


@pytest.mark.covers(188)
def test_create_file_with_format_override(conda, envs_dir, tmp_path):
    """``conda create --file <name> --format requirements.txt`` is accepted and installs the specs.

    Requirements content is auto-detected even without the flag, so this test does not prove
    ``--format`` was honored. ``test_create_format_override_rejects_mismatched_format`` does.
    """
    spec_file = tmp_path / "spec-input.txt"
    spec_file.write_text(REQUIREMENTS_FILE.read_text())
    env_name = unique_env_name()

    conda(
        "create", "-n", env_name, "--file", str(spec_file), "--format", "requirements.txt"
    ).assert_ok()

    env_path = env_prefix(envs_dir, env_name)
    installed = list_installed_packages(conda, "-n", env_name)
    for package in REQUIREMENTS_PACKAGES:
        assert_package_present(installed, package, env_name)
    assert_modules_resolve_in_env(conda, env_name, env_path, *REQUIREMENTS_PACKAGES)


# =============================================================================
# Package linking (--copy)
# =============================================================================


@pytest.mark.covers(676)
@pytest.mark.isolated_pkgs_cache
def test_create_hardlinks_to_cache_by_default(conda, envs_dir, cache_dir):
    """``conda create`` hardlinks package files to the cache by default."""
    env_name = unique_env_name()

    conda("create", "-n", env_name, PACKAGE_NAME).assert_ok()

    env_file, cache_file = require_package_init_files(
        cache_dir, env_prefix(envs_dir, env_name), PACKAGE_NAME
    )
    assert not env_file.is_symlink(), "create should hardlink to the cache, not symlink to it"
    assert env_file.samefile(cache_file), (
        "create should hardlink to the cache by default, but made a copy instead"
    )


@pytest.mark.covers(189)
@pytest.mark.isolated_pkgs_cache
def test_create_copy_creates_file_copies(conda, envs_dir, cache_dir):
    """``conda create --copy`` copies package files instead of hardlinking to the cache."""
    env_name = unique_env_name()

    conda("create", "-n", env_name, "--copy", PACKAGE_NAME).assert_ok()

    env_file, cache_file = require_package_init_files(
        cache_dir, env_prefix(envs_dir, env_name), PACKAGE_NAME
    )
    assert env_file.stat().st_size > 0, f"{env_file} is empty, so a byte comparison proves nothing"
    assert not env_file.samefile(cache_file), (
        "--copy should create an independent file, not a hardlink to the cache"
    )
    assert env_file.stat().st_nlink == 1, (
        "--copy should not hardlink the environment file to any other file"
    )
    assert env_file.read_bytes() == cache_file.read_bytes(), (
        "--copy should produce a file with content identical to the cache"
    )


@pytest.mark.covers(190)
def test_create_clobber_suppresses_overlap_warning(conda, envs_dir, condarc, tmp_path):
    """``conda create --clobber`` overwrites overlapping files without ClobberWarning."""
    channel = build_clobber_channel(tmp_path / "channel")
    write_clobber_condarc(condarc, channel, path_conflict="warn")

    # Baseline: without --clobber, the overlapping packages warn (but still create,
    # since path_conflict: warn overwrites the shared files regardless of --clobber).
    baseline = conda("create", "-n", unique_env_name(), *CLOBBER_PACKAGES).assert_ok()
    assert "ClobberWarning" in baseline.stderr, (
        f"Without --clobber, overlapping packages should emit ClobberWarning. "
        f"Got stderr:\n{baseline.stderr[:500]}"
    )

    env_name = unique_env_name()
    result = conda("create", "-n", env_name, "--clobber", *CLOBBER_PACKAGES).assert_ok()
    assert "ClobberWarning" not in result.stderr, (
        f"--clobber should suppress ClobberWarning. Got stderr:\n{result.stderr[:500]}"
    )

    installed = list_installed_packages(conda, "-n", env_name)
    for package in CLOBBER_PACKAGES:
        assert_package_present(installed, package, env_name)
    assert_clobber_packages_unpacked(env_prefix(envs_dir, env_name))
    assert_clobber_payload_installed(env_prefix(envs_dir, env_name))


@pytest.mark.covers(190)
def test_create_clobber_overrides_path_conflict_prevent(conda, envs_dir, condarc, tmp_path):
    """``conda create --clobber`` succeeds where ``path_conflict: prevent`` would block."""
    channel = build_clobber_channel(tmp_path / "channel")
    # path_conflict: prevent makes the overlap fatal instead of just a warning --
    # this is the setting --clobber must actually override.
    write_clobber_condarc(condarc, channel, path_conflict="prevent")

    # Baseline: without --clobber, path_conflict: prevent refuses to overwrite and fails,
    # leaving no environment behind.
    baseline_name = unique_env_name()
    baseline = conda("create", "-n", baseline_name, *CLOBBER_PACKAGES)
    baseline.assert_error(code=1, contains="ClobberError")
    assert_env_not_created(envs_dir, baseline_name)

    env_name = unique_env_name()
    conda("create", "-n", env_name, "--clobber", *CLOBBER_PACKAGES).assert_ok()

    installed = list_installed_packages(conda, "-n", env_name)
    for package in CLOBBER_PACKAGES:
        assert_package_present(installed, package, env_name)
    assert_clobber_packages_unpacked(env_prefix(envs_dir, env_name))
    assert_clobber_payload_installed(env_prefix(envs_dir, env_name))


# =============================================================================
# Shortcuts (--shortcuts-only)
# =============================================================================


SHORTCUT_PACKAGES = ("menu-a", "menu-b")


def _windows_shortcut_paths() -> list[Path]:
    """Return existing Windows shortcuts for the shortcut test packages."""
    roots = (
        Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ["USERPROFILE"]) / "Desktop",
    )
    found = []
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*.lnk"):
            if any(package in path.name for package in SHORTCUT_PACKAGES):
                found.append(path)
    return found


@pytest.mark.covers(191)
def test_create_shortcuts_only_creates_named_package_shortcut(
    conda, envs_dir, tmp_path, isolated_env_vars
):
    """``conda create --shortcuts-only <name>`` creates a shortcut only for ``<name>``.

    On Windows the shortcut lands in the real Start Menu, because menuinst resolves
    it through the known-folder API rather than the sandboxed APPDATA; the test
    removes the environment afterwards so menuinst deletes that shortcut.
    """
    channel = build_local_channel(
        tmp_path / "channel",
        [
            Package(name, "1.0", noarch="generic", files=(f"Menu/{name}.json",))
            for name in SHORTCUT_PACKAGES
        ],
    )
    env_name = unique_env_name()
    test_failed = False
    recorded_shortcut_paths: list[Path] = []

    try:
        create_result = conda(
            "create",
            "-n",
            env_name,
            "-c",
            channel.as_uri(),
            "--override-channels",
            "--shortcuts-only",
            "menu-a",
            "-y",
            *SHORTCUT_PACKAGES,
        ).assert_ok()

        env_path = env_prefix(envs_dir, env_name)
        installed = list_installed_packages(conda, "-n", env_name)
        for package in SHORTCUT_PACKAGES:
            assert_package_present(installed, package, env_name)
            menu_file = env_path / "Menu" / f"{package}.json"
            assert menu_file.is_file(), f"Menu definition for {package} is missing at {menu_file}"

        if IS_WINDOWS:
            # menuinst resolves the Windows Start Menu through the known-folder API, which
            # ignores the sandboxed APPDATA, and older menuinst versions create the shortcut
            # without writing menuinst.toml. Inspect the standard shortcut locations instead.
            recorded_shortcut_paths = _windows_shortcut_paths()
            menu_a_paths = [path for path in recorded_shortcut_paths if "menu-a" in path.name]
            menu_b_paths = [path for path in recorded_shortcut_paths if "menu-b" in path.name]
            assert menu_a_paths, (
                f"--shortcuts-only menu-a should create a menu-a shortcut. "
                f"Got: {recorded_shortcut_paths}\nstdout:\n{create_result.stdout[:1000]}"
            )
            assert not menu_b_paths, (
                f"--shortcuts-only menu-a should not create a menu-b shortcut. Got: {menu_b_paths}"
            )
        else:
            menuinst_record = env_path / "Menu" / "menuinst.toml"
            shortcuts = tomllib.loads(menuinst_record.read_text())["shortcuts"]
            # Record the paths before asserting on them, so the cleanup below can verify
            # they are gone even when one of these assertions fails.
            recorded_shortcut_paths = [Path(shortcut["path"]) for shortcut in shortcuts]
            assert {shortcut["source"] for shortcut in shortcuts} == {"menu-a.json"}, (
                f"--shortcuts-only menu-a should record only menu-a shortcuts. Got: {shortcuts}"
            )
            sandbox_home = Path(isolated_env_vars["HOME"])
            for shortcut in shortcuts:
                shortcut_path = Path(shortcut["path"])
                assert shortcut_path.exists(), f"Recorded shortcut is missing: {shortcut}"
                assert shortcut_path.resolve().is_relative_to(sandbox_home.resolve()), (
                    f"Shortcut {shortcut_path} is outside the sandboxed home {sandbox_home}"
                )
    except BaseException:
        test_failed = True
        raise
    finally:
        if IS_WINDOWS and env_exists(env_prefix(envs_dir, env_name)):
            # Windows is the one platform menuinst cannot redirect: it resolves the
            # Start Menu through the known-folder API, so the shortcut lands in the
            # real user profile. Removing the env invokes menuinst's removal, which
            # clears that shortcut; the removal must succeed so nothing is left behind.
            removal = conda("env", "remove", "-n", env_name, "-y")
            if not test_failed:
                removal.assert_ok()
        if IS_WINDOWS and not test_failed:
            for shortcut_path in recorded_shortcut_paths:
                assert not shortcut_path.exists(), (
                    f"Removing the environment left the shortcut behind: {shortcut_path}"
                )


# =============================================================================
# Error handling
# =============================================================================


@pytest.mark.covers(661)
def test_create_requires_name_or_prefix(conda):
    """``conda create`` with no arguments fails asking for -n or -p."""
    conda("create").assert_error(
        code=2, contains="one of the arguments -n/--name -p/--prefix is required"
    )


@pytest.mark.covers(202)
@pytest.mark.parametrize(
    ("args", "expected_code", "expected_error"),
    [
        (("--bogus-flag",), 2, "unrecognized arguments: --bogus-flag"),
        (("--clone", "nonexistent-env-12345"), 1, "EnvironmentLocationNotFound"),
        (("nonexistent-pkg-xyz-99999",), 1, "PackagesNotFoundInChannelsError"),
    ],
    ids=[
        "unknown-option",
        "clone-nonexistent",
        "nonexistent-package",
    ],
)
def test_create_fails(conda, envs_dir, args, expected_code, expected_error):
    """``conda create`` fails with the expected exit code and error type."""
    env_name = unique_env_name()

    conda("create", "-n", env_name, *args).assert_error(code=expected_code, contains=expected_error)
    assert_env_not_created(envs_dir, env_name)


@pytest.mark.covers(201)
def test_create_file_nonexistent_fails(conda, envs_dir, tmp_path):
    """``conda create --file`` fails when the file doesn't exist.

    Uses ``tmp_path`` so the path is guaranteed absent on every platform, rather
    than assuming e.g. ``/nonexistent`` doesn't exist.
    """
    env_name = unique_env_name()
    missing_file = tmp_path / "missing-env.yml"

    conda("create", "-n", env_name, "--file", str(missing_file)).assert_error(
        code=1, contains="EnvironmentFileNotFound"
    )
    assert_env_not_created(envs_dir, env_name)


@pytest.mark.covers(200)
def test_create_conflicting_name_and_prefix_fails(conda, envs_dir, tmp_path):
    """``conda create -n NAME -p PATH`` fails: -n and -p are mutually exclusive."""
    env_name = unique_env_name()
    conflict_prefix = tmp_path / "some-env"

    conda("create", "-n", env_name, "-p", str(conflict_prefix), "python").assert_error(
        code=2, contains="not allowed with argument"
    )
    assert_env_not_created(envs_dir, env_name)
    assert not env_exists(conflict_prefix), (
        f"Environment shouldn't exist at the conflicting prefix: {conflict_prefix}"
    )


# =============================================================================
# Negative test cases
# =============================================================================


@pytest.mark.covers(674)
def test_create_from_mixed_file_formats_fails(conda, envs_dir):
    """``conda create --file`` rejects mixing input formats in one command.

    conda requires all ``--file`` inputs to share one format; a requirements.txt
    and a cep-24 environment.yml in the same invocation is an error before any
    environment is created.
    """
    env_name = unique_env_name()

    conda(
        "create",
        "-n",
        env_name,
        "--file",
        str(REQUIREMENTS_FILE),
        "--file",
        str(ENVIRONMENT_YML_FILE),
    ).assert_error(code=1, contains="EnvironmentFileTypeMismatchError")

    assert_env_not_created(envs_dir, env_name)


@pytest.mark.covers(188)
def test_create_format_override_rejects_mismatched_format(conda, envs_dir, tmp_path):
    """``conda create --format environment.yml`` refuses a requirements-format file.

    The file content is valid requirements.txt, so the mismatch can only be caught
    because ``--format`` selects the parser. A command that ignored ``--format`` would
    detect the format from the contents and succeed instead.
    """
    spec_file = tmp_path / "spec-input.txt"
    spec_file.write_text(REQUIREMENTS_FILE.read_text())
    env_name = unique_env_name()

    conda(
        "create", "-n", env_name, "--file", str(spec_file), "--format", "environment.yml"
    ).assert_error(code=1, contains="EnvironmentSpecPluginSelectionError")

    assert_env_not_created(envs_dir, env_name)
