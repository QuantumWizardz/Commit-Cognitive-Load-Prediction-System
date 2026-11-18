"""
tests/test_windows_platform.py — the Windows platform layer (agent/platform/windows.py) and the
Windows behaviour of the agent (manual Do Not Disturb, shorter onboarding).

Most tests replace the Windows libraries (win32gui, win32process, win32api, psutil, winotify) and
subprocess.run with small fakes, so they run on any OS. Tests marked `windows_only` use the real
Windows APIs and are skipped elsewhere.
"""

import json
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

from agent import consent
from agent.actions import DND_UNTIL_KEY, MANUAL_DND_OFF_TEXT, AlertFlows, DndController
from agent.platform import windows
from tests.conftest import FakeSystem

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="needs real Windows")


# ---------------------------------------------------------------- fake Windows libraries

class FakeDesktop:
    """
    A pretend Windows desktop: which window is in front, who owns each window,
    each process's .exe, and each .exe's File description.
    """

    def __init__(self, foreground=0, window_owners=None, children=None, exe_paths=None, descriptions=None,
                 access_denied=(), ended=()):
        self.foreground = foreground                 # window handle in front (0 = none)
        self.window_owners = window_owners or {}     # window handle -> process id
        self.children = children or {}               # window handle -> list of child window handles
        self.exe_paths = exe_paths or {}             # process id -> .exe path
        self.descriptions = descriptions or {}       # .exe path -> File description
        self.access_denied = set(access_denied)      # process ids whose .exe path is hidden
        self.ended = set(ended)                      # process ids that no longer exist

    def install(self, monkeypatch):
        """Put fake win32gui, win32process, win32api and psutil modules in place of the real ones."""
        desktop = self

        win32gui = types.ModuleType("win32gui")
        win32gui.GetForegroundWindow = lambda: desktop.foreground

        def enum_child_windows(window, callback, extra):
            for child in desktop.children.get(window, []):
                callback(child, extra)
        win32gui.EnumChildWindows = enum_child_windows
        # Deliberately NO GetWindowText: reading a window title would fail the test (privacy P1/P3).

        win32process = types.ModuleType("win32process")
        win32process.GetWindowThreadProcessId = lambda window: (1, desktop.window_owners[window])

        win32api = types.ModuleType("win32api")

        def get_file_version_info(path, key):
            if path not in desktop.descriptions:
                raise OSError("no version information")      # like pywintypes.error
            if key == "\\VarFileInfo\\Translation":
                return [(0x0409, 0x04B0)]
            assert key == "\\StringFileInfo\\040904b0\\FileDescription"
            return desktop.descriptions[path]
        win32api.GetFileVersionInfo = get_file_version_info

        psutil = types.ModuleType("psutil")

        class NoSuchProcess(Exception):
            pass

        class AccessDenied(Exception):
            pass

        class Process:
            def __init__(self, process_id):
                if process_id in desktop.ended:
                    raise NoSuchProcess(process_id)
                self.process_id = process_id

            def exe(self):
                if self.process_id in desktop.access_denied:
                    raise AccessDenied(self.process_id)
                return desktop.exe_paths[self.process_id]

            def name(self):
                return desktop.exe_paths[self.process_id].split("\\")[-1]

        psutil.NoSuchProcess, psutil.AccessDenied, psutil.Process = NoSuchProcess, AccessDenied, Process

        for name, module in [("win32gui", win32gui), ("win32process", win32process), ("win32api", win32api), ("psutil", psutil)]:
            monkeypatch.setitem(sys.modules, name, module)


@pytest.fixture(autouse=True)
def empty_name_cache():
    """Each test starts with an empty display-name cache."""
    windows.display_name_cache.clear()
    yield
    windows.display_name_cache.clear()


CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
HOST = r"C:\Windows\System32\ApplicationFrameHost.exe"
WHATSAPP = r"C:\Program Files\WindowsApps\5319275A.WhatsAppDesktop_2.0_x64__cv1g1gvanyjgm\WhatsApp.exe"


