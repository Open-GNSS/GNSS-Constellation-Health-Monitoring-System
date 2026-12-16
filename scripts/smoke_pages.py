#!/usr/bin/env python3
"""Render every dashboard page and fail if any page throws an exception."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release_dir", type=Path, help="Release directory to smoke-test")
    parser.add_argument(
        "--page-timeout",
        type=int,
        default=120,
        help="AppTest timeout per page in seconds (default: 120)",
    )
    return parser.parse_args()


def _load_pages(release_dir: Path) -> list[tuple[str, str]]:
    sys.path.insert(0, str(release_dir))
    from ui import shell  # pylint: disable=import-outside-toplevel

    return list(shell.PAGES)


def _run_page(release_dir: Path, title: str, page_path: str, timeout: int) -> None:
    # A fresh app that starts on the page: switching away from Home makes AppTest re-read Home's widgets, and its
    # multiselect handling raises on our pills ('"s" is not in list'), failing every page but Home.
    app = AppTest.from_file(str(release_dir / "dashboard.py"), default_timeout=timeout)
    if page_path != "views/home.py":
        app.switch_page(page_path)
    app.run()
    exceptions = [str(exc.value) for exc in app.exception]
    if exceptions:
        details = "\n".join(f"  - {line}" for line in exceptions)
        raise RuntimeError(f"{title} ({page_path}) reported exceptions:\n{details}")


def main() -> int:
    args = _parse_args()
    release_dir = args.release_dir.resolve()
    dashboard_path = release_dir / "dashboard.py"
    if not dashboard_path.is_file():
        print(f"ERROR: {dashboard_path} is missing.", file=sys.stderr)
        return 2

    failures = 0
    pages = _load_pages(release_dir)
    for title, page_path in pages:
        try:
            _run_page(release_dir, title, page_path, args.page_timeout)
        except Exception as error:  # noqa: BLE001 - report full page failures
            failures += 1
            print(f"ERROR: {error}", file=sys.stderr)
        else:
            print(f"OK: {title} ({page_path})")

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
