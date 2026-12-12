"""Run the local WorkIndia job suggestions interface."""

import argparse
from contextlib import closing
from datetime import date
from decimal import Decimal
import errno
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
import logging
import os
from pathlib import Path
from secrets import compare_digest, token_hex
import sqlite3
import webbrowser
from urllib.parse import parse_qs

from ..apify import SourceError
from ..jobs.catalog import connect, list_jobs
from ..jobs.demo import demo_results
from ..jobs.suggestions import browse_listings
from ..jobs.workindia import workindia_url
from ..jobs.workflow import recommendations
from ..keychain import load_token, valid_token

BASE = Path(__file__).resolve().parent


def job_card(job, *, match=None, demo=False):
    facts = " · ".join(
        str(job[field]) for field in ("company", "city", "salary_text") if job.get(field)
    )
    job_id = job["id"].removeprefix("workindia:")
    label = "Sample job ID" if demo else "WorkIndia job ID"
    link = ""
    if job.get("source_url"):
        try:
            source = workindia_url(job["source_url"])
            link = f'<a href="{escape(source, quote=True)}" target="_blank" rel="noopener noreferrer">Open WorkIndia source</a>'
        except ValueError:
            pass
    explanation = ""
    if match is not None:
        eligibility = match["eligibility"].value.replace("_", " ").capitalize()
        checks = []
        for item in match["score"]["breakdown"]:
            evidence = item["evidence"]
            if evidence is None:
                continue
            label_text = item["dimension"].replace("_", " ").capitalize()
            value = evidence["value"]
            outcome = "Matches" if value >= 0.75 else "Partial fit" if value > 0 else "Does not match"
            checks.append((value >= 0.75, f'{label_text} — {outcome}. {evidence["source"]}'))
        for gate in match["mandatory_checks"]:
            if gate["status"].value == "unknown":
                continue
            met = gate["status"].value == "pass"
            outcome = "Matches" if met else "Does not match"
            checks.append((met, f'{gate["requirement"]["label"]} — {outcome}'))

        summary = eligibility
        if checks:
            matched = sum(met for met, _ in checks)
            summary = f"{matched} of {len(checks)} checked criteria matched · {eligibility}"
            details = "".join(f"<li>{escape(reason)}</li>" for _, reason in checks)
            explanation = f'<details><summary>Checked criteria</summary><ul>{details}</ul></details>'
        explanation = f'<p class="score">{escape(summary)}</p>{explanation}'
    return (
        f'<article><h3>{escape(job["title"])}</h3>'
        f'<p class="job-id">{label} <code>{escape(job_id)}</code></p><p>{escape(facts)}</p>'
        f'{explanation}{link}</article>'
    )


def render(template, *, csrf, url="", city="", keyword="", live=True, status="", results=None,
           demo=False, available=()):
    cards = [job_card(result["listing"], match=result["match"], demo=demo) for result in results or []]
    panel = ""
    if status or results is not None:
        heading = "Sample jobs" if demo else "Suggested jobs"
        panel = f'<section aria-label="{heading}"><h2>{heading}</h2><p role="status">{escape(status)}</p>{"".join(cards)}</section>'
    if available:
        heading = f"Browse cached jobs in {city}"
        panel += (
            f'<section><h2>{escape(heading)}</h2><p>These listings are available to browse without a profile match score.</p>'
            f'{"".join(job_card(listing) for listing in available)}</section>'
        )
    if not panel:
        panel = (
            '<section class="empty-results" aria-labelledby="results-heading">'
            '<h2 id="results-heading">Suggested jobs</h2>'
            '<p>Submit a LinkedIn profile and city to see results here.</p></section>'
        )
    return template.substitute(
        csrf=csrf, url=escape(url, quote=True), city=escape(city, quote=True),
        keyword=escape(keyword, quote=True), checked="checked" if live else "", panel=panel,
    )


def call_actor(actor, *args, **kwargs):
    token = load_token()
    if not valid_token(token):
        token = os.environ.get("APIFY_TOKEN", "").strip()
    if not valid_token(token):
        raise ValueError("No usable Apify token. Run python3 -m recruitment.jobs save-token in Terminal or use the offline demo.")
    return actor(token, *args, **kwargs)