# ---------------------------------------------------------------- frontmost app

def test_frontmost_app_uses_file_description(monkeypatch):
    FakeDesktop(foreground=100, window_owners={100: 10}, exe_paths={10: CHROME},
                descriptions={CHROME: "Google Chrome"}).install(monkeypatch)
    assert windows.get_frontmost_app() == "Google Chrome"


def test_frontmost_app_falls_back_to_exe_name(monkeypatch):
    path = r"C:\Windows\SystemApps\MicrosoftWindows.Client.CBS_cw5n1h2txyewy\SearchHost.exe"
    FakeDesktop(foreground=100, window_owners={100: 10}, exe_paths={10: path}).install(monkeypatch)
    assert windows.get_frontmost_app() == "SearchHost"


def test_empty_description_falls_back_to_exe_name(monkeypatch):
    path = r"C:\Tools\WidgetBoard.exe"
    FakeDesktop(foreground=100, window_owners={100: 10}, exe_paths={10: path}, descriptions={path: "   "}).install(monkeypatch)
    assert windows.get_frontmost_app() == "WidgetBoard"


def test_description_ending_in_exe_is_trimmed(monkeypatch):
    # The lock screen's File description really is "LockApp.exe"; config/ignored_apps lists "LockApp".
    path = r"C:\Windows\SystemApps\Microsoft.LockApp_cw5n1h2txyewy\LockApp.exe"
    FakeDesktop(foreground=100, window_owners={100: 10}, exe_paths={10: path}, descriptions={path: "LockApp.exe"}).install(monkeypatch)
    assert windows.get_frontmost_app() == "LockApp"


def test_every_screen_saver_has_one_name(monkeypatch):
    path = r"C:\Windows\System32\Bubbles.scr"
    FakeDesktop(foreground=100, window_owners={100: 10}, exe_paths={10: path},
                descriptions={path: "Bubbles Screen Saver"}).install(monkeypatch)
    assert windows.get_frontmost_app() == windows.SCREEN_SAVER_NAME


def test_store_app_is_found_behind_application_frame_host(monkeypatch):
    # Child 201 belongs to the host itself; child 202 belongs to the real app.
    FakeDesktop(foreground=100, window_owners={100: 10, 201: 10, 202: 20}, children={100: [201, 202]},
                exe_paths={10: HOST, 20: WHATSAPP},
                descriptions={HOST: "Application Frame Host", WHATSAPP: "WhatsApp"}).install(monkeypatch)
    assert windows.get_frontmost_app() == "WhatsApp"


def test_store_app_without_real_child_keeps_host_name(monkeypatch):
    FakeDesktop(foreground=100, window_owners={100: 10, 201: 10}, children={100: [201]},
                exe_paths={10: HOST}, descriptions={HOST: "Application Frame Host"}).install(monkeypatch)
    assert windows.get_frontmost_app() == "Application Frame Host"


def test_hidden_exe_path_uses_process_name(monkeypatch):
    FakeDesktop(foreground=100, window_owners={100: 10}, exe_paths={10: r"C:\Windows\System32\LogonUI.exe"},
                access_denied={10}).install(monkeypatch)
    assert windows.get_frontmost_app() == "LogonUI"


def test_no_window_or_ended_process_gives_none(monkeypatch):
    FakeDesktop(foreground=0).install(monkeypatch)
    assert windows.get_frontmost_app() is None
    FakeDesktop(foreground=100, window_owners={100: 10}, exe_paths={10: CHROME}, ended={10}).install(monkeypatch)
    assert windows.get_frontmost_app() is None


def test_frontmost_app_errors_never_crash(monkeypatch):
    desktop = FakeDesktop(foreground=100)   # window 100 has no owner -> KeyError inside the lookup
    desktop.install(monkeypatch)
    assert windows.get_frontmost_app() is None


