# SPDX-License-Identifier: BSD-3-Clause
"""E2E tests for ``conda list``."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse
from urllib.request import url2pathname

import pytest

from conda_e2e.channel import Package, build_local_channel
from conda_e2e.parsers.list import PackageList
from conda_e2e.utils import env_prefix, is_same_path, unique_env_name

if TYPE_CHECKING:
    from conda_e2e.result import CommandResult

PACKAGE_NAME = "conda-e2e-list-probe"
DEPENDENCY_NAME = "conda-e2e-list-dependency"
PROBE_FILE = f"{PACKAGE_NAME}.txt"
DEPENDENCY_FILE = f"{DEPENDENCY_NAME}.txt"


def assert_reports_packages(packages: PackageList, expected: tuple[str, ...]) -> None:
    """Assert the report contains exactly the ``expected`` package names."""
    assert sorted(packages.names) == sorted(expected), f"Unexpected records. Got: {packages.names}"


def assert_local_file_url(url: str, expected_path: Path) -> None:
    """Assert ``url`` is an unauthenticated ``file://`` URL resolving to ``expected_path``."""
    parsed = urlparse(url)
    assert parsed.scheme == "file", f"Expected a file:// URL, got: {url!r}"
    assert not parsed.netloc, f"Expected a local URL, got: {url!r}"
    assert is_same_path(url2pathname(parsed.path), expected_path), (
        f"URL should resolve to {expected_path}, got: {url!r}"
    )


def assert_packages_from_channel(packages: PackageList, channel: Path, *expected: Package) -> None:
    """Assert ``packages`` reports exactly ``expected`` built from ``channel``.

    Records are compared as a multiset of ``(name, version, build)`` and each
    record's channel URL is resolved against ``channel``, so duplicate, missing,
    or misattributed records cannot pass.
    """
    actual = sorted((r.name, r.version, r.build) for r in packages)
    expected_records = sorted((p.name, p.version, p.metadata["build"]) for p in expected)
    assert actual == expected_records, f"Expected {expected_records}. Got: {actual}"
    for record in packages:
        assert_local_file_url(record.channel, channel)


def expected_export_records(*packages: Package) -> list[str]:
    """Return the sorted requirement lines expected for ``packages``."""
    return sorted(
        f"{package.name}={package.version}={package.metadata['build']}" for package in packages
    )


def export_records(result: CommandResult) -> list[str]:
    """Return the sorted non-comment requirement lines from ``conda list --export`` output."""
    return sorted(
        stripped
        for line in result.stdout.splitlines()
        if (stripped := line.strip()) and not stripped.startswith("#")
    )


# =============================================================================
# Positive test cases
# =============================================================================


@pytest.fixture
def installed_list_environment(conda, make_env, tmp_path):
    """Create an environment with a local package and its dependency."""
    dependency = Package(DEPENDENCY_NAME, "1.0", noarch="generic", files=(DEPENDENCY_FILE,))
    probe = Package(
        PACKAGE_NAME, "1.0", depends=(dependency.name,), noarch="generic", files=(PROBE_FILE,)
    )
    channel = build_local_channel(tmp_path / "list-channel", [dependency, probe])
    env_name, env_path = make_env()
    conda(
        "install", "-n", env_name, PACKAGE_NAME, "-c", channel.as_uri(), "--override-channels"
    ).assert_ok()
    probe_file = env_path / PROBE_FILE
    assert probe_file.is_file(), f"Setup: probe must be unpacked at {probe_file}"
    dependency_file = env_path / DEPENDENCY_FILE
    assert dependency_file.is_file(), f"Setup: dependency must be unpacked at {dependency_file}"

    return env_name, env_path, channel, probe, dependency


@pytest.mark.covers(439)
@pytest.mark.smoke
def test_list_reports_installed_packages(conda_shell, installed_list_environment):
    """Bare ``conda list`` reports installed records from the activated environment.

    The install command names only the probe, so the listing must also report
    its implicitly installed dependency.
    """
    env_name, env_path, channel, probe, dependency = installed_list_environment
    result = conda_shell.run_in_activated_env(env_name, "conda list").assert_ok()
    packages = PackageList.from_stdout(result)

    assert_reports_packages(packages, (PACKAGE_NAME, DEPENDENCY_NAME))
    record = packages.get(PACKAGE_NAME)
    assert record.version == probe.version, f"Wrong version: {record}"
    assert record.build == probe.metadata["build"], f"Wrong build: {record}"
    assert_local_file_url(record.channel, channel)

    dependency_record = packages.get(DEPENDENCY_NAME)
    assert dependency_record.version == dependency.version, (
        f"Wrong dependency version: {dependency_record}"
    )

    assert is_same_path(packages.environment, env_path), (
        f"Header points at {packages.environment!r}, expected {env_path}"
    )


