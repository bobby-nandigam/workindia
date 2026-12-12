# Recruitment Intelligence Platform

A local Python app that suggests WorkIndia jobs using LinkedIn role history and a preferred city. It checks SQLite first, explains the matches it finds, and can fetch missing data through Apify. The local UI and tests require Python 3.11+ and use only the standard library.

## Open the browser UI

Run this **one command** from any directory in macOS Terminal. It starts the Python backend and serves the browser UI from the same process.

```sh
"$HOME/Desktop/Recruitment Intelligence Platform/Start Job Finder.command"
```

The launcher opens the browser automatically. It uses port 8765 or the next available port through 8774 and prints the actual URL. Leave Terminal open while using the app. In Finder you can also double-click [Start Job Finder.command](Start%20Job%20Finder.command). Paste a LinkedIn profile URL, enter a city such as **Hyderabad**, and click **Find suggested jobs** below the inputs on the left. Results appear on the right on desktop and below the form on phones. Results show the listing, WorkIndia job ID, eligibility, and a count of matched criteria among the checks with evidence. For example, a matching role and city show **2 of 2 checked criteria matched**. If there are no suitable matches, the page shows available cached listings for the city without compatibility scores. Click **Try the offline demo** to see fictional software jobs without an account, token, or internet connection. Press **Ctrl+C** in Terminal to stop the server.

## Enable live lookup

If your token is already saved in Keychain, skip this step. Otherwise, save it once in a regular macOS Terminal. Paste the token at the hidden prompt, then confirm it is configured.

```sh
python3 -m recruitment.jobs save-token
python3 -m recruitment.jobs token-status
```

The browser enables **Fetch from Apify if the cache has no suitable match** by default. The browser never receives your token. The app fetches the authorized LinkedIn profile only on a profile cache miss. It searches WorkIndia only when local listings yield no match. For a cache miss, the app derives up to two search terms from the profile’s role families. Enter an optional target role to override those live search terms. Live lookup allows up to **$0.10 for LinkedIn and $0.10 total for WorkIndia** per submission. Uncheck it for a cache-only search.

The app stores normalized role titles and dates and imported jobs in `workindia.sqlite3`. The synthetic demo uses a separate in-memory catalog. A profile stays cached until you remove it with the `forget-profile` command. [Live sources, CLI examples, and cache management](docs/live-sources.md).

## Run tests and CLI examples

```sh
python3 -m unittest discover -s tests -v
python3 -m recruitment.jobs demo --profile all
python3 -m recruitment.jobs list --city Hyderabad
python3 -m recruitment
```

The last command demonstrates the separate profile-readiness score using synthetic evidence. To test the planned PostgreSQL persistence layer, install PostgreSQL 16+ and its matching pgvector 0.8+ build, then run this from a regular Terminal:

```sh
python3 scripts/check_db.py --benchmark 10000
```

The database runner uses a disposable instance and prints a query plan and timings. [Verification record](docs/verification.md).

## Current scope

The browser UI is a local prototype backed by SQLite. Matching uses role aliases, documented experience and city fit. Listings can remain potential matches when mandatory requirements are unclear. The PostgreSQL production schema and API contracts are available for subsequent implementation. [Architecture](docs/architecture.md) · [API contracts](docs/api.md) · [PostgreSQL migration](db/migrations/001_foundation.sql)
