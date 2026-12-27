import struct
from pathlib import Path

import pytest

from chrome_tab_recovery.recovery import reconstruct_session

SET_TAB_WINDOW, SET_TAB_INDEX, NAVIGATION, SELECTED_NAVIGATION = 0, 2, 6, 7
PINNED, TAB_CLOSED, ACTIVE_WINDOW = 12, 16, 20


def record(command: int, data: bytes) -> bytes:
    return struct.pack("<HB", len(data) + 1, command) + data


def ints(command: int, *values: int) -> bytes:
    return record(command, struct.pack(f"<{len(values)}i", *values))


def navigation(tab: int, index: int, url: str, title: str) -> bytes:
    def padded(raw: bytes) -> bytes:
        return raw + b"\0" * (-len(raw) % 4)

    body = struct.pack("<ii", tab, index)
    body += struct.pack("<i", len(url)) + padded(url.encode())
    body += struct.pack("<i", len(title)) + padded(title.encode("utf-16-le"))
    body += struct.pack("<iI", 0, 0)  # no page state, link transition
    return record(NAVIGATION, struct.pack("<I", len(body)) + body)


def tab(tab_id: int, window: int, index: int, url: str) -> bytes:
    return (
        ints(SET_TAB_WINDOW, window, tab_id)
        + ints(SET_TAB_INDEX, tab_id, index)
        + navigation(tab_id, 0, url, f"Tab {tab_id}")
    )


def session(tmp_path: Path, *records: bytes) -> Path:
    path = tmp_path / "Session_1"
    path.write_bytes(b"SNSS" + struct.pack("<I", 3) + b"".join(records))
    return path


def urls(path: Path) -> list[list[str]]:
    return [[item.url for item in window.tabs] for window in reconstruct_session(path)]


def test_restores_order_selection_and_the_active_window(tmp_path: Path) -> None:
    path = session(
        tmp_path,
        tab(10, 1, 1, "https://example.com/second"),
        tab(11, 1, 0, "https://example.com/first"),
        tab(20, 2, 0, "https://example.org/old"),
        navigation(20, 1, "https://example.org/new", "New"),
        ints(SELECTED_NAVIGATION, 20, 0),
        ints(ACTIVE_WINDOW, 2),
    )
    windows = reconstruct_session(path)
    assert [window.window_id for window in windows] == [2, 1]
    assert windows[0].active
    assert urls(path) == [
        ["https://example.org/old"],
        ["https://example.com/first", "https://example.com/second"],
    ]
    assert windows[0].tabs[0].title == "Tab 20"


def test_leaves_out_closed_tabs_and_internal_pages(tmp_path: Path) -> None:
    path = session(
        tmp_path,
        tab(10, 1, 0, "https://example.com/closed"),
        tab(11, 1, 1, "chrome://settings"),
        tab(12, 1, 2, "https://example.com/open"),
        ints(TAB_CLOSED, 10, 0, 0, 0),
    )
    assert urls(path) == [["https://example.com/open"]]


def test_a_tab_moved_to_another_window_appears_once(tmp_path: Path) -> None:
    path = session(
        tmp_path,
        tab(10, 1, 0, "https://example.com/stays"),
        tab(11, 1, 1, "https://example.com/moves"),
        ints(SET_TAB_WINDOW, 2, 11),
    )
    assert urls(path) == [["https://example.com/stays"], ["https://example.com/moves"]]


@pytest.mark.parametrize("cut", [b"\x20", b"\x20\x00", b"\x20\x00\x06abc"])
def test_a_file_cut_short_by_a_crash_keeps_the_earlier_tabs(tmp_path: Path, cut: bytes) -> None:
    path = session(tmp_path, tab(10, 1, 0, "https://example.com/"), cut)
    assert urls(path) == [["https://example.com/"]]


def test_unknown_empty_and_damaged_records_are_skipped(tmp_path: Path) -> None:
    path = session(
        tmp_path,
        record(200, b"from a newer Chrome"),
        struct.pack("<H", 0),
        ints(SET_TAB_WINDOW, 1),
        record(NAVIGATION, b"\x04\0\0\0junk"),
        tab(10, 1, 0, "https://example.com/"),
    )
    assert urls(path) == [["https://example.com/"]]


def test_only_the_pinned_byte_counts(tmp_path: Path) -> None:
    # Chrome writes the padding after the flag without clearing it.
    path = session(
        tmp_path,
        tab(10, 1, 0, "https://example.com/"),
        record(PINNED, struct.pack("<i", 10) + b"\x00\xaa\xbb\xcc"),
    )
    assert reconstruct_session(path)[0].tabs[0].pinned is False


def test_rejects_other_files(tmp_path: Path) -> None:
    path = tmp_path / "Session_1"
    path.write_bytes(b"not a session")
    with pytest.raises(ValueError):
        reconstruct_session(path)
