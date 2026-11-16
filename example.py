"""Download MIDC BMS data, build a TJ workflow, and execute it.

Place this file beside the project's main.py and use the project's existing
Python environment and .env settings.
"""

import subprocess
import sys

from agents import Irradpy2Agent


def main():
    agent = Irradpy2Agent()

    task = (
        "Download MIDC BMS data for 15 Jan 2025. "
        "Run TJ and plot."
    )

    result = agent.run_text(task)
    if result.get("status") != "success":
        raise RuntimeError(result.get("message") or "Workflow generation failed.")

    code_path = result.get("code_path")
    if not code_path:
        raise RuntimeError("The agent did not return an analysis script.")

    print(result.get("message", ""), flush=True)
    subprocess.run([sys.executable, code_path], check=True)


if __name__ == "__main__":
    main()
