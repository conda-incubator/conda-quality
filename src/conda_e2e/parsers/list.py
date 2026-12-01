# SPDX-License-Identifier: BSD-3-Clause
"""Parsers for ``conda list`` output."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

    from conda_e2e.result import CommandResult


@dataclass(frozen=True, slots=True)
class PackageRecord:
    """One installed package reported by ``conda list`` in either output mode."""

    name: str
    version: str
    build: str = ""
    channel: str = ""
    base_url: str | None = None
    build_number: int | None = None
    build_string: str | None = None
    dist_name: str | None = None
    platform: str | None = None
    json_keys: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class PackageList:
    """The packages reported by ``conda list``."""

    records: tuple[PackageRecord, ...]
    environment: Path | None = None

    @property
    def names(self) -> tuple[str, ...]:
        """The package names, in report order."""
        return tuple(r.name for r in self.records)

    def __contains__(self, name: str) -> bool:
        """Support ``"python" in package_list``."""
        return name in self.names

    def get(self, name: str) -> PackageRecord | None:
        """Return the record for ``name``, or ``None`` if not installed."""
        return next((r for r in self.records if r.name == name), None)

    def __iter__(self) -> Iterator[PackageRecord]:
        """Iterate over the package records."""
        return iter(self.records)

    def __len__(self) -> int:
        """Return the number of packages."""
        return len(self.records)

    @classmethod
    def from_json(cls, result: CommandResult) -> PackageList:
        """Build from ``conda list --json`` output.

        ``channel`` is the channel name; the channel URL is ``base_url``. The other
        structured-only fields come from their JSON keys.
        """
        return cls(
            tuple(
                PackageRecord(
                    name=rec["name"],
                    version=rec["version"],
                    build=rec.get("build_string") or rec.get("build") or "",
                    channel=rec.get("channel", ""),
                    base_url=rec.get("base_url"),
                    build_number=rec.get("build_number"),
                    build_string=rec.get("build_string"),
                    dist_name=rec.get("dist_name"),
                    platform=rec.get("platform"),
                    json_keys=frozenset(rec),
                )
                for rec in result.json()
            )
        )

    @classmethod
    def from_stdout(cls, result: CommandResult) -> PackageList:
        """Build from the default (human) ``conda list`` output.

        The leading ``# packages in environment at <prefix>:`` header supplies
        ``environment``. Each other non-comment line is
        ``Name  Version  Build  [Channel]`` split on whitespace; ``channel`` is that
        printed column, which conda renders as a URL or a name. The structured-only
        fields (``base_url``, ``build_number``, ``build_string``, ``dist_name``,
        ``platform``, ``json_keys``) stay empty because plain output omits them.
        """
        header = "# packages in environment at "
        environments = [
            Path(line.removeprefix(header).removesuffix(":"))
            for line in result.stdout.splitlines()
            if line.startswith(header)
        ]
        if len(environments) != 1:
            raise ValueError(f"Expected one environment header, got: {environments}")
        records = []
        for line in result.stdout.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            parts = stripped.split()
            records.append(
                PackageRecord(
                    name=parts[0],
                    version=parts[1] if len(parts) > 1 else "",
                    build=parts[2] if len(parts) > 2 else "",
                    channel=parts[3] if len(parts) > 3 else "",
                )
            )
        return cls(tuple(records), environments[0])
