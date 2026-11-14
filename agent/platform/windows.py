"""
agent/platform/windows.py — everything that is specific to Windows (README section 11, Phase 4).

Why this file exists: the rest of the agent calls these functions and never talks to Windows
directly. They have the same names, inputs and "nothing happened" results as macos.py.

Functions:
    get_frontmost_app()            display name of the program in front, e.g. "Google Chrome"
    notify(title, message)         toast notification (winotify)
    ask(prompt, buttons, ...)      dialog with buttons, closes itself after a timeout
    ask_text(prompt, ...)          dialog with a text field (optionally hidden, for secrets)
    choose(prompt, items, ...)     pick one item from a list, closes itself after a timeout
    run_shortcut(name)             always False: Windows has no Shortcuts app (see below)
    shortcut_exists(name)          always False
    open_url(url)                  open a web page, a file or an ms-settings: page
    open_privacy_settings(pane)    open Settings → Privacy & security
    open_dnd_settings()            open Settings → System → Notifications (Do not disturb)  [Windows only]

Flags read by the rest of the agent:
    SUPPORTS_DND_CONTROL    False: Windows has no public API for apps to switch Do Not Disturb on or
                            off, so Commit asks the user to do it (actions.DndController).
    NEEDS_PERMISSION_SETUP  False: Windows needs no Accessibility / Input Monitoring permissions.
    KEYCHAIN_NAME           where keyring keeps the API key on this OS (shown to the user).

Privacy (P1/P3): window titles are NEVER read. We only look at which PROGRAM owns the window in
front (its .exe file) and read that program's name from the file's version information.

Errors never crash the agent: functions log the problem and return a "nothing happened" value.
The pywin32 / psutil / winotify imports are inside the functions, so this file can be imported
(and tested) on any OS.
"""

from __future__ import annotations

import json
import logging
import ntpath
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

log = logging.getLogger(__name__)

SUPPORTS_DND_CONTROL = False
NEEDS_PERMISSION_SETUP = False
KEYCHAIN_NAME = "Windows Credential Manager"

DIALOG_TITLE = "Commit"

# The script that draws one Tk dialog in its own process (see windows_dialog.py).
DIALOG_SCRIPT = Path(__file__).with_name("windows_dialog.py")

# Extra seconds we wait for the dialog process after the dialog's own timeout
# (starting Python and Tk takes a moment).
PROCESS_GRACE_SECONDS = 10

# Start helper processes without flashing a console window. (The constant only exists on Windows.)
NO_WINDOW_FLAG = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Name shown in the toast header. Plain letters only (winotify does not allow special characters).
NOTIFICATION_APP_ID = "Commit"

# Settings pages (ms-settings: links open the Windows Settings app).
NOTIFICATIONS_SETTINGS_URL = "ms-settings:notifications"   # has the "Do not disturb" switch
PRIVACY_SETTINGS_URL = "ms-settings:privacy"

# Store (UWP) apps run inside this host program; the real app is a child window of another process.
UWP_HOST_EXE = "applicationframehost.exe"

# Every screen saver (*.scr) is reported under this one name, so one entry in
# activity.ignored_apps covers them all.
SCREEN_SAVER_SUFFIX = ".scr"
SCREEN_SAVER_NAME = "Screen saver"

EXE_SUFFIX = ".exe"

# Display name of each program we have already looked up: {exe path: name}.
# Reading version information from disk every 5 seconds would be wasteful.
display_name_cache: dict[str, str] = {}


# ---------------------------------------------------------------- frontmost app helpers

def read_file_description(exe_path: str) -> str | None:
    """
    Read the "File description" from a program's version information.
    This is the friendly name Task Manager shows, e.g. "Google Chrome" or "Microsoft PowerPoint".

    In:  full path of an .exe file.
    Out: the description (trimmed), or None if the file has none or cannot be read.
    """
    try:
        import win32api

        translations = win32api.GetFileVersionInfo(exe_path, "\\VarFileInfo\\Translation")
        for language, codepage in translations:
            key = f"\\StringFileInfo\\{language:04x}{codepage:04x}\\FileDescription"
            description = win32api.GetFileVersionInfo(exe_path, key)
            if description and description.strip():
                return description.strip()
    except Exception:  # pywin32 raises pywintypes.error for files without version info; never crash
        return None
    return None


def remove_exe_suffix(name: str) -> str:
    """Drop a trailing ".exe" (any case): "LockApp.exe" → "LockApp"."""
    if name.lower().endswith(EXE_SUFFIX):
        return name[: -len(EXE_SUFFIX)]
    return name


