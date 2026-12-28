# SPDX-License-Identifier: BSD-3-Clause
"""E2E tests for conda search output details."""

from __future__ import annotations

import bz2
import hashlib
import json
from urllib.parse import urlparse
from urllib.request import url2pathname

import pytest

from conda_e2e.channel import Package, build_local_channel
from conda_e2e.parsers.search import SearchInfoResult
from conda_e2e.utils import is_same_path

# =============================================================================
# Positive test cases
# =============================================================================


@pytest.mark.covers(576)
def test_search_info_reports_detailed_record_fields(conda, tmp_path):
    """``conda search --info`` reports each matching record's metadata and dependencies."""
    packages = (
        Package("flask", "1.9"),
        Package("flask", "2.0", depends=("python >=3.10", "click >=8"), license="MIT"),
    )
    channel = build_local_channel(tmp_path / "info-channel", list(packages))
    result = conda(
        "search",
        "--info",
        "flask",
        "-c",
        channel.as_uri(),
        "--override-channels",
    ).assert_ok()

    parsed = SearchInfoResult.from_stdout(result)
    assert len(parsed.records) == len(packages), (
        f"Expected {len(packages)} records. Got: {parsed.records}"
    )
    records = {record.version: record for record in parsed.records}
    assert set(records) == {package.version for package in packages}, (
        f"Expected one record per controlled version. Got: {sorted(records)}"
    )
    for package in packages:
        record = records[package.version]
        archive = channel / package.metadata["subdir"] / package.filename
        parsed_url = urlparse(record.url)
        assert record.name == package.name
        assert record.build == package.metadata["build"]
        assert record.build_number == package.metadata["build_number"]
        assert record.file_name == package.filename
        archive_size = archive.stat().st_size
        assert archive_size < 1000, (
            f"Fixture archive {archive} must stay in the B unit range; got {archive_size} bytes"
        )
        assert record.size == f"{archive_size} B", (
            f"Expected size of {archive}, got {record.size!r} for {package.version}"
        )
        assert record.license == package.license
        assert record.subdir == package.metadata["subdir"]
        assert parsed_url.scheme == "file", f"Expected a file:// URL, got: {record.url!r}"
        assert not parsed_url.netloc, f"Expected a local URL, got: {record.url!r}"
        assert is_same_path(url2pathname(parsed_url.path), archive), (
            f"URL should resolve to {archive}, got: {record.url!r}"
        )
        assert record.md5 == hashlib.md5(archive.read_bytes()).hexdigest()
        assert record.dependencies == package.depends


@pytest.mark.covers(576)
def test_search_info_omits_unavailable_package_metadata(conda, tmp_path):
    """``conda search --info`` leaves omitted license, checksum, and size fields unset."""
    package = Package("flask", "1.0")
    channel = build_local_channel(tmp_path / "sparse-info-channel", [package])
    subdir = package.metadata["subdir"]
    repodata_path = channel / subdir / "repodata.json"
    repodata = json.loads(repodata_path.read_text())
    for entry in repodata["packages"].values():
        for field in ("license", "md5", "size"):
            entry.pop(field, None)
    repodata_bytes = (json.dumps(repodata, indent=2) + "\n").encode()
    repodata_path.write_bytes(repodata_bytes)
    (channel / subdir / "repodata.json.bz2").write_bytes(bz2.compress(repodata_bytes))
    result = conda(
        "search",
        "--info",
        "flask",
        "-c",
        channel.as_uri(),
        "--override-channels",
    ).assert_ok()

    parsed = SearchInfoResult.from_stdout(result)
    assert len(parsed.records) == 1, f"Expected one record. Got: {parsed.records}"
    record = parsed.records[0]
    assert record.name == package.name
    assert record.version == package.version
    assert record.build == package.metadata["build"]
    assert record.file_name == package.filename
    assert record.subdir == package.metadata["subdir"]
    assert record.license is None
    assert record.md5 is None
    assert record.size is None
    assert record.dependencies == package.depends
