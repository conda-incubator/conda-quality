# SPDX-License-Identifier: BSD-3-Clause
"""Prepare the disposable CI conda installation with the canary rattler solver."""

from __future__ import annotations

import logging
import os

from packaging.version import Version

from conda_e2e.runner import CliRunner
from conda_e2e.update import CANARY_DEV_CHANNEL, update_base_conda
from conda_e2e.utils import env_without_conda_vars

# Temporary: remove this setup once CI gets the fixed rattler solver normally.
MIN_RATTLER_SOLVER_VERSION = "26.11.0.28+g707b4b3"
logger = logging.getLogger(__name__)


def main() -> None:
    """Update conda and install the canary solver into the CI base environment."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("Canary solver setup is restricted to GitHub Actions")

    runner = CliRunner(
        executable=os.environ.get("CONDA_E2E_CONDA", "conda"),
        environ={
            **env_without_conda_vars(),
            "CONDA_ALWAYS_YES": "yes",
            "CONDA_PLUGINS_AUTO_ACCEPT_TOS": "yes",
        },
    )
    version = os.environ.get("CONDA_VERSION") or "latest"
    channel = os.environ.get("CONDA_CHANNEL") or CANARY_DEV_CHANNEL
    update_base_conda(runner, version, channel)

    conda_before = runner("--version").assert_ok().stdout.strip()
    python_before = runner("run", "-n", "base", "python", "--version").assert_ok().stdout.strip()
    runner(
        "install",
        "-n",
        "base",
        "-c",
        CANARY_DEV_CHANNEL,
        "-c",
        "conda-forge",
        "--override-channels",
        f"{CANARY_DEV_CHANNEL}::conda-rattler-solver >={MIN_RATTLER_SOLVER_VERSION}",
    ).assert_ok()
    conda_after = runner("--version").assert_ok().stdout.strip()
    python_after = runner("run", "-n", "base", "python", "--version").assert_ok().stdout.strip()
    if conda_before != conda_after or python_before != python_after:
        raise RuntimeError(
            "Canary solver installation changed conda or Python: "
            f"{conda_before} -> {conda_after}; {python_before} -> {python_after}"
        )
    result = runner("list", "-n", "base", "--no-pip", "--json", "rattler")
    packages = {package["name"]: package for package in result.assert_ok().json()}
    for name, package in packages.items():
        logger.info("%s %s %s", name, package.get("version"), package.get("build_string"))
    solver = packages.get("conda-rattler-solver", {})
    solver_version = solver.get("version")
    if (
        solver_version is None
        or Version(solver_version) < Version(MIN_RATTLER_SOLVER_VERSION)
        or solver.get("channel") != CANARY_DEV_CHANNEL
    ):
        raise RuntimeError(
            f"Expected conda-rattler-solver >={MIN_RATTLER_SOLVER_VERSION} "
            f"from {CANARY_DEV_CHANNEL}"
        )
    logger.info("Verified solver channel: %s", CANARY_DEV_CHANNEL)
    if "py-rattler" not in packages:
        raise RuntimeError("Expected py-rattler to be installed")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    logger.setLevel(logging.INFO)
    main()