def test_display_names_are_cached(monkeypatch):
    desktop = FakeDesktop(foreground=100, window_owners={100: 10}, exe_paths={10: CHROME}, descriptions={CHROME: "Google Chrome"})
    desktop.install(monkeypatch)
    assert windows.get_frontmost_app() == "Google Chrome"
    desktop.descriptions.clear()            # the file is not read again
    assert windows.get_frontmost_app() == "Google Chrome"


def test_config_knows_the_windows_names(config):
    # The names windows.py produces for the lock screen, screen savers and Commit's own dialogs
    # must be in the lists that keep them out of the app time.
    ignored = config.get("activity.ignored_apps")
    assert "LockApp" in ignored and windows.SCREEN_SAVER_NAME in ignored
    assert "Python" in config.get("activity.commit_apps")
    assert "Zoom Meetings" in config.get("quiet.call_apps")
    assert {"Google Chrome", "Microsoft Edge", "Brave Browser"} <= set(config.get("categoriser.browser_apps"))


def test_window_titles_are_never_read():
    # Privacy P1/P3: the Windows layer must not even call the window-title functions.
    source = Path(windows.__file__).read_text(encoding="utf-8")
    assert "GetWindowText" not in source
    assert "GetWindowText" not in windows.DIALOG_SCRIPT.read_text(encoding="utf-8")


# ---------------------------------------------------------------- dialogs (subprocess replaced)

class FakeRun:
    """Stands in for subprocess.run: records the call and returns a scripted result."""

    def __init__(self, stdout="", returncode=0, error=None):
        self.stdout, self.returncode, self.error = stdout, returncode, error
        self.calls = []

    def __call__(self, command, input, timeout, **kwargs):
        self.calls.append({"command": command, "request": json.loads(input), "timeout": timeout})
        if self.error is not None:
            raise self.error
        return subprocess.CompletedProcess(command, self.returncode, stdout=self.stdout, stderr="")


def use_fake_run(monkeypatch, **kwargs) -> FakeRun:
    fake = FakeRun(**kwargs)
    monkeypatch.setattr(windows.subprocess, "run", fake)
    return fake


def answer_line(answer) -> str:
    return json.dumps({"answer": answer}) + "\n"


def test_ask_sends_request_and_returns_clicked_button(monkeypatch):
    fake = use_fake_run(monkeypatch, stdout=answer_line("Yes"))
    assert windows.ask("Turn on DND?", ["Not now", "Yes"], default_button="Yes", timeout_seconds=30) == "Yes"
    call = fake.calls[0]
    assert call["command"][1].endswith("windows_dialog.py")
    assert call["request"] == {"kind": "ask", "prompt": "Turn on DND?", "buttons": ["Not now", "Yes"],
                               "default_button": "Yes", "title": "Commit", "timeout_seconds": 30}
    assert call["timeout"] == 30 + windows.PROCESS_GRACE_SECONDS


def test_ask_default_button_is_the_last_one(monkeypatch):
    fake = use_fake_run(monkeypatch, stdout=answer_line(None))
    assert windows.ask("Question", ["No", "Yes"]) is None
    assert fake.calls[0]["request"]["default_button"] == "Yes"


def test_ask_emoji_answer_round_trip(monkeypatch):
    # windows_dialog.py prints ASCII-only JSON, so 👍 arrives as \ud83d\udc4d.
    use_fake_run(monkeypatch, stdout=json.dumps({"answer": "👍"}, ensure_ascii=True))
    assert windows.ask("Was this alert right?", ["👎", "👍"]) == "👍"


def test_ask_ignores_answers_that_are_not_buttons(monkeypatch):
    use_fake_run(monkeypatch, stdout=answer_line("Something else"))
    assert windows.ask("Question", ["No", "Yes"]) is None


def test_dialog_timeout_returns_none(monkeypatch):
    use_fake_run(monkeypatch, error=subprocess.TimeoutExpired("pythonw", 40))
    assert windows.ask("Question", ["No", "Yes"], timeout_seconds=30) is None
    assert windows.choose("Pick", ["1", "2"]) is None
    assert windows.ask_text("Type") is None


