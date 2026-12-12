from contextlib import closing
import io
import json
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlencode

from recruitment.jobs.catalog import cache_profile, connect, import_records
from recruitment.linkedin import normalize_profile
from recruitment.ui.__main__ import BASE, handler_for


class FakeSocket:
    def __init__(self, request):
        self.request = io.BytesIO(request)
        self.response = bytearray()

    def makefile(self, mode, _size):
        assert mode == "rb"
        return self.request

    def sendall(self, data):
        self.response.extend(data)


class LocalUiTests(TestCase):
    def request(self, db, method, path, fields=None):
        host = "127.0.0.1:8765"
        token = "test-form-token"
        template = Template((BASE / "index.html").read_text())
        handler = handler_for(db, template, b"body {}", token, host)
        body = urlencode(fields or {}).encode()
        sock = FakeSocket(
            f"{method} {path} HTTP/1.1\r\nHost: {host}\r\n"
            f"Content-Type: application/x-www-form-urlencoded\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body
        )
        handler(sock, ("127.0.0.1", 12345), None)
        return bytes(sock.response).decode()

    def test_home_and_demo_avoid_database_and_api(self):
        base = Path(__file__).resolve().parents[1]
        with TemporaryDirectory(prefix=".db-", dir=base) as directory:
            db = Path(directory) / "unused.sqlite3"
            with patch("recruitment.ui.__main__.call_actor") as api:
                home = self.request(db, "GET", "/")
                demo = self.request(db, "POST", "/demo", {"csrf": "test-form-token"})
            self.assertIn("LinkedIn profile URL", home)
            self.assertIn('class="workspace"', home)
            self.assertLess(home.index('action="/recommend"'), home.index('id="results"'))
            self.assertLess(home.index('id="results"'), home.index('Submit a LinkedIn profile'))
            self.assertLess(demo.index('id="results"'), demo.index('Fictional software jobs'))
            self.assertIn("200 OK", demo)
            self.assertIn("Fictional software jobs", demo)
            self.assertIn("Python Developer", demo)
            self.assertIn("Sample job ID <code>1</code>", demo)
            api.assert_not_called()
            self.assertFalse(db.exists())

    def test_local_recommendation_renders_escaped_job_and_skips_api(self):
        base = Path(__file__).resolve().parents[1]
        fixture = base / "tests" / "fixtures" / "linkedin.synthetic.json"
        profile = normalize_profile(json.loads(fixture.read_text()))
        with TemporaryDirectory(prefix=".db-", dir=base) as directory:
            db = Path(directory) / "catalog.sqlite3"
            with closing(connect(db)) as catalog:
                cache_profile(catalog, "fixture", profile)
                import_records(catalog, [{
                    "job_id": 1, "profile_job_title": "Delivery Executive",
                    "branch_company_name": "<script>alert(1)</script>",
                    "branch_location_city_name": "Hyderabad",
                }])
            with patch("recruitment.ui.__main__.call_actor") as api:
                result = self.request(db, "POST", "/recommend", {
                    "csrf": "test-form-token", "url": "https://www.linkedin.com/in/fixture/",
                    "city": "Hyderabad", "live": "yes",
                })
            self.assertIn("200 OK", result)
            self.assertIn("Delivery Executive", result)
            self.assertIn("WorkIndia job ID <code>1</code>", result)
            self.assertIn("2 of 2 checked criteria matched", result)
            self.assertIn("Role — Matches", result)
            self.assertIn("Preferences — Matches", result)
            self.assertNotIn("evidence unavailable", result)
            self.assertNotIn("Insufficient evidence", result)
            self.assertNotIn("100/100 compatibility", result)
            self.assertIn("&lt;script&gt;", result)
            self.assertNotIn("<script>", result)
            api.assert_not_called()

    def test_invalid_form_token_rejected(self):
        result = self.request(Path(":memory:"), "POST", "/demo", {"csrf": "bad"})
        self.assertIn("403 Forbidden", result)

    def test_launcher_opens_available_port(self):
        import errno
        from unittest.mock import MagicMock

        from recruitment.ui.__main__ import main

        server = MagicMock()
        server.serve_forever.side_effect = KeyboardInterrupt
        with (
            patch("sys.argv", ["ui", "--open"]),
            patch("recruitment.ui.__main__.HTTPServer", side_effect=[
                OSError(errno.EADDRINUSE, "busy"), server
            ]) as start,
            patch("recruitment.ui.__main__.webbrowser.open") as browser,
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertEqual(main(), 0)
        self.assertEqual([call.args[0] for call in start.call_args_list], [
            ("127.0.0.1", 8765), ("127.0.0.1", 8766),
        ])
        browser.assert_called_once_with("http://127.0.0.1:8766")
        server.serve_forever.assert_called_once()

    def test_no_match_shows_real_cached_jobs_without_compatibility_score(self):
        base = Path(__file__).resolve().parents[1]
        profile = normalize_profile([{"experience": [{"position": "AI Architecture Leader"}]}])
        with TemporaryDirectory(prefix=".db-", dir=base) as directory:
            db = Path(directory) / "catalog.sqlite3"
            with closing(connect(db)) as catalog:
                cache_profile(catalog, "fixture", profile)
                import_records(catalog, [{
                    "job_id": 123, "profile_job_title": "Software Developer",
                    "branch_location_city_name": "Hyderabad",
                }])
            with patch("recruitment.ui.__main__.call_actor") as api:
                result = self.request(db, "POST", "/recommend", {
                    "csrf": "test-form-token", "url": "https://www.linkedin.com/in/fixture/",
                    "city": "Hyderabad",
                })
        self.assertIn("No suitable WorkIndia jobs", result)
        self.assertIn("Browse cached jobs in Hyderabad", result)
        self.assertIn("Software Developer", result)
        self.assertIn("WorkIndia job ID <code>123</code>", result)
        self.assertNotIn("/100 compatibility", result)
        api.assert_not_called()

    def test_ui_live_cache_miss_calls_api_then_reuses_saved_match(self):
        base = Path(__file__).resolve().parents[1]
        profile = normalize_profile([{"experience": [{"position": "Software Engineer"}]}])
        fields = {
            "csrf": "test-form-token", "url": "https://www.linkedin.com/in/fixture/",
            "city": "Hyderabad", "live": "yes",
        }
        with TemporaryDirectory(prefix=".db-", dir=base) as directory:
            db = Path(directory) / "catalog.sqlite3"
            with closing(connect(db)) as catalog:
                cache_profile(catalog, "fixture", profile)
            with patch("recruitment.ui.__main__.call_actor", return_value=[{
                "job_id": 555, "profile_job_title": "Software Developer",
                "branch_location_city_name": "Hyderabad",
            }]) as api:
                home = self.request(db, "GET", "/")
                first = self.request(db, "POST", "/recommend", fields)
                second = self.request(db, "POST", "/recommend", fields)
            self.assertIn('name="live" value="yes" checked', home)
            self.assertIn("WorkIndia returned 1 listings", first)
            self.assertIn("WorkIndia job ID <code>555</code>", first)
            self.assertIn("Served from the local cache", second)
            api.assert_called_once()
            self.assertEqual(api.call_args.args[0].__name__, "fetch_jobs")
