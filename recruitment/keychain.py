"""Store one local Apify credential in the macOS login Keychain."""

import getpass
import re
import subprocess
import sys

SERVICE = "recruitment-intelligence-platform.apify"
SECURITY = "/usr/bin/security"


def valid_token(token: str) -> bool:
    return re.fullmatch(r"apify_api_[A-Za-z0-9]+", token) is not None


def load_token() -> str:
    if sys.platform != "darwin":
        return ""
    result = subprocess.run(
        [SECURITY, "find-generic-password", "-a", getpass.getuser(), "-s", SERVICE, "-w"],
        capture_output=True, text=True, check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def save_token(token: str) -> None:
    if sys.platform != "darwin":
        raise ValueError("Keychain storage requires macOS.")
    if not valid_token(token):
        raise ValueError("Enter an Apify API token beginning with apify_api_.")
    # security's interactive mode reads the command from stdin. Its output is
    # captured so the token stays out of process arguments and terminal output.
    account = getpass.getuser()
    escaped_account = account.replace("\\", "\\\\").replace('"', '\\"')
    command = f'add-generic-password -U -a "{escaped_account}" -s {SERVICE} -w {token}\n'
    result = subprocess.run(
        [SECURITY, "-i"], input=command, capture_output=True, text=True, check=False,
    )
    if result.returncode != 0 or load_token() != token:
        raise ValueError("Could not save the token in the macOS Keychain.")
