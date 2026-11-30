"""Model key in the OS keyring (DEP-05). Service ``telcontar``, key ``llm_api_key``.

``python keystore.py set`` stores a key (prompted, never echoed); ``check`` says whether one is
present without printing it; ``delete`` removes it. (Not named ``secrets.py``: stdlib module.)

Warning: telcontar 1.x stores its key in this same entry. ``set`` and ``delete`` therefore refuse
to touch an existing key without ``--force``.
"""

import argparse
import getpass
from pathlib import Path

import keyring

SERVICE = "telcontar"
KEY = "llm_api_key"


def get_api_key() -> str:
    """Return the stored key. Fail closed: the OpenAI SDK would else fall back to the env."""
    value = keyring.get_password(SERVICE, KEY)
    if not value:
        raise LookupError(f"no key in the keyring (service {SERVICE!r}, key {KEY!r})")
    return value


def set_api_key(value: str) -> None:
    keyring.set_password(SERVICE, KEY, value)


def delete_api_key() -> None:
    keyring.delete_password(SERVICE, KEY)


def use_temp_backend(data_home: Path) -> None:
    """Tests only: a plaintext file backend under a throwaway folder."""
    from keyrings.alt.file import PlaintextKeyring

    backend = PlaintextKeyring()
    # Set the file itself: on Windows the default is in the user profile whatever XDG_DATA_HOME says.
    backend.file_path = str(data_home / "python_keyring" / backend.filename)
    keyring.set_keyring(backend)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["set", "check", "delete"])
    parser.add_argument("--force", action="store_true", help="replace or delete an existing key")
    args = parser.parse_args()
    action = args.action
    backend = type(keyring.get_keyring())
    print(f"backend: {backend.__module__}.{backend.__qualname__}")
    present = bool(keyring.get_password(SERVICE, KEY))
    if action == "check":
        print("present" if present else "absent")
    elif present and not args.force:
        raise SystemExit("a key is already stored (maybe by telcontar 1.x); use --force")
    elif action == "set":
        set_api_key(getpass.getpass("API key: "))
        print("stored")
    elif present:
        delete_api_key()
        print("deleted")
    else:
        print("absent")


if __name__ == "__main__":
    main()
