#!/usr/bin/env python3
"""Create an isolated CI environment without production credentials."""
from pathlib import Path
import argparse
import secrets

ROOT = Path(__file__).resolve().parents[1]


def create(destination: Path, template: Path = ROOT / ".env.example") -> None:
    """Write a private CI file with a random API key and empty HF token."""
    values = {
        "AI_API_KEY": "sk-ci-" + secrets.token_hex(24),
        "HF_TOKEN": "",
        "VIDEO_GID": "44",
        "RENDER_GID": "109",
        "MODEL_DIR": str(destination.parent.resolve() / "models"),
    }
    lines = []
    for line in template.read_text().splitlines():
        key = line.split("=", 1)[0]
        lines.append(f"{key}={values[key]}" if key in values else line)
    destination.write_text("\n".join(lines) + "\n")
    destination.chmod(0o600)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / ".env")
    args = parser.parse_args()
    create(args.output)
    print("Created isolated CI environment. Credentials are not displayed.")


if __name__ == "__main__":
    main()
