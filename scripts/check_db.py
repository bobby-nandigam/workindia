"""Run SQL tests and a synthetic lexical benchmark in a disposable database."""

import argparse
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=int, default=0, metavar="JOBS")
    args = parser.parse_args()
    if args.benchmark < 0:
        parser.error("--benchmark must be nonnegative")

    pg_config = shutil.which("pg_config")
    bindir = (
        Path(subprocess.check_output([pg_config, "--bindir"], text=True).strip())
        if pg_config
        else None
    )

    def run(binary, *arguments, **options):
        executable = str(bindir / binary) if bindir else binary
        return subprocess.run([executable, *map(str, arguments)], check=True, **options)

    print(platform.platform(), flush=True)
    run("postgres", "--version")
    with tempfile.TemporaryDirectory(prefix=".db-", dir=ROOT) as workspace:
        data = Path(workspace) / "data"
        # Put the socket one level above the data directory to keep its path short.
        run("initdb", "-D", data, "-A", "trust", "--no-locale", "-E", "UTF8",
            cwd=workspace, stdout=subprocess.DEVNULL)
        run("pg_ctl", "-D", data, "-l", Path(workspace) / "postgres.log",
            "-o", "-c listen_addresses='' -c unix_socket_directories=.. -p 5432", "-w", "start",
            cwd=workspace)
        try:
            def psql(*arguments):
                run("psql", "-X", "-h", workspace, "-p", "5432", "-d", "postgres",
                    "-v", "ON_ERROR_STOP=1", *arguments, cwd=data)

            psql("-q", "-f", ROOT / "db/migrations/001_foundation.sql")
            psql("-f", ROOT / "tests/foundation.sql")
            if args.benchmark:
                psql("-v", f"jobs={args.benchmark}", "-f", ROOT / "tests/benchmark.sql")
            print("Database checks passed.", flush=True)
        finally:
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop", cwd=workspace)


if __name__ == "__main__":
    main()
