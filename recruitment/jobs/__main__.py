"""Import WorkIndia jobs from Apify or a local dataset file."""

import argparse
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo
from decimal import Decimal
from getpass import getpass
import json
import os
from pathlib import Path
import sqlite3
import sys

from .catalog import connect, forget_profile, import_records, list_jobs
from ..apify import MAX_RESPONSE_BYTES, InvalidToken, SourceError, decode_dataset
from ..keychain import load_token, save_token, valid_token
from ..linkedin import normalize_profile, profile_handle
from .demo import PROFILES, demo_results
from .workflow import recommendations
from .workindia import fetch_jobs


def configured_token() -> tuple[str, str]:
    saved = load_token()
    if valid_token(saved):
        return saved, "Keychain"
    environment = os.environ.get("APIFY_TOKEN", "").strip()
    if valid_token(environment):
        return environment, "environment"
    return "", ""


def read_token(prompt: bool) -> str:
    if not prompt:
        token, _source = configured_token()
        if token:
            return token
        if not sys.stdin.isatty():
            raise ValueError("No usable Apify token. In Terminal, run python3 -m recruitment.jobs save-token.")
    try:
        token = getpass("Paste your Apify token and press Return: ").strip()
    except (EOFError, KeyboardInterrupt):
        raise ValueError("Token entry cancelled.") from None
    if not valid_token(token):
        raise ValueError("Paste only the Apify API token beginning with apify_api_.")
    return token


class ActorAccess:
    """Acquire credentials only at the first live call in a CLI invocation."""

    def __init__(self, prompt: bool):
        self.prompt = prompt
        self.token = None

    def call(self, actor, *args, **kwargs):
        if self.token is None:
            self.token = read_token(self.prompt)
        try:
            result = actor(self.token, *args, **kwargs)
        except InvalidToken:
            if self.prompt or not sys.stdin.isatty():
                raise
            # A 401 rejects authentication before an Actor can run.
            self.prompt = True
            self.token = read_token(True)
            result = actor(self.token, *args, **kwargs)

        if sys.platform == "darwin" and valid_token(self.token) and load_token() != self.token:
            try:
                save_token(self.token)
                print("Apify token saved in macOS Keychain.", file=sys.stderr)
            except (ValueError, OSError):
                print("Apify succeeded, but the token could not be saved to Keychain.", file=sys.stderr)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("workindia.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("save-token", help="save an Apify token in macOS Keychain")
    commands.add_parser("token-status", help="show which token source is configured without revealing it")
    demo = commands.add_parser("demo", help="run synthetic offline recommendations without accessing the live catalog")
    demo.add_argument("--profile", choices=("all", *PROFILES), default="all")
    live = commands.add_parser("sync", help="run the metered Apify Actor")
    live.add_argument("--city")
    live.add_argument("--keyword")
    live.add_argument("--url")
    live.add_argument("--limit", type=int, default=10)
    live.add_argument("--max-pages", type=int, default=2)
    live.add_argument("--max-charge-usd", type=Decimal, required=True)
    live.add_argument("--prompt-token", action="store_true", help="read the token from a hidden Terminal prompt")
    offline = commands.add_parser("import-json", help="import a saved Apify dataset")
    offline.add_argument("file", type=Path)
    browse = commands.add_parser("list", help="list normalized jobs from the local catalog")
    browse.add_argument("--city")
    browse.add_argument("--limit", type=int, default=20)
    recommend = commands.add_parser("recommend", help="match one authorized LinkedIn profile to imported WorkIndia jobs")
    profile_input = recommend.add_mutually_exclusive_group(required=True)
    profile_input.add_argument("--linkedin-url")
    profile_input.add_argument("--profile-json", type=Path)
    recommend.add_argument("--city")
    recommend.add_argument("--limit", type=int, default=10)
    recommend.add_argument("--max-charge-usd", type=Decimal)
    recommend.add_argument("--refresh", action="store_true", help="allow a WorkIndia API fallback if no local match is found; requires a spend cap")
    recommend.add_argument("--keyword", help="override the WorkIndia search on a local cache miss")
    recommend.add_argument("--prompt-token", action="store_true", help="read the token from a hidden Terminal prompt")
    forget = commands.add_parser("forget-profile", help="delete a cached LinkedIn profile")
    forget.add_argument("--linkedin-url", required=True)
    args = parser.parse_args()

    try:
        if args.command == "demo":
            today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
            print(json.dumps(demo_results(args.profile, today), ensure_ascii=False, indent=2))
            return 0
        if args.command == "token-status":
            _, source = configured_token()
            if source:
                print(f"Apify token configured in {source}.")
                return 0
            print("No accessible Apify token. Run python3 -m recruitment.jobs save-token.", file=sys.stderr)
            return 1
        if args.command == "save-token":
            save_token(read_token(True))
            print("Apify token saved in macOS Keychain.")
            return 0
        if args.command == "forget-profile":
            handle = profile_handle(args.linkedin_url)
            if args.db.is_file():
                with closing(connect(args.db)) as catalog:
                    if forget_profile(catalog, handle):
                        print("Cached LinkedIn profile deleted.")
                        return 0
            print("No cached LinkedIn profile for that URL.")
            return 0
        if args.command == "recommend":
            if (args.keyword or args.refresh) and args.max_charge_usd is None:
                raise ValueError("Provide --max-charge-usd to allow a WorkIndia fallback.")
            profile = None
            if args.profile_json:
                with args.profile_json.open("rb") as source:
                    profile = normalize_profile(decode_dataset(source.read(MAX_RESPONSE_BYTES + 1)))
            result = recommendations(
                args.db, city=args.city, limit=args.limit, linkedin_url=args.linkedin_url,
                profile=profile, charge=args.max_charge_usd, keyword=args.keyword,
                call_actor=ActorAccess(args.prompt_token).call,
                report=lambda message: print(message, file=sys.stderr),
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.command == "sync":
            records = ActorAccess(args.prompt_token).call(
                fetch_jobs, city=args.city, keyword=args.keyword, url=args.url,
                limit=args.limit, max_pages=args.max_pages, max_charge=args.max_charge_usd,
            )
        elif args.command == "import-json":
            with args.file.open("rb") as source:
                records = decode_dataset(source.read(MAX_RESPONSE_BYTES + 1))

        with closing(connect(args.db)) as catalog:
            result = (list_jobs(catalog, args.city, args.limit) if args.command == "list"
                      else import_records(catalog, records))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if args.command != "list" and result["received"] and result["invalid"] == result["received"] else 0
    except (SourceError, ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
