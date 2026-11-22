"""Main natural-language interface for irradpy2_agent."""

from __future__ import annotations

import argparse
import subprocess
import sys

from agents import Irradpy2Agent
from core.exceptions import LLMConfigurationError


def print_result(result: dict, show_code: bool = False) -> None:
    """Print one workflow result."""
    print(result.get("message", ""))

    for key in ("clear_sky", "csd", "forecast", "separation"):
        application = result.get(key) or {}
        required = application.get("required_downloads") or {}

        if required:
            print("Additional data are required:")
            for source, variables in required.items():
                print(f"  {source}: {', '.join(variables)}")

    csd = result.get("csd") or {}
    required_clear = csd.get("required_clear_sky") or []

    if required_clear:
        print(f"A clear-sky reference is required for: {', '.join(required_clear)}")

    if show_code:
        code = result.get("code")
        if code:
            print()
            print(code)


def run_request(
    agent: Irradpy2Agent, text: str, *, show_code: bool = False, generate_only: bool = False
) -> int:
    """Process one request and run its generated analysis script by default."""
    result = agent.run_text(text)
    print_result(result, show_code=show_code)
    if result["status"] != "success":
        return 1

    code_path = result.get("code_path")
    if generate_only or not code_path:
        return 0

    print(f"Running workflow: {code_path}", flush=True)
    try:
        subprocess.run([sys.executable, code_path], check=True)
    except subprocess.CalledProcessError as exc:
        print(f"Workflow execution failed (exit code {exc.returncode}).", file=sys.stderr)
        return max(1, exc.returncode)
    except OSError as exc:
        print(f"Could not start the workflow: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nWorkflow execution interrupted.", file=sys.stderr)
        return 130
    return 0


def main() -> int:
    """Run one request or start an interactive natural-language session."""
    parser = argparse.ArgumentParser(description="Natural-language interface for irradpy2_agent.")
    parser.add_argument("--text", help="Run one natural-language request and exit.")
    parser.add_argument("--show-code", action="store_true", help="Print generated application code.")
    parser.add_argument("--generate-only", action="store_true", help="Save analysis scripts without running them.")
    args = parser.parse_args()

    try:
        agent = Irradpy2Agent()
    except LLMConfigurationError as exc:
        print(exc, file=sys.stderr)
        return 1

    options = {"show_code": args.show_code, "generate_only": args.generate_only}

    if args.text:
        return run_request(agent, args.text, **options)

    print("irradpy2_agent")
    print("Type exit or quit to stop.")
    print()

    while True:
        try:
            text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not text:
            continue

        if text.lower() in {"exit", "quit"}:
            break

        run_request(agent, text, **options)
        print()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())