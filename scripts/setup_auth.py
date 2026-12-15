"""Interactive & CLI helper to configure PAR_API_TOKEN / PAR_READONLY_TOKEN in .env."""
from __future__ import annotations

import argparse
import getpass
from pathlib import Path
import secrets
import shutil
from typing import Dict, List, Optional


def _parse_env_lines(lines: List[str]) -> Dict[str, str]:
    values: Dict[str, str] = {}
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip().strip('"').strip("'")
    return values


def _upsert_env_keys(env_path: Path, updates: Dict[str, str]) -> None:
    if not env_path.exists():
        example = env_path.parent / ".env.example"
        if example.exists():
            shutil.copy2(example, env_path)
        else:
            env_path.write_text("", encoding="utf-8")

    lines = env_path.read_text(encoding="utf-8").splitlines()
    remaining = dict(updates)
    new_lines: List[str] = []

    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                new_lines.append(f"{key}={remaining.pop(key)}")
                continue
        new_lines.append(line)

    for key, val in remaining.items():
        new_lines.append(f"{key}={val}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def _mask(val: Optional[str]) -> str:
    if not val:
        return "(unset — open mode)"
    if len(val) <= 8:
        return "*" * len(val)
    return f"{val[:4]}...{val[-4:]} (len={len(val)})"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Configure Personal Agent authentication tokens in .env"
    )
    parser.add_argument("--env-file", default=".env", help="Path to .env file (default: .env)")
    parser.add_argument("--status", action="store_true", help="Show masked auth status and exit")
    parser.add_argument("--generate", action="store_true", help="Generate a random PAR_API_TOKEN")
    parser.add_argument("--token", default=None, help="Set PAR_API_TOKEN explicitly")
    parser.add_argument("--readonly-token", default=None, help="Set PAR_READONLY_TOKEN explicitly")
    parser.add_argument("--generate-readonly", action="store_true", help="Generate random PAR_READONLY_TOKEN")
    parser.add_argument("--disable", action="store_true", help="Clear tokens (return to open dev mode)")
    args = parser.parse_args()

    env_path = Path(args.env_file)
    current = _parse_env_lines(env_path.read_text(encoding="utf-8").splitlines()) if env_path.exists() else {}

    if args.status:
        print(f"File: {env_path}")
        print(f"PAR_API_TOKEN:      {_mask(current.get('PAR_API_TOKEN'))}")
        print(f"PAR_READONLY_TOKEN: {_mask(current.get('PAR_READONLY_TOKEN'))}")
        return 0

    updates: Dict[str, str] = {}
    generated_admin: Optional[str] = None
    generated_ro: Optional[str] = None

    if args.disable:
        updates["PAR_API_TOKEN"] = ""
        updates["PAR_READONLY_TOKEN"] = ""
    elif args.generate or args.token is not None or args.generate_readonly or args.readonly_token is not None:
        if args.generate:
            generated_admin = secrets.token_urlsafe(32)
            updates["PAR_API_TOKEN"] = generated_admin
        elif args.token is not None:
            updates["PAR_API_TOKEN"] = args.token.strip()

        if args.generate_readonly:
            generated_ro = secrets.token_urlsafe(24)
            updates["PAR_READONLY_TOKEN"] = generated_ro
        elif args.readonly_token is not None:
            updates["PAR_READONLY_TOKEN"] = args.readonly_token.strip()
    else:
        print("=== Personal Agent Auth Setup ===")
        print(f"Target file: {env_path}")
        print(f"Current PAR_API_TOKEN: {_mask(current.get('PAR_API_TOKEN'))}")
        print("1) Generate strong random token (Recommended)")
        print("2) Enter custom passcode / token")
        print("3) Disable auth (open local dev mode)")
        choice = input("Select [1/2/3] (default 1): ").strip() or "1"
        if choice == "1":
            generated_admin = secrets.token_urlsafe(32)
            updates["PAR_API_TOKEN"] = generated_admin
        elif choice == "2":
            entered = getpass.getpass("Enter PAR_API_TOKEN: ").strip()
            if not entered:
                print("Aborted: empty token.")
                return 1
            updates["PAR_API_TOKEN"] = entered
        elif choice == "3":
            updates["PAR_API_TOKEN"] = ""
            updates["PAR_READONLY_TOKEN"] = ""
        else:
            print("Invalid choice.")
            return 1

    _upsert_env_keys(env_path, updates)
    print(f"\nUpdated {env_path}.")
    if generated_admin:
        print(f"Generated PAR_API_TOKEN={generated_admin}")
    if generated_ro:
        print(f"Generated PAR_READONLY_TOKEN={generated_ro}")
    print("\nNext steps:")
    print("  - Restart local server (./run.ps1 or uvicorn)")
    print("  - If deploying to dice-lab, set the same PAR_API_TOKEN in /home/ubuntu/personal-agent/.env and restart personal-agent.service")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
