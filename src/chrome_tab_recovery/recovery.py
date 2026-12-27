from __future__ import annotations

import glob
import json
import os
import pathlib
import struct
import subprocess
import sys
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from html import escape
from typing import BinaryIO
from urllib.parse import urlparse

from ccl_chromium_reader.ccl_chromium_snss2 import NavigationEntry, SessionRestoreIdType
from ccl_chromium_reader.serialization_formats.ccl_easy_chromium_pickle import (
    EasyPickleException,
    EasyPickleIterator,
)


@dataclass
class NavigationState:
    index: int
    url: str
    title: str
    timestamp: str | None


@dataclass
class TabState:
    tab_id: int
    index_in_window: int | None
    selected_navigation_index: int | None
    pinned: bool
    title: str
    url: str


@dataclass
class WindowState:
    window_id: int
    window_type: int | None
    selected_tab_index: int | None
    active: bool
    bounds: tuple[int, int, int, int, int] | None
    tabs: list[TabState]


def chrome_user_data_dir() -> pathlib.Path:
    return pathlib.Path(os.environ["LOCALAPPDATA"]) / "Google" / "Chrome" / "User Data"


def backup_session_files(root: pathlib.Path | None = None) -> list[pathlib.Path]:
    base = root or chrome_user_data_dir()
    files: list[pathlib.Path] = []
    patterns = [
        base / "Default" / "Sessions" / "Session_*",
        base / "pre-restore-backup-*" / "Default" / "Sessions" / "Session_*",
    ]
    for pattern in patterns:
        files.extend(pathlib.Path(match) for match in glob.glob(str(pattern)))
    files = [p for p in files if p.is_file() and p.stat().st_size > 8]
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def _records(handle: BinaryIO) -> Iterator[tuple[int, bytes]]:
    """Yield (command, data) up to the end, or to where a crash cut the file."""
    while len(raw_length := handle.read(2)) == 2:
        length, = struct.unpack("<H", raw_length)
        payload = handle.read(length)
        if len(payload) != length:
            return
        if payload:
            yield payload[0], payload[1:]


def _navigation(data: bytes) -> tuple[int, NavigationState]:
    command = SessionRestoreIdType.CommandUpdateTabNavigation
    with EasyPickleIterator(data) as pickle:
        tab_id = pickle.read_int32()
        entry = NavigationEntry.from_pickle(pickle, command, 0, tab_id)
    timestamp = entry.timestamp.isoformat() if entry.timestamp else None
    return tab_id, NavigationState(index=entry.index, url=entry.url, title=entry.title, timestamp=timestamp)


def reconstruct_session(session_file: pathlib.Path) -> list[WindowState]:
    windows: dict[int, dict] = defaultdict(
        lambda: {"tabs": set(), "selected_tab_index": None, "window_type": None, "bounds": None}
    )
    tabs: dict[int, dict] = defaultdict(
        lambda: {
            "window": None,
            "index": None,
            "selected_navigation_index": None,
            "pinned": False,
            "closed": False,
            "navigations": {},
        }
    )
    active_window: int | None = None

    def apply(command: int, data: bytes) -> None:
        nonlocal active_window
        if command == SessionRestoreIdType.CommandSetTabWindow.value:
            window_id, tab_id = struct.unpack("<ii", data)
            previous = tabs[tab_id]["window"]
            if previous is not None:
                windows[previous]["tabs"].discard(tab_id)
            tabs[tab_id]["window"] = window_id
            windows[window_id]["tabs"].add(tab_id)
        elif command == SessionRestoreIdType.CommandSetTabIndexInWindow.value:
            tab_id, index_in_window = struct.unpack("<ii", data)
            tabs[tab_id]["index"] = index_in_window
        elif command == SessionRestoreIdType.CommandSetSelectedNavigationIndex.value:
            tab_id, nav_index = struct.unpack("<ii", data)
            tabs[tab_id]["selected_navigation_index"] = nav_index
        elif command == SessionRestoreIdType.CommandSetSelectedTabInIndex.value:
            window_id, selected_tab_index = struct.unpack("<ii", data)
            windows[window_id]["selected_tab_index"] = selected_tab_index
        elif command == SessionRestoreIdType.CommandSetWindowType.value:
            window_id, window_type = struct.unpack("<ii", data)
            windows[window_id]["window_type"] = window_type
        elif command == SessionRestoreIdType.CommandSetPinnedState.value:
            # A bool and three bytes of padding, which Chrome does not clear.
            tab_id, pinned = struct.unpack("<i?3x", data)
            tabs[tab_id]["pinned"] = pinned
        elif command == SessionRestoreIdType.CommandSetWindowBounds3.value:
            window_id, *bounds = struct.unpack("<iiiiii", data)
            windows[window_id]["bounds"] = tuple(bounds)
        elif command == SessionRestoreIdType.CommandTabClosed.value:
            tab_id, *_rest = struct.unpack("<iiii", data)
            tabs[tab_id]["closed"] = True
        elif command == SessionRestoreIdType.CommandSetActiveWindow.value:
            active_window, = struct.unpack("<i", data)
        elif command == SessionRestoreIdType.CommandUpdateTabNavigation.value:
            tab_id, navigation = _navigation(data)
            tabs[tab_id]["navigations"][navigation.index] = navigation

    skipped = 0
    with session_file.open("rb") as handle:
        if handle.read(8)[0:4] != b"SNSS":
            raise ValueError(f"{session_file} is not an SNSS session file")
        for command, data in _records(handle):
            try:
                apply(command, data)
            except (struct.error, EasyPickleException, ValueError, KeyError, OverflowError):
                skipped += 1
    if skipped:
        print(f"Skipped {skipped} damaged records in {session_file}", file=sys.stderr)

    recovered: list[WindowState] = []
    for window_id, window in sorted(windows.items()):
        ordered_tab_ids = sorted(
            [tab_id for tab_id in window["tabs"] if not tabs[tab_id]["closed"]],
            key=lambda tab_id: (
                tabs[tab_id]["index"] if tabs[tab_id]["index"] is not None else 10**9,
                tab_id,
            ),
        )

        ordered_tabs: list[TabState] = []
        for tab_id in ordered_tab_ids:
            tab = tabs[tab_id]
            nav = None
            selected = tab["selected_navigation_index"]
            if selected is not None:
                nav = tab["navigations"].get(selected)
            if nav is None and tab["navigations"]:
                nav = tab["navigations"][max(tab["navigations"])]
            if nav is None:
                continue
            if not _keep_url(nav.url):
                continue
            ordered_tabs.append(
                TabState(
                    tab_id=tab_id,
                    index_in_window=tab["index"],
                    selected_navigation_index=selected,
                    pinned=tab["pinned"],
                    title=nav.title,
                    url=nav.url,
                )
            )

        if not ordered_tabs:
            continue

        recovered.append(
            WindowState(
                window_id=window_id,
                window_type=window["window_type"],
                selected_tab_index=window["selected_tab_index"],
                active=window_id == active_window,
                bounds=window["bounds"],
                tabs=ordered_tabs,
            )
        )

    recovered.sort(key=lambda item: (not item.active, item.window_id))
    return recovered


