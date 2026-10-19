"""Main natural-language interface for irradpy2_agent."""

from __future__ import annotations

import argparse

from agents import Irradpy2Agent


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


def main() -> int:
    """Run one request or start an interactive natural-language session."""
    parser = argparse.ArgumentParser(description="Natural-language interface for irradpy2_agent.")
    parser.add_argument("--text", help="Run one natural-language request and exit.")
    parser.add_argument("--show-code", action="store_true", help="Print generated application code.")
    args = parser.parse_args()

    agent = Irradpy2Agent()

    if args.text:
        result = agent.run_text(args.text)
        print_result(result, show_code=args.show_code)
        return 0 if result["status"] == "success" else 1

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

        result = agent.run_text(text)
        print_result(result, show_code=args.show_code)
        print()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())