@pytest.mark.covers(440)
def test_list_reports_installed_packages_json(conda, installed_list_environment):
    """``conda list --json`` reports installed records and their expected fields."""
    env_name, _, channel, probe, dependency = installed_list_environment
    result = conda("list", "-n", env_name, "--json").assert_ok()
    packages = PackageList.from_json(result)

    assert_reports_packages(packages, (probe.name, dependency.name))
    expected_keys = {
        "base_url",
        "build_number",
        "build_string",
        "channel",
        "dist_name",
        "name",
        "platform",
        "version",
    }
    for record in packages:
        assert expected_keys <= record.json_keys, (
            f"Expected JSON fields {expected_keys} for {record.name}, got {record.json_keys}"
        )

    record = packages.get(probe.name)
    assert record.version == probe.version, f"Wrong version: {record}"
    assert record.build_string == probe.metadata["build"], f"Wrong build string: {record}"
    assert type(record.build_number) is int, f"Build number must be an integer: {record}"
    assert record.build_number == probe.metadata["build_number"], f"Wrong build number: {record}"
    assert record.channel == channel.name, f"Wrong channel: {record.channel!r}"
    assert record.dist_name == probe.filename.removesuffix(".tar.bz2"), f"Wrong dist name: {record}"
    assert record.platform == probe.metadata["subdir"], f"Wrong platform: {record}"
    assert record.base_url is not None, f"Missing base URL: {record}"
    assert_local_file_url(record.base_url, channel)


@pytest.mark.covers(461)
def test_list_show_channel_urls_overrides_config(conda, condarc, installed_list_environment):
    """``conda list --show-channel-urls`` reveals the URL that config output hides."""
    env_name, _, channel, probe, dependency = installed_list_environment
    condarc.write_text("show_channel_urls: false\n")

    plain = PackageList.from_stdout(conda("list", "-n", env_name).assert_ok())
    assert_reports_packages(plain, (probe.name, dependency.name))
    assert {record.channel for record in plain} == {""}, (
        f"Config false should hide the channel: {[r.channel for r in plain]}"
    )

    flagged = PackageList.from_stdout(
        conda("list", "-n", env_name, "--show-channel-urls").assert_ok()
    )
    assert_reports_packages(flagged, (probe.name, dependency.name))
    for record in flagged:
        assert_local_file_url(record.channel, channel)


@pytest.mark.covers(441)
def test_list_named_environment(conda, make_env, installed_list_environment):
    """``conda list -n`` selects the named environment and ``--name`` matches it.

    The baseline lists the bare current environment, which is empty, so switching to
    the populated environment is observable rather than assumed.
    """
    env_name, env_path, _, probe, dependency = installed_list_environment
    _, current_env_path = make_env()
    current_env = {"CONDA_PREFIX": str(current_env_path)}

    baseline = PackageList.from_stdout(conda("list", extra_env=current_env).assert_ok())
    assert is_same_path(baseline.environment, current_env_path), (
        f"Baseline header points at {baseline.environment!r}, expected {current_env_path}"
    )
    assert not baseline.names, f"Current environment should be empty: {baseline.names}"

    result = conda("list", "-n", env_name, extra_env=current_env).assert_ok()
    packages = PackageList.from_stdout(result)
    assert is_same_path(packages.environment, env_path), (
        f"Header points at {packages.environment!r}, expected {env_path}"
    )
    assert_reports_packages(packages, (probe.name, dependency.name))

    long_form = conda("list", "--name", env_name, extra_env=current_env).assert_ok()
    assert long_form.stdout == result.stdout, "The -n and --name outputs differ"


@pytest.mark.covers(442)
def test_list_environment_by_prefix(conda, make_env, installed_list_environment):
    """``conda list -p`` selects the given prefix instead of the current environment."""
    _, env_path, _, probe, dependency = installed_list_environment
    _, current_env_path = make_env()
    current_env = {"CONDA_PREFIX": str(current_env_path)}

    baseline = PackageList.from_stdout(conda("list", extra_env=current_env).assert_ok())
    assert is_same_path(baseline.environment, current_env_path), (
        f"Baseline header points at {baseline.environment!r}, expected {current_env_path}"
    )
    assert not baseline.names, f"Current environment should be empty: {baseline.names}"

    result = conda("list", "-p", env_path, extra_env=current_env).assert_ok()
    packages = PackageList.from_stdout(result)
    assert is_same_path(packages.environment, env_path), (
        f"Header points at {packages.environment!r}, expected {env_path}"
    )
    assert_reports_packages(packages, (probe.name, dependency.name))