def _keep_url(url: str) -> bool:
    if not url:
        return False
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return False
    return parsed.netloc.lower() not in {"accounts.google.com", "www.google.com", "google.com"}


def export_windows(windows: Iterable[WindowState], output_dir: pathlib.Path) -> pathlib.Path:
    output_dir.mkdir(parents=True, exist_ok=True)

    summary = []
    for idx, window in enumerate(windows, start=1):
        slug = f"window-{idx:02d}"
        title_lines: list[str] = []
        urls: list[str] = []
        html_lines = [
            "<!DOCTYPE NETSCAPE-Bookmark-file-1>",
            '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
            "<TITLE>Bookmarks</TITLE>",
            "<H1>Bookmarks</H1>",
            "<DL><p>",
            f"    <DT><H3>{escape(slug)}</H3>",
            "    <DL><p>",
        ]

        for tab in window.tabs:
            display_title = tab.title or tab.url
            title_lines.extend([display_title, tab.url, ""])
            urls.append(tab.url)
            html_lines.append(f'        <DT><A HREF="{escape(tab.url, quote=True)}">{escape(display_title)}</A>')

        html_lines.extend(["    </DL><p>", "</DL><p>"])

        (output_dir / f"{slug}-with-titles.txt").write_text("\n".join(title_lines), encoding="utf-8")
        (output_dir / f"{slug}-urls.txt").write_text("\n".join(urls), encoding="utf-8")
        (output_dir / f"{slug}-bookmarks.html").write_text("\n".join(html_lines), encoding="utf-8")

        summary.append(
            {
                "window_index": idx,
                "window_id": window.window_id,
                "active": window.active,
                "selected_tab_index": window.selected_tab_index,
                "bounds": window.bounds,
                "tab_count": len(window.tabs),
                "tabs": [asdict(tab) for tab in window.tabs],
            }
        )

    (output_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return output_dir


def find_chrome_executable() -> pathlib.Path:
    candidates = [
        pathlib.Path(os.environ.get("ProgramFiles", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        pathlib.Path(os.environ.get("ProgramFiles(x86)", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise FileNotFoundError("Chrome executable not found")


def open_windows_in_chrome(windows: Iterable[WindowState]) -> None:
    chrome = find_chrome_executable()
    for window in windows:
        urls = [tab.url for tab in window.tabs]
        if not urls:
            continue
        subprocess.run([str(chrome), "--new-window", *urls], check=False)


def latest_session_file(root: pathlib.Path | None = None) -> pathlib.Path:
    sessions = backup_session_files(root)
    if not sessions:
        raise FileNotFoundError("No Chrome session files found")
    return sessions[0]
