"""Generate a salted PBKDF2-SHA256 hash for the Better Bets app passcode.

Run: python scripts/hash_app_pin.py
Copy the printed value into Streamlit secrets as APP_PIN_HASH, then remove
APP_PIN. Do not commit the generated hash or your passcode to the repository.
"""
from __future__ import annotations

import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ui_auth  # noqa: E402


def main():
    first = getpass.getpass("New Better Bets passcode: ")
    second = getpass.getpass("Confirm passcode: ")
    if first != second:
        raise SystemExit("Passcodes did not match.")
    try:
        encoded = ui_auth.make_pin_hash(first)
    except ValueError as exc:
        raise SystemExit(str(exc))
    print("\nSet this in Streamlit secrets as APP_PIN_HASH:\n")
    print(encoded)
    print("\nAfter confirming it works, remove APP_PIN. Keep the generated value private.")


if __name__ == "__main__":
    main()
