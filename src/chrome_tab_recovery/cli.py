from __future__ import annotations

import argparse
import json
import pathlib
import sys

from .recovery import (
    backup_session_files,
    chrome_user_data_dir,
    export_windows,
    latest_session_file,
    open_windows_in_chrome,
    reconstruct_session,
)


def _default_output() -> pathlib.Path:
    return pathlib.Path.home() / "Desktop" / "chrome-tab-recovery-output"


def cmd_list_snapshots(_args: argparse.Namespace) -> int:
    sessions = backup_session_files()
    for session in sessions:
        print(json.dumps({"path": str(session), "modified": session.stat().st_mtime, "size": session.stat().st_size}))
    return 0


def cmd_recover(args: argparse.Namespace) -> int:
    session = pathlib.Path(args.session)
    windows = reconstruct_session(session)
    export_windows(windows, pathlib.Path(args.output))
    print(f"Recovered {len(windows)} windows from {session}")
    for index, window in enumerate(windows, start=1):
        print(f"window-{index:02d}: {len(window.tabs)} tabs active={window.active} id={window.window_id}")
    if args.open:
        open_windows_in_chrome(windows)
    return 0


def cmd_recover_latest(args: argparse.Namespace) -> int:
    args.session = str(latest_session_file())
    return cmd_recover(args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Recover Chrome windows and tabs from session backups")
    sub = parser.add_subparsers(dest="command", required=True)

    list_parser = sub.add_parser("list-snapshots", help="List candidate Session_* files")
    list_parser.set_defaults(func=cmd_list_snapshots)

    recover_parser = sub.add_parser("recover", help="Recover windows from a specific Session_* file")
    recover_parser.add_argument("--session", required=True, help="Path to a Chrome Session_* file")
    recover_parser.add_argument("--output", default=str(_default_output()), help="Output directory")
    recover_parser.add_argument("--open", action="store_true", help="Open recovered windows in Chrome")
    recover_parser.set_defaults(func=cmd_recover)

    latest_parser = sub.add_parser("recover-latest", help="Recover windows from the newest available session file")
    latest_parser.add_argument("--output", default=str(_default_output()), help="Output directory")
    latest_parser.add_argument("--open", action="store_true", help="Open recovered windows in Chrome")
    latest_parser.set_defaults(func=cmd_recover_latest)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
