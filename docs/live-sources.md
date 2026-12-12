# WorkIndia and LinkedIn integration

The CLI calls two Apify Actors with a fixed HTTPS endpoint, bearer token from the local environment, bounded responses, and a per-run charge cap. It does not retry timed-out or failed metered runs. An authentication rejection (HTTP 401) may prompt for a replacement token once in Terminal. If a request times out, check its state in Apify before starting another run.

- [WorkIndia Jobs Scraper](https://apify.com/shahidirfan/workindia-jobs-scraper)
- [HarvestAPI LinkedIn profile input schema](https://apify.com/harvestapi/linkedin-profile-scraper/input-schema)
- [Apify synchronous dataset endpoint](https://docs.apify.com/api/v2/actor-run-sync-get-dataset-items-post)

## Offline test

```sh
cd "$HOME/Desktop/Recruitment Intelligence Platform"
python3 -m unittest discover -s tests -v
python3 -m recruitment.jobs --db workindia-demo.sqlite3 import-json tests/fixtures/workindia.synthetic.json
python3 -m recruitment.jobs --db workindia-demo.sqlite3 recommend --profile-json tests/fixtures/linkedin.synthetic.json --city Hyderabad
```

The fixture produces a Delivery Executive suggestion and skips the unrelated Warehouse Associate. The reported qualification requires confirmation. Keep the fixture database separate from the live one.

## Live test

A live request opens a hidden prompt in regular macOS Terminal if there is no usable credential. After a successful request, it saves the accepted token in Keychain. Use `--prompt-token` to enter a replacement explicitly. Paste the token when prompted and press Return. Terminal keeps the token hidden. The CLI also accepts an existing exported `APIFY_TOKEN` when you omit `--prompt-token` and Keychain has no usable token.

```sh
python3 -m recruitment.jobs sync --city Hyderabad --keyword delivery --limit 10 --max-charge-usd 0.10 --prompt-token
python3 -m recruitment.jobs list --city Hyderabad
python3 -m recruitment.jobs recommend --linkedin-url 'https://www.linkedin.com/in/YOUR-PROFILE/' --city Hyderabad --max-charge-usd 0.10 --prompt-token
```

Matching uses at most 1,000 recent local listings for the selected city. It compares past titles and normalized role aliases, role-specific documented months and the explicitly selected city. Inexact experience requirements remain unknown. Known expired jobs are skipped and unknown expiry is flagged. Suggestions remain potential matches until listing validity and requirements can be confirmed. The score describes observed signals and can be high despite low evidence coverage.

Only professional experience title and date fields from the requested profile are used by the scorer. The LinkedIn request disables email enrichment. SQLite caches the profile handle, role titles and role dates; it discards the original response. The WorkIndia catalog keeps an allowlist of listing fields and uses a unique source ID and collection timestamp to avoid duplicate rows and stale writes. Source URL is the upstream search or listing URL, which may be a feed rather than a detail page. SQLite is for local ingestion and validation. The PostgreSQL migration remains the production schema. A Workday job feed requires the target employer careers site or authorized feed and is not part of these two Actors.

## Save the token once

```sh
python3 -m recruitment.jobs save-token
```

On macOS this saves the token to Keychain. Later runs prefer the saved credential and fall back to `APIFY_TOKEN`. Run `python3 -m recruitment.jobs token-status` to check the active source without printing the token. The token is kept outside project files and source code.

## Cache-first recommendation

```sh
python3 -m recruitment.jobs recommend --linkedin-url 'https://www.linkedin.com/in/YOUR-PROFILE/' --city Hyderabad --max-charge-usd 0.10
```

On a profile cache miss, the first authorized run fetches LinkedIn and saves only the normalized role history. Each run ranks local listings before calling WorkIndia. If there is no match and a spend cap is supplied, it searches using the latest documented role, imports the returned records and ranks the local catalog again. When a supported role family still yields no match, the CLI tries one broader keyword and shares the WorkIndia spend cap across the two searches. `--keyword "backend developer"` overrides the search only on a miss. Use `--refresh` for compatibility with older invocations; it no longer forces a network fetch when matches exist. The LinkedIn import and WorkIndia fallback each have a separate cap, so both together can charge up to $0.20 with a $0.10 cap.

Omit the cap to use the cache exclusively. A profile must already be cached or supplied through `--profile-json`. Delete an individual profile with `python3 -m recruitment.jobs forget-profile --linkedin-url 'https://www.linkedin.com/in/YOUR-PROFILE/'`. The next authorized lookup can then fetch an updated profile.

## Offline fallback demo

If either API is unavailable or returns no suitable jobs, you can test the recommendation flow using synthetic data:

```sh
python3 -m recruitment.jobs demo --profile software
python3 -m recruitment.jobs demo --profile all
```

The demo includes software, delivery and warehouse profiles and four labeled sample listings. It uses an in-memory catalog and never reads or writes the live database. Demo results are marked `synthetic_demo` and represent fictional listings.
