# Desktop shortcuts and terminal commands

This guide installs, checks, updates and removes the CV Tailor launchers on **macOS** and **Windows**. It is written so that a person, or an LLM agent working in a terminal on a new host, can follow it step by step. Nothing in it is specific to one user: every path is derived from the checkout, so the checkout can live anywhere.

## What you get

| Where | macOS | Windows |
|---|---|---|
| Desktop icons | **CV Tailor** and **Stop CV Tailor** (`.command` files, double-click) | **CV Tailor** and **Stop CV Tailor** (`.lnk`, also in the Start menu folder "CV Tailor") |
| Terminal commands | `cvstart`, `cvstop`, `cvstatus`, `cvrestart`, `cvopen` (zsh aliases in `~/.zshrc`) | the same names, as PowerShell functions in `$PROFILE` |
| Launcher script | `scripts/mac_gui.sh` | `scripts/windows_gui.ps1` |
| Installer | `scripts/install_mac_shortcuts.sh` | `scripts/install_windows_shortcuts.ps1` |

What each command does:

| Command | Effect |
|---|---|
| `cvstart` | Starts the backend in the background if it is not running, waits until `/health` answers, opens `http://localhost:<port>/app/` in the browser. Running it again reuses the running app. |
| `cvstop` | Stops the backend, but only one that was started from this checkout. |
| `cvstatus` | Says whether it is running and at which address. Changes nothing. |
| `cvrestart` | `cvstop`, then `cvstart`. |
| `cvopen` | Same as `cvstart`: starts it when needed and opens the browser. |

Closing the browser or the terminal leaves the app running; use `cvstop` or **Stop CV Tailor** to release the port. The port is `BACKEND_PORT` from the checkout's `.env` (8000 for a fresh clone). The launchers recognise a backend started by `scripts/start.py` and can stop it. They never stop another program that holds the port: they report it and exit with an error. The app listens on `127.0.0.1` only. Logs are in `.runtime/logs/web.stdout.log` and `web.stderr.log`.

The installers write only under the user's home folder (Desktop, `~/.zshrc`, the Start menu and `$PROFILE`). They need no administrator rights. The shortcuts contain this checkout's absolute path, which is why they are installed per machine and are never committed.

## Before you start

1. The checkout is set up: `.venv` exists and `scripts/check_setup.py` passes. On macOS see [MAC_SETUP.md](MAC_SETUP.md); on Windows see [DEVELOPMENT.md](DEVELOPMENT.md). The launchers stop with a message pointing here if `.venv` is missing.
2. The web UI build exists: `web/dist/index.html` is committed. If it is missing, run `git checkout -- web/dist`.
3. Work from the checkout's root folder. The commands below use relative paths from there.

## macOS

### Install

```bash
cd /path/to/cv-tailor
bash scripts/install_mac_shortcuts.sh --dry-run    # optional: shows what would change, writes nothing
bash scripts/install_mac_shortcuts.sh
```

Expected output (the dry run prefixes each line with `[dry run]`):

```text
Writing /Users/<you>/Desktop/CV Tailor.command
Writing /Users/<you>/Desktop/Stop CV Tailor.command
Writing the cv-tailor alias block to /Users/<you>/.zshrc
Added aliases cvstart, cvstop, cvstatus, cvrestart, cvopen. Open a new terminal, or run: source ~/.zshrc
```

What it does:

- creates the two `.command` files on the Desktop, each a two-line script that runs `scripts/mac_gui.sh start` or `stop` by absolute path;
- replaces the block between `# >>> cv-tailor >>>` and `# <<< cv-tailor <<<` in `~/.zshrc` (or adds it), so running the installer again never duplicates anything and your other lines stay untouched;
- removes things older versions installed: `CV Tailor (legacy UI).command`, the `cvlegacy` alias and any unmarked `alias cvstart=...mac_gui.sh` style lines.

Load the aliases into the current terminal: `source ~/.zshrc`. New terminals pick them up on their own.

macOS may refuse the first double-click of a `.command` file ("cannot be opened because it is from an unidentified developer"). Right-click the icon, choose **Open**, then **Open** again; this is needed once per file.

### Verify

```bash
cvstatus
```

Expected before starting: `CV Tailor is stopped.`

```bash
cvstart
```

Expected: after a few seconds `CV Tailor ready: http://127.0.0.1:8000/app/` and the browser opens the web UI. Then:

```bash
cvstatus
curl -s http://127.0.0.1:8000/health
cvstop
cvstatus
```

Expected: `CV Tailor is running: http://127.0.0.1:8000/app/ (PID <number>)`, then `{"status":"ok"}`, then `CV Tailor stopped.`, then `CV Tailor is stopped.` Use your own port if `.env` sets `BACKEND_PORT`. Without the aliases, the same checks work as `scripts/mac_gui.sh status`, `start`, `stop`.

Also double-click **CV Tailor** and **Stop CV Tailor** on the Desktop once. A Terminal window opens, prints the same messages and can be closed.

### Update after moving or re-cloning the checkout

The shortcuts hold the old absolute path. From the new location run the installer again; it replaces the Desktop files and the alias block:

```bash
cd /new/path/to/cv-tailor
bash scripts/install_mac_shortcuts.sh
source ~/.zshrc
```

If the old location still exists and the app is running from it, stop it first with the old checkout's `scripts/mac_gui.sh stop`.

### Remove

```bash
bash scripts/install_mac_shortcuts.sh --uninstall
```

