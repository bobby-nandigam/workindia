from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from recruitment.apify import InvalidToken
from recruitment.jobs.__main__ import ActorAccess, main, read_token
from recruitment.keychain import save_token
from recruitment.linkedin import normalize_profile

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


class JobCliTests(TestCase):
    def test_token_save_and_load_without_command_line_secret(self):
        token = "apify_api_test123"
        with (
            patch("recruitment.keychain.sys.platform", "darwin"),
            patch("recruitment.keychain.subprocess.run") as run,
            patch("recruitment.keychain.load_token", return_value=token),
        ):
            run.return_value.returncode = 0
            save_token(token)
        self.assertNotIn(token, " ".join(run.call_args.args[0]))
        self.assertIn(token, run.call_args.kwargs["input"])
        with patch.dict("os.environ", {"APIFY_TOKEN": ""}), patch(
            "recruitment.jobs.__main__.load_token", return_value=token,
        ):
            self.assertEqual(read_token(False), token)

    def test_recommend_refresh_queries_profile_role(self):
        jobs = json.loads((FIXTURES / "workindia.synthetic.json").read_text())
        output = io.StringIO()
        with TemporaryDirectory(prefix=".db-", dir=ROOT) as workspace:
            args = [
                "jobs", "--db", str(Path(workspace) / "catalog.sqlite3"), "recommend",
                "--profile-json", str(FIXTURES / "linkedin.synthetic.json"),
                "--refresh", "--max-charge-usd", "0.10", "--city", "Hyderabad",
            ]
            with (
                patch("sys.argv", args),
                patch("recruitment.jobs.__main__.load_token", return_value="apify_api_fixture123"),
                patch.dict("os.environ", {"APIFY_TOKEN": ""}),
                patch("recruitment.jobs.workflow.fetch_jobs", return_value=jobs) as fetch,
                redirect_stdout(output),
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(), 0)
        self.assertEqual(fetch.call_args.kwargs["keyword"], "Delivery Partner")
        self.assertEqual(json.loads(output.getvalue())[0]["match"]["title"], "Delivery Executive")


    def test_second_recommendation_uses_only_local_database(self):
        jobs = json.loads((FIXTURES / "workindia.synthetic.json").read_text())
        profile = normalize_profile(json.loads((FIXTURES / "linkedin.synthetic.json").read_text()))
        with TemporaryDirectory(prefix=".db-", dir=ROOT) as workspace:
            args = [
                "jobs", "--db", str(Path(workspace) / "catalog.sqlite3"), "recommend",
                "--linkedin-url", "https://www.linkedin.com/in/synthetic-example/",
                "--city", "Hyderabad",
            ]
            with (
                patch("recruitment.jobs.__main__.read_token", return_value="fixture") as token,
                patch("recruitment.jobs.workflow.fetch_profile", return_value=profile) as linkedin,
                patch("recruitment.jobs.workflow.fetch_jobs", return_value=jobs) as workindia,
                redirect_stderr(io.StringIO()),
            ):
                for run_args in (args + ["--max-charge-usd", "0.1"], args, args + ["--max-charge-usd", "0.1"]):
                    output = io.StringIO()
                    with patch("sys.argv", run_args), redirect_stdout(output):
                        self.assertEqual(main(), 0)
                    self.assertEqual(json.loads(output.getvalue())[0]["match"]["title"], "Delivery Executive")
                token.assert_called_once()
                linkedin.assert_called_once()
                workindia.assert_called_once()

    def test_local_profile_does_not_trigger_fallback_without_cap(self):
        with TemporaryDirectory(prefix=".db-", dir=ROOT) as workspace:
            args = [
                "jobs", "--db", str(Path(workspace) / "catalog.sqlite3"), "recommend",
                "--profile-json", str(FIXTURES / "linkedin.synthetic.json"),
            ]
            output = io.StringIO()
            with (
                patch("sys.argv", args),
                patch("recruitment.jobs.__main__.read_token") as token,
                patch("recruitment.jobs.workflow.fetch_jobs") as fetch,
                redirect_stdout(output),
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(), 0)
            fetch.assert_not_called()
            token.assert_not_called()
            self.assertEqual(json.loads(output.getvalue()), [])


    def test_stale_environment_value_prompts_and_saves_after_success(self):
        with (
            patch.dict("os.environ", {"APIFY_TOKEN": "invalid token"}),
            patch("recruitment.jobs.__main__.load_token", return_value=""),
            patch("recruitment.jobs.__main__.sys.stdin.isatty", return_value=True),
            patch("recruitment.jobs.__main__.getpass", return_value="apify_api_replacement123") as prompt,
            patch("recruitment.jobs.__main__.save_token") as save,
            patch("recruitment.jobs.__main__.sys.platform", "darwin"),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(ActorAccess(False).call(lambda token: token), "apify_api_replacement123")
        prompt.assert_called_once()
        save.assert_called_once_with("apify_api_replacement123")

    def test_401_prompts_once_for_replacement(self):
        def actor(token):
            if token == "apify_api_old":
                raise InvalidToken("401")
            return "ok"

        with (
            patch("recruitment.jobs.__main__.load_token", return_value="apify_api_old"),
            patch("recruitment.jobs.__main__.sys.stdin.isatty", return_value=True),
            patch("recruitment.jobs.__main__.getpass", return_value="apify_api_new") as prompt,
            patch("recruitment.jobs.__main__.save_token") as save,
            patch("recruitment.jobs.__main__.sys.platform", "darwin"),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(ActorAccess(False).call(actor), "ok")
        prompt.assert_called_once()
        save.assert_called_once_with("apify_api_new")

    def test_cache_miss_broadens_one_search_with_shared_cap(self):
        from decimal import Decimal

        listing = {
            "job_id": 920000004,
            "profile_job_title": "Python Developer",
            "branch_location_city_name": "Hyderabad",
        }
        profile = normalize_profile([{"experience": [{"position": "Software Engineer"}]}])
        output = io.StringIO()
        with TemporaryDirectory(prefix=".db-", dir=ROOT) as workspace:
            args = [
                "jobs", "--db", str(Path(workspace) / "catalog.sqlite3"), "recommend",
                "--linkedin-url", "https://www.linkedin.com/in/synthetic-example/",
                "--city", "Hyderabad", "--max-charge-usd", "0.10",
            ]
            with (
                patch("sys.argv", args),
                patch("recruitment.jobs.__main__.read_token", return_value="fixture"),
                patch("recruitment.jobs.workflow.fetch_profile", return_value=profile),
                patch("recruitment.jobs.workflow.fetch_jobs", side_effect=[[], [listing]]) as fetch,
                redirect_stdout(output),
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(), 0)
        self.assertEqual([x.kwargs["keyword"] for x in fetch.call_args_list], ["Software Engineer", "developer"])
        self.assertEqual(sum(x.kwargs["max_charge"] for x in fetch.call_args_list), Decimal("0.10"))
        self.assertEqual(json.loads(output.getvalue())[0]["listing"]["title"], listing["profile_job_title"])

    def test_offline_demo_keeps_synthetic_data_out_of_live_catalog(self):
        with TemporaryDirectory(prefix=".db-", dir=ROOT) as workspace:
            path = Path(workspace) / "unused.sqlite3"
            for selection in ("all", "software"):
                output = io.StringIO()
                with (
                    patch("sys.argv", ["jobs", "--db", str(path), "demo", "--profile", selection]),
                    patch("recruitment.jobs.__main__.read_token") as token,
                    patch("recruitment.jobs.workflow.fetch_jobs") as api,
                    redirect_stdout(output),
                ):
                    self.assertEqual(main(), 0)
                result = json.loads(output.getvalue())
                self.assertEqual(result["source"], "synthetic_demo")
                expected = {"software", "delivery", "warehouse"} if selection == "all" else {"software"}
                self.assertEqual(set(result["profiles"]), expected)
                self.assertTrue(all(profile["suggestions"] for profile in result["profiles"].values()))
                token.assert_not_called()
                api.assert_not_called()
                self.assertFalse(path.exists())
