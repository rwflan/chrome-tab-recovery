from pathlib import Path

from chrome_tab_recovery.recovery import TabState, WindowState, export_windows


def test_export_writes_expected_files(tmp_path: Path) -> None:
    windows = [
        WindowState(
            window_id=1,
            window_type=0,
            selected_tab_index=0,
            active=True,
            bounds=(0, 0, 100, 100, 1),
            tabs=[
                TabState(
                    tab_id=10,
                    index_in_window=0,
                    selected_navigation_index=0,
                    pinned=False,
                    title="Example",
                    url="https://example.com",
                )
            ],
        )
    ]

    export_windows(windows, tmp_path)

    assert (tmp_path / "window-01-bookmarks.html").exists()
    assert (tmp_path / "window-01-with-titles.txt").exists()
    assert (tmp_path / "window-01-urls.txt").exists()
    assert (tmp_path / "summary.json").exists()