This deletes the Desktop `.command` files (including the obsolete legacy one) and the cv-tailor block (and old unmarked lines) from `~/.zshrc`. Add `--dry-run` to preview it. Open a new terminal afterwards so the aliases are gone from it.

## Windows

Use Windows PowerShell or PowerShell 7, from the checkout's root folder.

### Install

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/install_windows_shortcuts.ps1 -DryRun   # optional preview
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/install_windows_shortcuts.ps1
```

Expected output lists each shortcut and the profile file:

```text
Installing C:\Users\<you>\Desktop\CV Tailor.lnk
Installing C:\Users\<you>\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\CV Tailor\CV Tailor.lnk
...
Writing the cv-tailor block to C:\Users\<you>\Documents\WindowsPowerShell\Microsoft.PowerShell_profile.ps1
Added cvstart, cvstop, cvstatus, cvrestart, cvopen. Open a new PowerShell window, or run: . $PROFILE
```

What it does: creates **CV Tailor** and **Stop CV Tailor** on the Desktop and in the Start menu folder "CV Tailor"; writes the PowerShell functions `cvstart`, `cvstop`, `cvstatus`, `cvrestart` and `cvopen` into the block between `# >>> cv-tailor >>>` and `# <<< cv-tailor <<<` in `$PROFILE` (replaced on every run); removes the old "CV Tailor (legacy UI)" shortcut.

Windows PowerShell 5.1 and PowerShell 7 use different profile files. The installer writes the one for the shell that runs it; run it from each shell you use. If PowerShell refuses to load the profile ("running scripts is disabled"), run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

### Verify

Open a new PowerShell window (or run `. $PROFILE`), then:

```powershell
cvstatus      # CV Tailor is stopped.
cvstart       # CV Tailor ready: http://127.0.0.1:8000/app/   (browser opens)
cvstatus      # CV Tailor is running: http://127.0.0.1:8000/app/ (PID <number>)
cvstop        # CV Tailor stopped.
```

Then double-click **CV Tailor** and **Stop CV Tailor** on the Desktop. A startup failure shows a dialog box instead of a terminal message; its text is the same as the messages below.

### Update after moving the checkout

```powershell
cd C:\new\path\to\cv-tailor
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/install_windows_shortcuts.ps1
. $PROFILE
```

### Remove

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/install_windows_shortcuts.ps1 -Uninstall
```

Add `-DryRun` to preview. The shortcuts, the empty Start menu folder and the profile block are removed.

## Troubleshooting

| Message or symptom | Cause and fix |
|---|---|
| `the Python environment is missing (...)` | `.venv` does not exist in this checkout. Follow [MAC_SETUP.md](MAC_SETUP.md) (`python3.12 scripts/setup.py`), or on Windows `python scripts/setup.py`. Never copy a `.venv` from another machine or OS. |
| `Port 8000 is in use by another program (PID ...)` | Something that is not this checkout's backend holds the port. Quit it, or set another `BACKEND_PORT` in `.env` (for example `8001`) and run `cvstart` again. The launcher never kills foreign processes. |
| `the web UI build (web/dist) is missing` | Run `git checkout -- web/dist`. Rebuilding with `npm run build` in `web/` also works. |
| `the backend did not become ready` | The log tail is printed. Read `.runtime/logs/web.stderr.log`. Common causes: a missing dependency (re-run `scripts/setup.py`), an invalid `.env`, a port taken between the check and the start. |
| `Removed a stale pid file` | Informational. A previous run died; the record `.runtime/mac_gui.pid` was cleaned up and the launcher carried on. |
| `cvstart: command not found` | The terminal was opened before installation. Run `source ~/.zshrc` (macOS) or `. $PROFILE` (Windows), or open a new window. Check that the block exists: `grep -n cv-tailor ~/.zshrc`. |
| Aliases point to a folder that no longer exists | The checkout moved. Run the installer again from the new location. |
| `cvstatus` says stopped but the page still loads | Another checkout (or a manually started `uvicorn`) is serving that port. `lsof -nP -iTCP:8000 -sTCP:LISTEN` (macOS) or `Get-NetTCPConnection -LocalPort 8000` (Windows) shows which process. |
| The browser opens but shows a blank page | Wait a moment and reload; check `http://127.0.0.1:<port>/health`. If it answers, open `/app/` (with the trailing slash). |
| Two checkouts at once | Give each its own `BACKEND_PORT` in its own `.env`. Each launcher only manages the backend started from its own checkout. |

## For an LLM agent: the short version

1. Confirm the platform (`uname` or `$env:OS`) and that the checkout's `.venv` exists. If not, stop and follow the setup guide for that platform first.
2. Run the installer with `--dry-run` (`-DryRun` on Windows) and show the user the output. Installing writes to the user's Desktop and shell profile, so ask before running it for real unless the user already asked for the shortcuts.
3. Run the installer, then `cvstatus` in a new shell (or `scripts/mac_gui.sh status`). Expect `CV Tailor is stopped.`
4. Only start the app (`cvstart`) if the user wants it running; it opens a browser window. Use `scripts/mac_gui.sh start --no-browser` (`-NoBrowser` on Windows) for a check that should not open a browser, then `curl -s http://127.0.0.1:<port>/health` and stop it again.
5. Do not print `.env` contents, and do not edit the user's `~/.zshrc` or `$PROFILE` by hand: the installer manages its own marked block and leaves every other line alone.