def display_name_for_exe(exe_path: str) -> str:
    """
    The name we store for a program.

    In:  the program's .exe path (or just its file name, if the path could not be read).
    Out: its File description (e.g. "Visual Studio Code"); if it has none, the file name without
         ".exe" (e.g. "SearchHost"); "Screen saver" for any screen saver.
    Why: these are the same names macOS gives most apps, so the existing app_categories,
         browser_apps and call_apps lists keep working.
    """
    if exe_path in display_name_cache:
        return display_name_cache[exe_path]
    file_name = ntpath.basename(exe_path)   # ntpath: Windows-style paths, also in tests on other OSes
    if file_name.lower().endswith(SCREEN_SAVER_SUFFIX):
        name = SCREEN_SAVER_NAME
    else:
        name = remove_exe_suffix(read_file_description(exe_path) or file_name)
    display_name_cache[exe_path] = name
    return name


def process_id_of_window(window: int) -> int:
    """The id of the process that owns a window (handle)."""
    import win32process

    _thread_id, process_id = win32process.GetWindowThreadProcessId(window)
    return process_id


def exe_path_of_process(process_id: int) -> str | None:
    """
    The .exe path of a process.

    In:  a process id.
    Out: the full path; just the file name if Windows hides the path from us
         (some system processes); None if the process has already ended.
    """
    import psutil

    try:
        process = psutil.Process(process_id)
        try:
            return process.exe() or process.name()
        except psutil.AccessDenied:
            return process.name()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None


def child_window_process_ids(window: int) -> list[int]:
    """Process ids that own the child windows of a window (used for Store apps)."""
    import win32gui

    process_ids: list[int] = []

    def remember(child_window, _extra):
        process_ids.append(process_id_of_window(child_window))
        return True   # keep going through all children

    try:
        win32gui.EnumChildWindows(window, remember, None)
    except Exception:  # pywintypes.error, e.g. the window closed meanwhile
        pass
    return process_ids


def store_app_exe(host_window: int, host_process_id: int) -> str | None:
    """
    Find the real program behind a Store (UWP) app window.

    Store apps such as Settings or WhatsApp show their window through ApplicationFrameHost.exe;
    the app itself owns a child window from a different process.

    In:  the host window and the host's process id.
    Out: the real app's .exe path, or None if it cannot be found (e.g. the app is suspended).
    """
    for process_id in child_window_process_ids(host_window):
        if process_id != host_process_id:
            return exe_path_of_process(process_id)
    return None


# ---------------------------------------------------------------- dialog helpers

def pythonw_executable() -> str:
    """
    The Python that shows dialogs: pythonw.exe (no console window) next to the running Python.
    Falls back to the running Python itself (the console is still hidden by NO_WINDOW_FLAG).
    """
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return str(pythonw) if pythonw.exists() else sys.executable


def parse_dialog_output(output: str) -> dict | None:
    """
    Read the JSON line printed by windows_dialog.py.

    In:  everything the dialog process printed.
    Out: the dict, e.g. {"answer": "Yes"}, or None if the output is not what we expect.
    """
    lines = [line for line in output.splitlines() if line.strip()]
    if not lines:
        return None
    try:
        reply = json.loads(lines[-1])
    except ValueError:
        return None
    return reply if isinstance(reply, dict) else None


def run_dialog(request: dict, timeout_seconds: float) -> str | None:
    """
    Show one dialog in a separate pythonw process and wait for the answer.

    In:  the request for windows_dialog.py (see that file) and its timeout in seconds.
    Out: the answer text, or None if the dialog was cancelled, timed out or failed.
         If the process does not finish in time, it is killed, which also closes its window.
    Privacy: the request and the answer are never logged (the answer can be an API key).
    """
    request = {**request, "title": DIALOG_TITLE, "timeout_seconds": timeout_seconds}
    try:
        result = subprocess.run(
            [pythonw_executable(), str(DIALOG_SCRIPT)],
            input=json.dumps(request), capture_output=True, text=True,
            timeout=timeout_seconds + PROCESS_GRACE_SECONDS, creationflags=NO_WINDOW_FLAG,
        )
    except subprocess.TimeoutExpired:
        log.info("Dialog did not close by itself and was stopped.")
        return None
    except OSError as error:
        log.warning("Could not start the dialog process: %s", error)
        return None
    if result.returncode != 0:
        log.warning("Dialog process failed (code %s).", result.returncode)
        return None
    reply = parse_dialog_output(result.stdout)
    if reply is None:
        log.warning("Dialog process gave an unreadable answer.")
        return None
    answer = reply.get("answer")
    return answer if isinstance(answer, str) else None


