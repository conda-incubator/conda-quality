# SPDX-License-Identifier: BSD-3-Clause
"""Prepare the disposable CI conda installation with the canary rattler solver."""

from __future__ import annotations

import os

from conda_e2e.runner import CliRunner
from conda_e2e.update import CANARY_DEV_CHANNEL, update_base_conda
from conda_e2e.utils import env_without_conda_vars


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
        f"{CANARY_DEV_CHANNEL}::conda-rattler-solver",
    ).assert_ok()
    conda_after = runner("--version").assert_ok().stdout.strip()
    python_after = runner("run", "-n", "base", "python", "--version").assert_ok().stdout.strip()
    if conda_before != conda_after or python_before != python_after:
        raise RuntimeError(
            "Canary solver installation changed conda or Python: "
            f"{conda_before} -> {conda_after}; {python_before} -> {python_after}"
        )
    result = runner("list", "-n", "base", "--show-channel-urls", "conda-rattler-solver")
    print(result.assert_ok().stdout)


if __name__ == "__main__":
    main()
