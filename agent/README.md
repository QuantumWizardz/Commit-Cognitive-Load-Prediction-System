# agent/ — the Commit desktop agent (macOS, and Windows from Phase 4)

Runs in the background, counts keyboard/mouse activity (never what you type), detects the working condition
(Calm / Interrupted / Pressured), computes a load score, and offers Do Not Disturb or a short break.

## Run

```bash
# from the project root, once
python3 -m venv venv
source venv/bin/activate          # Windows (PowerShell): venv\Scripts\activate
pip install -r requirements.txt

# start everything
python -m agent.main
```
Windows: see "Phase 4 additions" below and README section 19.8.

The models in `shared/models/` must exist (run the Phase 0 notebooks first).

### First launch
1. Welcome and five separate consent switches (activity counts is required).
2. **Permissions:** System Settings → Privacy & Security → **Accessibility** and **Input Monitoring**:
   add the app that runs Python (Terminal or Visual Studio Code), then restart Commit.
3. **Do Not Disturb Shortcuts:** create "Commit Focus On" and "Commit Focus Off" — see `docs/SHORTCUTS_SETUP.md`.
4. **Calibration:** the menu bar shows "Commit · Learning" for your first 15 active minutes.

## Files

| File | Job |
|---|---|
| `main.py` | Starts everything; Pause / Resume / Delete all data / Quit; shows the menu bar (macOS) or tray icon (Windows) |
| `menubar.py` | macOS menu-bar icon and menu (rumps) |
| `tray.py` | Windows tray icon and the same menu (pystray + Pillow) |
| `menu_actions.py` | What each menu item does, shared by `menubar.py` and `tray.py` |
| `consent.py` | First-launch consent, permissions, Shortcuts setup |
| `logger.py` | Keyboard/mouse **counts** per minute (pynput) |
| `app_tracker.py` | Frontmost app name every 5 s, app switches |
| `feature_builder.py` | Recent minutes → features via `shared/features.py`; activity mode |
| `calibration.py` | Personal baseline from the first 15 active minutes |
| `detector.py` | Condition model + 5-minute smoothing |
| `load_scorer.py` | 0–100 load score + personal calibration from check-ins |
| `personal_model.py` | Personal load-model training, chronological validation and promotion |
| `decisions.py` | Pure rules: when to suggest DND or a break |
| `actions.py` | DND via Shortcuts, alert dialogs, break timer |
| `feedback.py` | 👍/👎 after alerts, 1–5 check-ins |
| `engine.py` | The once-a-minute loop tying it all together |
| `storage.py` | SQLite database (README section 13) |
| `config.py` | `config/default.yaml` + user overrides |
| `keychain.py` | The optional API key in the OS keychain: macOS Keychain / Windows Credential Manager (P8) |
| `platform/macos.py` | All macOS-specific calls (dialogs, notifications, Shortcuts, frontmost app) |
| `platform/windows.py` | All Windows-specific calls, same functions as `macos.py` (frontmost app, toasts, dialogs, settings pages) |
| `platform/windows_dialog.py` | One Tk dialog, run in its own `pythonw` process by `windows.py` |

## Where things are stored
- Database: `~/Library/Application Support/Commit/commit.db` (Windows: `%LOCALAPPDATA%\Commit\Commit\commit.db`)
- Debug log (counts and errors only, never typed text): `~/Library/Logs/Commit/commit.log`
  (Windows: `%LOCALAPPDATA%\Commit\Commit\Logs\commit.log`)

## Automatic personal learning

The load predictor now learns from this user's real 1–5 check-ins and the
normalised activity features in the preceding 15 minutes. One check-in is one
training example. Condition predictions and alert thumbs-up/down are not load
labels, and the condition model remains the exported SWELL model.

With `load.personal_learning_enabled: true` (default), the existing minute loop
automatically attempts training when new check-ins arrive, at most once per day.
At least 20 matched check-ins are required. The earliest 70% fit a regularised
logistic model and a training-only scaler; later windows validate it, with at
least six fresh check-ins and at least two examples per class in both portions.
Overlapping windows at the split are excluded. With few labels, one class, or
insufficient fresh validation, the predictor keeps collecting data.

High load means above the training ratings' median. The threshold is retained
across promoted versions to preserve label meaning. A candidate replaces the
current predictor only if validation balanced accuracy improves by at least two
percentage points and Brier loss improves, against both the current predictor
and a training-prevalence baseline. These checks reduce regressions; they do not
guarantee better future performance. Validation rows are not used to fit the
promoted model. Subsequent attempts use newer validation feedback.

Personal coefficients, scaler, threshold and validation diagnostics persist as
JSON settings (`load_personal_model_v1`, `load_personal_training_status`) in this
user's local database. Generic shared model files are never overwritten. The
scorer uses a validated personal model automatically after promotion, including
after app restarts; otherwise it uses the generic model or pre-existing legacy
calibration. The existing condition boost still applies afterwards.

Set `load.personal_learning_enabled` to false to use the generic/legacy predictor
and stop personal fitting. **Re-run calibration** resets the personal model and
excludes older feature windows, whose normalisation used the old baseline.
Training uses records within the configured retention period. No training data
is uploaded or mixed between users. Restart the agent to load these code changes.

## Phase 2 additions
`main.py` also starts the local server (`server/`) for the Chrome extension. Menu bar:
**Weekly report (PDF)**, **Settings → Website categories** (Off / Rules only / Local AI / My own API key,
AI model…, Set API key…, Test AI connection) and **Settings → Extension pairing token…**.
The engine records Chrome time without extension heartbeats as "Miscellaneous" (e.g. incognito),
never interrupts while a Google Meet tab is in front, and saves the weekly PDF every Monday
(`~/Library/Application Support/Commit/reports/`).

## Phase 3 additions
**Open dashboard** opens `http://127.0.0.1:8765/` (build it first: see `dashboard/README.md`). All settings —
quiet hours, check-in frequency, retention, categoriser, API key, private websites, consent — are in the
dashboard's Settings page. `CommitAgent` gives the API its controls: status, pause/resume, re-run calibration,
and delete all data (then the app quits).

## Phase 4 additions (Windows)
`agent/platform/__init__.py` loads `platform/windows.py` on Windows. `main.py` shows the **tray icon** (`tray.py`)
instead of the menu bar. Right-click it for the same menu; left-click opens the dashboard. Each OS's GUI library is
imported only on that OS.

- **First launch** has no permission or Shortcuts steps (`system.NEEDS_PERMISSION_SETUP` is False). Instead, one screen
  explains manual Do Not Disturb and priority notifications.
- **Frontmost app**: the program's File description (e.g. "Google Chrome"), never the window title. Store apps are
  found behind ApplicationFrameHost, and every screen saver is called "Screen saver".
- **Do Not Disturb**: Windows has no API for it (`system.SUPPORTS_DND_CONTROL` is False). `actions.DndController`
  asks you to turn it on, opens Settings → System → Notifications, and shows a reminder dialog when the time is up.
- **Dialogs** are small Tk windows in a separate `pythonw` process (JSON in and out). They close themselves after the
  timeout and ignore keys for their first second.

Limits: README section 11.2.

## Tests
`pytest` from the project root. `tests/test_engine.py` runs the real models end to end with simulated minutes.