def toast_text(text: str) -> str:
    """
    Make text safe to put in a winotify toast.

    winotify pastes the text into a PowerShell script, inside "double-quoted" strings and an XML
    CDATA block. There a $ would be read as a PowerShell variable, ` as an escape, " could end the
    string, and ]]> would end the CDATA block. We escape the first three with PowerShell's backtick
    and break up the last one.

    In:  any text.  Out: the same text, safe for the toast script.
    """
    text = text.replace("`", "``").replace("$", "`$").replace('"', '`"')
    return text.replace("]]>", "]] >")


# ---------------------------------------------------------------- the platform functions

def get_frontmost_app() -> str | None:
    """
    Display name of the program in front, e.g. "Google Chrome" (never the window title).

    Steps: foreground window → the process that owns it → its .exe → the program's name.
    Store apps are looked up through their host window.

    Out: the name, or None if nothing is in front (e.g. while switching) or it cannot be read.
    """
    try:
        import win32gui

        window = win32gui.GetForegroundWindow()
        if not window:
            return None
        process_id = process_id_of_window(window)
        exe_path = exe_path_of_process(process_id)
        if exe_path is None:
            return None
        if ntpath.basename(exe_path).lower() == UWP_HOST_EXE:
            exe_path = store_app_exe(window, process_id) or exe_path
        return display_name_for_exe(exe_path)
    except Exception as error:  # pywin32 errors have several types; never crash the tracker
        log.warning("Could not read the frontmost app: %s", error)
        return None


def notify(title: str, message: str) -> None:
    """Show a toast notification. Returns at once (winotify starts PowerShell in the background), never raises."""
    try:
        from winotify import Notification

        Notification(app_id=NOTIFICATION_APP_ID, title=toast_text(title), msg=toast_text(message)).show()
    except Exception as error:  # winotify or PowerShell missing; never crash
        log.warning("Could not show a notification: %s", error)


def ask(prompt: str, buttons: list[str], default_button: str | None = None, timeout_seconds: int = 30) -> str | None:
    """
    Show a dialog with buttons.

    In:  the question, button labels (left to right), the default button, timeout.
    Out: the label of the clicked button, or None if the dialog timed out, was closed or failed.
    """
    request = {"kind": "ask", "prompt": prompt, "buttons": buttons, "default_button": default_button or buttons[-1]}
    answer = run_dialog(request, timeout_seconds)
    return answer if answer in buttons else None


def ask_text(prompt: str, default_text: str = "", hidden: bool = False, timeout_seconds: int = 30) -> str | None:
    """
    Dialog with a text field (used to show the pairing token and to type an API key).

    In:  the message, the text already in the field, hidden=True for secrets (shows dots), timeout.
    Out: the text when OK was pressed, or None (Cancel / timeout). The text is never logged.
    """
    request = {"kind": "ask_text", "prompt": prompt, "default_text": default_text, "hidden": hidden}
    return run_dialog(request, timeout_seconds)


def choose(prompt: str, items: list[str], timeout_seconds: int = 30) -> str | None:
    """
    Let the user pick one item from a list (used when more than 3 answers are possible).

    In:  the question, the items, timeout.
    Out: the chosen item, or None if cancelled / timed out.
    """
    answer = run_dialog({"kind": "choose", "prompt": prompt, "items": items}, timeout_seconds)
    return answer if answer in items else None


def run_shortcut(name: str) -> bool:
    """
    macOS runs Shortcuts here to switch Do Not Disturb. Windows has no equivalent public API,
    so this always answers False. The agent checks SUPPORTS_DND_CONTROL and asks the user instead.
    """
    log.info("Shortcuts are not available on Windows (%r was not run).", name)
    return False


def shortcut_exists(name: str) -> bool:
    """Always False: there are no Shortcuts on Windows."""
    return False


def open_url(url: str) -> None:
    """
    Open a web page, a file:// link (privacy policy, PDF report) or an ms-settings: page
    with its default program. If Windows has no program for it (e.g. .md files), try the browser.
    """
    try:
        os.startfile(url)
        return
    except (OSError, AttributeError) as error:   # AttributeError: os.startfile only exists on Windows
        log.info("No default program opened %s (%s); trying the web browser.", url, error)
    try:
        webbrowser.open(url)
    except Exception as error:  # webbrowser can raise several error types; never crash
        log.warning("Could not open %s: %s", url, error)


def open_privacy_settings(pane: str) -> None:
    """
    macOS opens Accessibility / Input Monitoring here. Windows needs neither permission
    (NEEDS_PERMISSION_SETUP is False, so onboarding skips this step); if it is called anyway,
    open Settings → Privacy & security.

    In:  the macOS pane name (ignored).
    """
    open_url(PRIVACY_SETTINGS_URL)


def open_dnd_settings() -> None:
    """Open Settings → System → Notifications, where the user switches "Do not disturb" on or off."""
    open_url(NOTIFICATIONS_SETTINGS_URL)