def test_dialog_failures_return_none(monkeypatch):
    use_fake_run(monkeypatch, error=OSError("pythonw missing"))
    assert windows.ask("Question", ["OK"]) is None
    use_fake_run(monkeypatch, stdout=answer_line("OK"), returncode=1)
    assert windows.ask("Question", ["OK"]) is None
    use_fake_run(monkeypatch, stdout="Traceback: something broke")
    assert windows.ask("Question", ["OK"]) is None


def test_ask_text_returns_text_and_hides_secrets(monkeypatch):
    fake = use_fake_run(monkeypatch, stdout=answer_line("sk-secret"))
    assert windows.ask_text("API key", hidden=True, timeout_seconds=60) == "sk-secret"
    assert fake.calls[0]["request"]["hidden"] is True
    assert fake.calls[0]["request"]["kind"] == "ask_text"


def test_ask_text_cancel_returns_none(monkeypatch):
    use_fake_run(monkeypatch, stdout=answer_line(None))
    assert windows.ask_text("Pairing token", default_text="abc") is None


def test_choose_returns_only_listed_items(monkeypatch):
    fake = use_fake_run(monkeypatch, stdout=answer_line("Snooze 30 min"))
    items = ["Take a break", "Snooze 30 min"]
    assert windows.choose("Break?", items) == "Snooze 30 min"
    assert fake.calls[0]["request"]["items"] == items
    use_fake_run(monkeypatch, stdout=answer_line("Not an item"))
    assert windows.choose("Break?", items) is None


def test_parse_dialog_output():
    assert windows.parse_dialog_output('{"answer": "Yes"}\n') == {"answer": "Yes"}
    assert windows.parse_dialog_output('warning line\n{"answer": null}\n\n') == {"answer": None}
    assert windows.parse_dialog_output("") is None
    assert windows.parse_dialog_output("[1, 2]") is None
    assert windows.parse_dialog_output("not json") is None


# ---------------------------------------------------------------- notifications, links, shortcuts

def test_toast_text_escapes_powershell_and_xml():
    assert windows.toast_text('Costs $5 and `x` "quoted" ]]>') == 'Costs `$5 and ``x`` `"quoted`" ]] >'
    assert windows.toast_text("Plain text → fine") == "Plain text → fine"


def test_notify_uses_winotify_and_never_crashes(monkeypatch):
    shown = []

    class Notification:
        def __init__(self, app_id, title, msg):
            self.fields = (app_id, title, msg)

        def show(self):
            shown.append(self.fields)

    monkeypatch.setitem(sys.modules, "winotify", types.SimpleNamespace(Notification=Notification))
    windows.notify("Commit", "Break over. $1")
    assert shown == [("Commit", "Commit", "Break over. `$1")]

    class BrokenNotification(Notification):
        def show(self):
            raise OSError("powershell.exe not found")

    monkeypatch.setitem(sys.modules, "winotify", types.SimpleNamespace(Notification=BrokenNotification))
    windows.notify("Commit", "Hello")   # logged, not raised


def test_open_url_falls_back_to_browser(monkeypatch):
    started, browsed = [], []
    monkeypatch.setattr(windows.os, "startfile", started.append, raising=False)
    monkeypatch.setattr(windows.webbrowser, "open", browsed.append)
    windows.open_dnd_settings()
    assert started == ["ms-settings:notifications"] and browsed == []

    def no_program(url):
        raise OSError("No application is associated")
    monkeypatch.setattr(windows.os, "startfile", no_program, raising=False)
    windows.open_url("file:///C:/Commit/docs/PRIVACY.md")
    assert browsed == ["file:///C:/Commit/docs/PRIVACY.md"]


