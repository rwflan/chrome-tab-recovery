# Chrome Tab Recovery

Recover Chrome windows and tabs from local Chromium `Session_*` backups on Windows.

This app reconstructs exact window state from Chrome session command logs, exports recovered windows as bookmark HTML files, and can reopen those windows in Chrome.

## Features

- Discover candidate Chrome session snapshots
- Reconstruct exact window/tab order from `Session_*` files
- Export windows to bookmark HTML and text files
- Reopen recovered windows in Chrome
- Work against the active `Default` profile or backup profile directories

## Requirements

- Windows
- Python 3.11+
- Google Chrome installed locally

## Install

```powershell
cd C:\chrome-tab-recovery
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
```

## Usage

List session snapshots:

```powershell
chrome-tab-recovery list-snapshots
```

Recover the exact windows from a specific session file:

```powershell
chrome-tab-recovery recover `
  --session "C:\Users\<you>\AppData\Local\Google\Chrome\User Data\pre-restore-backup-20260322-023914\Default\Sessions\Session_13418606230382481" `
  --output "C:\Users\<you>\Desktop\chrome-tab-recovery"
```

Recover and reopen all reconstructed windows:

```powershell
chrome-tab-recovery recover `
  --session "C:\Users\<you>\AppData\Local\Google\Chrome\User Data\pre-restore-backup-20260322-023914\Default\Sessions\Session_13418606230382481" `
  --output "C:\Users\<you>\Desktop\chrome-tab-recovery" `
  --open
```

Recover the newest session automatically:

```powershell
chrome-tab-recovery recover-latest --open
```

## Output

For each recovered window the app writes:

- `window-XX-bookmarks.html`
- `window-XX-with-titles.txt`
- `window-XX-urls.txt`

It also writes `summary.json` with the reconstructed window metadata.
