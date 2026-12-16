"""Create or validate the local setup access point password."""
import os
from pathlib import Path
from secrets import choice

from settings import AP_SECRETS


def generate_passphrase():
    wordlist = Path(__file__).with_name("eff-wordlist.txt")
    words = [line for line in wordlist.read_text(encoding="ascii").splitlines()
             if line and not line.startswith("#")]
    # Space separators keep the hyphens inside words unambiguous.
    return " ".join(choice(words) for _ in range(6))


def main():
    path = Path(__file__).with_name(AP_SECRETS)
    if not path.exists():
        passphrase = generate_passphrase()
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(passphrase + "\n")

    try:
        password = path.read_text(encoding="utf-8").rstrip("\r\n")
    except UnicodeError:
        raise SystemExit(f"{path.name} must be a UTF-8 text file.") from None
    if not 8 <= len(password) <= 63 or any(not 32 <= ord(char) <= 126 for char in password):
        raise SystemExit(f"{path.name} must contain an AP password of 8–63 printable ASCII characters.")


if __name__ == "__main__":
    main()