def handler_for(db, template, stylesheet, csrf, host):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, body, content_type="text/html; charset=utf-8"):
            if isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def valid_host(self):
            return self.headers.get("Host") == host

        def do_GET(self):
            if not self.valid_host():
                self.reply(403, "Forbidden")
            elif self.path == "/":
                self.reply(200, render(template, csrf=csrf))
            elif self.path == "/style.css":
                self.reply(200, stylesheet, "text/css; charset=utf-8")
            else:
                self.reply(404, "Page not found")

        def do_POST(self):
            if not self.valid_host():
                self.reply(403, "Forbidden")
                return
            if self.path not in ("/recommend", "/demo"):
                self.reply(404, "Page not found")
                return
            if self.headers.get_content_type() != "application/x-www-form-urlencoded":
                self.reply(415, "Unsupported form type")
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
                if not 1 <= length <= 4096:
                    raise ValueError
                form = parse_qs(self.rfile.read(length).decode(), max_num_fields=8)
            except (ValueError, UnicodeError):
                self.reply(400, "Invalid form")
                return

            def field(name):
                return form.get(name, [""])[0].strip()

            if not compare_digest(field("csrf").encode(), csrf.encode()):
                self.reply(403, "Open the form again and retry.")
                return
            if self.path == "/demo":
                result = demo_results("software", date.today())["profiles"]["software"]["suggestions"]
                self.reply(200, render(template, csrf=csrf, results=result, demo=True,
                                       status="Fictional software jobs in Hyderabad."))
                return

            url, city = field("url"), " ".join(field("city").split())
            keyword = " ".join(field("keyword").split())
            live = field("live") == "yes"
            messages = []
            try:
                if not url or len(url) > 250 or not city or len(city) > 80 or len(keyword) > 80:
                    raise ValueError("Enter a LinkedIn profile URL and city. Keep the optional target role under 81 characters.")
                results = recommendations(
                    db, linkedin_url=url, city=city, limit=10, call_actor=call_actor,
                    charge=Decimal("0.10") if live else None, keyword=keyword or None, report=messages.append,
                )
                if results:
                    source = " ".join(messages) or "Served from the local cache."
                    status = f"{len(results)} suggestions in {city}. {source}"
                else:
                    status = " ".join(messages)
                available = self.available_jobs(city, keyword) if not results else ()
                self.reply(200, render(template, csrf=csrf, url=url, city=city, keyword=keyword, live=live,
                                       status=status, results=results, available=available))
            except SourceError as error:
                status = " ".join([*messages, str(error)])
                self.reply(502, render(template, csrf=csrf, url=url, city=city, keyword=keyword, live=live,
                                       status=status, available=self.available_jobs(city, keyword)))
            except ValueError as error:
                self.reply(400, render(template, csrf=csrf, url=url, city=city, keyword=keyword, live=live,
                                       status=str(error), available=self.available_jobs(city, keyword)))
            except (OSError, sqlite3.Error):
                logging.exception("Local job search failed")
                self.reply(500, render(template, csrf=csrf, url=url, city=city, keyword=keyword, live=live,
                                       status="The local catalog could not be opened. Check the database path."))

        def available_jobs(self, city, keyword):
            if not city or not db.is_file():
                return ()
            try:
                with closing(connect(db)) as catalog:
                    return browse_listings(list_jobs(catalog, city, 1000), keyword, date.today())
            except (OSError, sqlite3.Error):
                logging.exception("Could not read local job listings")
                return ()

    return Handler


def main():
    from string import Template

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("workindia.sqlite3"))
    parser.add_argument("--port", type=int, help="pin the port; default tries 8765 through 8774")
    parser.add_argument("--open", action="store_true", help="open the page in your default browser once ready")
    args = parser.parse_args()
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    template = Template((BASE / "index.html").read_text())
    stylesheet = (BASE / "style.css").read_bytes()
    ports = (args.port,) if args.port is not None else range(8765, 8775)
    csrf = token_hex(32)
    for port in ports:
        host = f"127.0.0.1:{port}"
        handler = handler_for(args.db, template, stylesheet, csrf, host)
        try:
            server = HTTPServer(("127.0.0.1", port), handler)
        except OSError as error:
            if error.errno == errno.EADDRINUSE and args.port is None:
                continue
            parser.exit(1, f"Could not start the local UI: {error}\n")
        break
    else:
        parser.exit(1, "Ports 8765–8774 are busy. Choose a free port with --port.\n")
    try:
        with server:
            print(f"Job Finder is running at http://{host}   (Ctrl+C to stop)", flush=True)
            if args.open:
                webbrowser.open(f"http://{host}")
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
