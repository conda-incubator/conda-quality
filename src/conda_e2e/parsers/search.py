# SPDX-License-Identifier: BSD-3-Clause
"""Parsers for ``conda search`` output."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from conda_e2e.result import CommandResult


def _table_rows(result: CommandResult, columns: tuple[str, ...]) -> list[list[str]]:
    """Read rows below a search table header, retaining spaces in the final location."""
    lines = result.stdout.splitlines()
    header = next(
        (index for index, line in enumerate(lines) if line.split() == ["#", *columns]),
        None,
    )
    if header is None:
        raise ValueError(f"Missing conda search table header: {' '.join(columns)}")
    rows = []
    for line in lines[header + 1 :]:
        if not line.strip():
            continue
        fields = line.rstrip().split(maxsplit=len(columns) - 1)
        if len(fields) != len(columns):
            raise ValueError(f"Malformed conda search row: {line!r}")
        rows.append(fields)
    return rows


@dataclass(frozen=True, slots=True)
class SearchRecord:
    """One package record returned by ``conda search``."""

    name: str
    version: str
    build: str
    channel: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SearchRecord:
        """Build from one JSON package record."""
        return cls(
            name=data["name"], version=data["version"], build=data["build"], channel=data["channel"]
        )


@dataclass(frozen=True, slots=True)
class SearchResult:
    """Package records grouped by name from ``conda search``."""

    packages: dict[str, tuple[SearchRecord, ...]]

    def get(self, name: str) -> tuple[SearchRecord, ...]:
        """Return records for ``name``, or an empty tuple when absent."""
        return self.packages.get(name, ())

    @classmethod
    def from_stdout(cls, result: CommandResult) -> SearchResult:
        """Build from the plain ``Name Version Build Channel`` table."""
        packages: dict[str, list[SearchRecord]] = {}
        for name, version, build, channel in _table_rows(
            result, ("Name", "Version", "Build", "Channel")
        ):
            packages.setdefault(name, []).append(SearchRecord(name, version, build, channel))
        return cls({name: tuple(records) for name, records in packages.items()})

    @classmethod
    def from_json(cls, result: CommandResult) -> SearchResult:
        """Build from ``conda search --json`` output."""
        return cls(
            packages={
                name: tuple(SearchRecord.from_dict(record) for record in records)
                for name, records in result.json().items()
            }
        )


@dataclass(frozen=True, slots=True)
class SearchInfoRecord:
    """One detailed package record reported by ``conda search --info``."""

    name: str
    version: str
    build: str
    build_number: int
    file_name: str
    size: str | None
    license: str | None
    subdir: str
    url: str
    md5: str | None
    dependencies: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SearchInfoResult:
    """Detailed package records listed in order by ``conda search --info``."""

    records: tuple[SearchInfoRecord, ...]

    @classmethod
    def from_stdout(cls, result: CommandResult) -> SearchInfoResult:
        """Build from the block printed for each ``--info`` record."""
        lines = result.stdout.splitlines()
        starts = [index for index in range(len(lines) - 1) if _is_info_record_header(lines, index)]
        if not starts:
            raise ValueError("Missing conda search --info record header")
        records = []
        for position, start in enumerate(starts):
            end = starts[position + 1] if position + 1 < len(starts) else len(lines)
            records.append(_parse_info_record(lines[start], lines[start + 2 : end]))
        return cls(tuple(records))


def _is_info_record_header(lines: list[str], index: int) -> bool:
    """Return whether the line at ``index`` starts an ``--info`` record block."""
    header = lines[index]
    underline = lines[index + 1]
    return len(header.split()) == 3 and len(underline) == len(header) and set(underline) == {"-"}


def _parse_info_record(header: str, body_lines: list[str]) -> SearchInfoRecord:
    """Parse a record body below its ``name version build`` header and underline."""
    fields: dict[str, list[str]] = {}
    current_key: str | None = None
    for line in body_lines:
        if not line.strip():
            continue
        separator = line.find(": ")
        if separator >= 0:
            key = line[:separator].strip()
            value = line[separator + 2 :].strip()
            if not key:
                raise ValueError(f"Missing key in conda search --info line: {line!r}")
            if key in fields:
                raise ValueError(f"Duplicate key {key!r} in conda search --info record")
            current_key = key
            fields[key] = [value] if value else []
            continue
        if current_key is None:
            raise ValueError(f"Continuation line before any key: {line!r}")
        fields[current_key].append(line.strip().removeprefix("- "))

    def maybe_one(key: str) -> str | None:
        values = fields.get(key)
        if values is None:
            return None
        if len(values) != 1:
            raise ValueError(
                f"Expected one {key!r} value in conda search --info record, got {values!r}"
            )
        return values[0]

    def one(key: str) -> str:
        value = maybe_one(key)
        if value is None:
            raise ValueError(f"Missing {key!r} in conda search --info record")
        return value

    dependencies = fields.get("dependencies")
    if not dependencies:
        raise ValueError("Missing dependencies in conda search --info record")
    record = SearchInfoRecord(
        name=one("name"),
        version=one("version"),
        build=one("build"),
        build_number=int(one("build number")),
        file_name=one("file name"),
        size=maybe_one("size"),
        license=maybe_one("license"),
        subdir=one("subdir"),
        url=one("url"),
        md5=maybe_one("md5"),
        dependencies=() if dependencies == ["[]"] else tuple(dependencies),
    )
    header_name, header_version, header_build = header.split()
    if (record.name, record.version, record.build) != (
        header_name,
        header_version,
        header_build,
    ):
        raise ValueError(
            f"Record header {header!r} does not match fields "
            f"{record.name!r} {record.version!r} {record.build!r}"
        )
    return record


@dataclass(frozen=True, slots=True)
class SearchEnvironment:
    """An installed environment and matching package records from ``--envs``."""

    location: Path
    packages: tuple[SearchRecord, ...]


@dataclass(frozen=True, slots=True)
class SearchEnvironmentsResult:
    """Environments containing a package from ``conda search --envs``."""

    environments: tuple[SearchEnvironment, ...]

    @classmethod
    def from_stdout(cls, result: CommandResult) -> SearchEnvironmentsResult:
        """Group plain search records by their complete ``Location`` column."""
        environments: dict[Path, list[SearchRecord]] = {}
        for name, version, build, channel, location in _table_rows(
            result, ("Name", "Version", "Build", "Channel", "Location")
        ):
            environments.setdefault(Path(location), []).append(
                SearchRecord(name, version, build, channel)
            )
        return cls(
            tuple(
                SearchEnvironment(location, tuple(records))
                for location, records in environments.items()
            )
        )