@pytest.mark.covers(452)
def test_list_full_name_matches_only_exact_package(conda, tmp_path, installed_list_environment):
    """``conda list --full-name`` excludes longer package names containing the match."""
    env_name, env_path, _, probe, dependency = installed_list_environment
    # Match at both ends so omitting either full-name boundary includes this package.
    related_name = f"{probe.name}-{probe.name}"
    related_file = f"{related_name}.txt"
    related = Package(related_name, probe.version, noarch="generic", files=(related_file,))
    channel = build_local_channel(tmp_path / "full-name-channel", [probe, dependency, related])
    conda(
        "install", "-n", env_name, related.name, "-c", channel.as_uri(), "--override-channels"
    ).assert_ok()
    assert (env_path / related_file).is_file(), f"Setup: {related.name} must be unpacked"

    baseline = PackageList.from_stdout(conda("list", "-n", env_name, probe.name).assert_ok())
    assert_reports_packages(baseline, (probe.name, related.name))

    result = conda("list", "-n", env_name, "--full-name", probe.name).assert_ok()
    packages = PackageList.from_stdout(result)
    assert is_same_path(packages.environment, env_path), (
        f"Header points at {packages.environment!r}, expected {env_path}"
    )
    assert_reports_packages(packages, (probe.name,))


@pytest.mark.covers(453)
def test_list_explicit_reports_package_urls(conda, installed_list_environment):
    """``conda list --explicit`` reports URLs for the installed packages."""
    env_name, _, channel, probe, dependency = installed_list_environment
    result = conda("list", "-n", env_name, "--explicit").assert_ok()
    lines = [
        line.strip()
        for line in result.stdout.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert lines[:1] == ["@EXPLICIT"], f"Missing explicit marker: {result.stdout}"

    urls = [urlparse(line) for line in lines[1:]]
    expected_paths = [
        channel / package.metadata["subdir"] / package.filename for package in (probe, dependency)
    ]
    assert len(urls) == len(expected_paths), f"Unexpected package URLs: {lines[1:]}"
    for url in urls:
        assert url.scheme == "file", f"Expected a file URL: {url.geturl()}"
        assert not url.netloc, f"Expected a local file URL: {url.geturl()}"

    paths = [Path(url2pathname(url.path)) for url in urls]
    for expected in expected_paths:
        assert sum(is_same_path(path, expected) for path in paths) == 1, (
            f"Expected package URL for {expected}, got {lines[1:]}"
        )


@pytest.mark.covers(186, 453)
@pytest.mark.parametrize("target_kind", ["name", "prefix"])
def test_list_explicit_output_recreates_environment(
    conda, envs_dir, tmp_path, installed_list_environment, target_kind
):
    """``conda list --explicit`` output recreates the same packages, payloads included.

    Parametrized over both supported target selectors, ``-n`` and ``-p``.
    """
    env_name, env_path, channel, probe, dependency = installed_list_environment
    explicit = conda("list", "-n", env_name, "--explicit").assert_ok()
    spec_file = tmp_path / "explicit.txt"
    spec_file.write_text(explicit.stdout)

    if target_kind == "name":
        recreated_name = unique_env_name()
        recreated_path = env_prefix(envs_dir, recreated_name)
        recreate_args = ["-n", recreated_name]
    else:
        recreated_path = tmp_path / "recreated-environment"
        recreate_args = ["-p", str(recreated_path)]

    conda("create", *recreate_args, "--file", str(spec_file)).assert_ok()
    probe_payload = recreated_path / PROBE_FILE
    assert probe_payload.is_file(), f"Probe payload must be unpacked at {probe_payload}"
    assert probe_payload.read_bytes() == (env_path / PROBE_FILE).read_bytes(), (
        f"Probe payload content differs: {probe_payload}"
    )
    dependency_payload = recreated_path / DEPENDENCY_FILE
    assert dependency_payload.is_file(), (
        f"Dependency payload must be unpacked at {dependency_payload}"
    )
    assert dependency_payload.read_bytes() == (env_path / DEPENDENCY_FILE).read_bytes(), (
        f"Dependency payload content differs: {dependency_payload}"
    )

    source = PackageList.from_stdout(conda("list", "-n", env_name).assert_ok())
    assert_packages_from_channel(source, channel, probe, dependency)

    recreated = PackageList.from_stdout(conda("list", *recreate_args).assert_ok())
    assert_packages_from_channel(recreated, channel, probe, dependency)


@pytest.mark.covers(454)
def test_list_export_reports_requirements_format(conda, installed_list_environment):
    """``conda list --export`` reports one ``name=version=build`` line per installed package."""
    env_name, _, _, probe, dependency = installed_list_environment
    result = conda("list", "-n", env_name, "--export").assert_ok()
    assert export_records(result) == expected_export_records(dependency, probe), (
        f"Unexpected export records: {result.stdout}"
    )


@pytest.mark.covers(462)
def test_list_export_short_flag_matches_long_form(conda, installed_list_environment):
    """``conda list -e`` matches ``--export`` byte for byte."""
    env_name, _, _, probe, dependency = installed_list_environment
    short = conda("list", "-n", env_name, "-e").assert_ok()
    long_form = conda("list", "-n", env_name, "--export").assert_ok()
    assert export_records(short) == expected_export_records(dependency, probe), (
        f"Unexpected export records: {short.stdout}"
    )
    assert short.stdout == long_form.stdout, "The -e and --export outputs differ"