def test_shortcuts_and_flags():
    assert windows.run_shortcut("Commit Focus On") is False
    assert windows.shortcut_exists("Commit Focus On") is False
    assert windows.SUPPORTS_DND_CONTROL is False
    assert windows.NEEDS_PERMISSION_SETUP is False


# ---------------------------------------------------------------- manual Do Not Disturb (agent/actions.py)

def test_manual_dnd_asks_user_and_reminds_later(storage, config):
    system = FakeSystem(answers=["Open settings"], windows=True)
    dnd = DndController(system, storage, config)
    assert dnd.turn_on() is False                    # Commit did not switch DND itself
    assert system.shortcuts_run == []
    assert "Please turn on Do Not Disturb" in system.notifications[0]
    assert system.opened == ["dnd_settings"]
    assert storage.get_setting(DND_UNTIL_KEY) > time.time()

    dnd.turn_off()                                   # the time is up
    minutes = config.get("dnd.duration_minutes")
    assert system.questions == [MANUAL_DND_OFF_TEXT.format(minutes=minutes)]
    assert system.opened == ["dnd_settings", "dnd_settings"]
    assert storage.get_setting(DND_UNTIL_KEY) is None
    assert system.shortcuts_run == []


def test_manual_dnd_quiet_when_quitting(storage, config):
    system = FakeSystem(windows=True)
    dnd = DndController(system, storage, config)
    dnd.turn_on()
    dnd.turn_off(announce=False)
    assert system.questions == []                    # no reminder dialog while Commit quits


def test_manual_dnd_flow_records_answer_without_shortcuts(storage, config):
    system = FakeSystem(answers=["Yes", "👍"], windows=True)
    answers = []
    flows = AlertFlows(system, storage, config, DndController(system, storage, config), record_answer=lambda *a: answers.append(a[:2]))
    flows.dnd_flow("test reason")
    assert answers == [("dnd", "yes")]
    assert system.shortcuts_run == []
    assert storage.execute("SELECT action, feedback FROM alerts")[0] == ("yes", "up")


# ---------------------------------------------------------------- Windows onboarding (agent/consent.py)

def test_windows_onboarding_skips_permissions_and_shortcuts(storage, config):
    system = FakeSystem(windows=True, answers=[
        "Continue",                                   # welcome
        "I agree", "Yes", "Yes", "No", "Yes",         # five consent switches
        "Open settings", "Continue",                  # manual Do Not Disturb explanation
    ])
    assert consent.run_onboarding(system, storage, config)
    assert system.questions[-1] == consent.MANUAL_DND_TEXT
    assert not any("macOS permissions" in question for question in system.questions)
    assert not any("Shortcuts" in question for question in system.questions)
    assert system.opened == ["dnd_settings"]
    assert system.shortcuts_run == []
    assert consent.has_valid_consent(storage)


def test_dnd_setup_menu_item_per_os(config):
    windows_system = FakeSystem(windows=True, answers=["Continue"])
    consent.dnd_setup(windows_system, config, 1)
    assert windows_system.questions == [consent.MANUAL_DND_TEXT]

    mac_system = FakeSystem(answers=["Continue"])
    consent.dnd_setup(mac_system, config, 1)
    assert "Shortcuts" in mac_system.questions[0]


# ---------------------------------------------------------------- real Windows

@windows_only
def test_real_platform_module_is_windows():
    from agent.platform import system
    assert system is windows


@windows_only
def test_real_python_is_named_python():
    # The dialogs run in pythonw.exe; activity.commit_apps relies on this name to never count them.
    assert windows.display_name_for_exe(windows.pythonw_executable()) == "Python"
    assert windows.get_frontmost_app() is None or isinstance(windows.get_frontmost_app(), str)


@windows_only
def test_real_dialog_closes_itself_after_timeout():
    # Shows a real Tk window for about one second.
    start = time.time()
    assert windows.ask("Commit test dialog — it closes by itself.", ["OK"], timeout_seconds=1) is None
    assert time.time() - start < 1 + windows.PROCESS_GRACE_SECONDS
