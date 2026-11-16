"""
tests/test_menus.py — the menu actions shared by the macOS menu bar and the Windows tray icon
(agent/menu_actions.py), and checks that both menus are wired to them.

No real menus are shown: the tray tests build the pystray menu without showing the icon (skipped
where pystray is not installed, e.g. macOS), and the menu-bar test uses a small stand-in for rumps
so it also runs on Windows.
"""

import importlib
import sys
import threading
import types

import pytest

from agent import consent, menu_actions
from agent.menu_actions import MenuActions
from tests.conftest import FakeSystem


class FakeEngine:
    def __init__(self):
        self.status = {"state": "Calm", "load_score": 42.4}
        self.paused = False
        self.recalibrated = False

    def restart_calibration(self):
        self.recalibrated = True


class FakeAgent:
    """The parts of CommitAgent (agent/main.py) that the menus use."""

    def __init__(self, storage, config):
        self.storage, self.config = storage, config
        self.engine = FakeEngine()
        self.request_quit = None
        self.calls = []
        self.categoriser = types.SimpleNamespace(test_connection=lambda: (True, "Connected to the model."))

    def pause(self):
        self.engine.paused = True

    def resume(self):
        self.engine.paused = False

    def dashboard_url(self):
        return "http://127.0.0.1:8765/"

    def open_weekly_report(self):
        self.calls.append("weekly_report")

    def confirm_and_delete_all_data(self):
        self.calls.append("delete")
        return True

    def quit(self):
        self.calls.append("quit")


@pytest.fixture
def agent(storage, config):
    consent.save_consent(storage, {"activity_counts": True, "website_tracking": True, "title_local": False,
                                   "title_api": False, "checkins": True})
    return FakeAgent(storage, config)


# ---------------------------------------------------------------- MenuActions

def test_texts_and_pause(agent):
    actions = MenuActions(agent, FakeSystem())
    assert actions.state_title() == "Commit · Calm"
    assert actions.load_score_text() == "Current load score: 42"
    agent.engine.status["load_score"] = None
    assert actions.load_score_text() == "Current load score: –"
    actions.pause()
    assert actions.is_paused()
    actions.resume()
    assert not actions.is_paused()


def test_switches_and_links(agent):
    system = FakeSystem()
    actions = MenuActions(agent, system)
    actions.set_dnd_mode("auto")
    assert actions.dnd_is_automatic()
    assert actions.checkins_enabled()
    actions.toggle_checkins()
    assert not actions.checkins_enabled()
    assert agent.storage.get_setting(consent.CONSENT_KEY)["choices"]["checkins"] is False
    actions.open_dashboard()
    actions.open_privacy_policy()
    assert system.opened[0] == "http://127.0.0.1:8765/" and system.opened[1].endswith("PRIVACY.md")
    actions.recalibrate()
    assert agent.engine.recalibrated and system.notifications == [consent.CALIBRATION_TEXT]


def test_categoriser_mode_needs_consent(agent):
    system = FakeSystem(answers=["No", "Yes"])
    actions = MenuActions(agent, system)
    actions.set_categoriser_mode("rules")      # no consent needed
    assert actions.categoriser_mode() == "rules"
    actions.set_categoriser_mode("local")      # consent refused -> mode unchanged
    assert actions.categoriser_mode() == "rules"
    actions.set_categoriser_mode("local")      # consent given
    assert actions.categoriser_mode() == "local"
    assert agent.storage.get_setting(consent.CONSENT_KEY)["choices"]["title_local"] is True


def test_withdrawing_consent_asks_to_quit(agent):
    actions = MenuActions(agent, FakeSystem(answers=["Quit Commit"]))
    assert actions.change_consent() is True
    assert not consent.has_valid_consent(agent.storage)
    assert MenuActions(agent, FakeSystem(answers=[])).change_consent() is False   # timed out: nothing changes


def test_api_key_message_names_this_os_keychain(agent, monkeypatch):
    saved = []
    monkeypatch.setattr(menu_actions.keychain, "set_api_key", saved.append)
    system = FakeSystem(answers=[], windows=True)
    system.ask_text = lambda prompt, **kwargs: system.questions.append(prompt) or " sk-test "
    MenuActions(agent, system).set_api_key()
    assert saved == ["sk-test"]
    assert "Windows Credential Manager" in system.questions[0]
    assert system.notifications == ["API key saved in the Windows Credential Manager."]


def test_pairing_token_and_ai_test(agent):
    system = FakeSystem(answers=["OK"])
    shown = []
    system.ask_text = lambda prompt, default_text="", **kwargs: shown.append(default_text)
    actions = MenuActions(agent, system)
    actions.show_pairing_token()
    assert shown and len(shown[0]) > 10
    actions.test_ai()
    assert system.questions == ["Connected to the model."]


# ---------------------------------------------------------------- Windows tray (agent/tray.py)

def menu_item(menu, text):
    """Find a pystray menu item by its text (also inside submenus)."""
    for entry in menu.items:
        if entry.text == text:
            return entry
        if entry.submenu:
            found = menu_item(entry.submenu, text)
            if found is not None:
                return found
    return None


# pystray (Windows) registers a window class named after each icon's memory address and only removes
# it when the icon has run. Tests never run the icon, so we keep every test tray alive: a new icon can
# then never reuse an old address (which would fail with "Class already exists").
TRAYS_KEPT_ALIVE = []


@pytest.fixture
def tray(agent, monkeypatch):
    pytest.importorskip("pystray")
    from agent import tray as tray_module

    system = FakeSystem(windows=True)
    monkeypatch.setattr(tray_module, "system", system)
    tray = tray_module.CommitTray(agent)
    tray.system = system
    TRAYS_KEPT_ALIVE.append(tray)
    yield tray
    tray.stop_event.set()
    # Wait for a background action to finish before the test database is closed.
    assert tray.dialog_lock.acquire(timeout=5)


def test_tray_menu_matches_the_menu_bar(tray):
    separator = tray.icon.menu.SEPARATOR
    texts = [entry.text for entry in tray.icon.menu.items if entry is not separator]
    assert texts == ["Current load score: 42", "Pause tracking", "Resume", "Open dashboard",
                     "Weekly report (PDF)", "Settings", "Delete all my data", "Quit"]
    for text in ["Do Not Disturb: ask first", "Load check-ins", "Website categories", "Extension pairing token…",
                 "Re-run calibration", "Consent choices…", "Do Not Disturb setup…", "Privacy policy",
                 "Off", "Rules only", "Local AI (Ollama)", "My own API key", "AI model…", "Set API key…", "Test AI connection"]:
        assert menu_item(tray.icon.menu, text) is not None, text


def test_tray_pause_resume_and_dashboard(tray, agent):
    menu = tray.icon.menu
    assert menu_item(menu, "Pause tracking").enabled and not menu_item(menu, "Resume").enabled
    menu_item(menu, "Pause tracking")(tray.icon)
    assert agent.engine.paused
    assert not menu_item(menu, "Pause tracking").enabled and menu_item(menu, "Resume").enabled
    menu_item(menu, "Resume")(tray.icon)
    assert not agent.engine.paused
    menu_item(menu, "Open dashboard")(tray.icon)
    assert tray.system.opened == ["http://127.0.0.1:8765/"]


def test_tray_switches_show_ticks(tray, agent):
    menu = tray.icon.menu
    menu_item(menu, "Do Not Disturb: always automatic")(tray.icon)
    assert agent.config.get("dnd.mode") == "auto"
    assert menu_item(menu, "Do Not Disturb: always automatic").checked
    assert not menu_item(menu, "Do Not Disturb: ask first").checked


def test_tray_dialog_actions_run_in_background(tray, agent):
    done = threading.Event()
    tray.actions.weekly_report = lambda: (agent.open_weekly_report(), done.set())
    # Rebuild the menu so it uses the replaced action.
    tray.icon.menu = tray.build_menu()
    menu_item(tray.icon.menu, "Weekly report (PDF)")(tray.icon)
    assert done.wait(timeout=5)
    assert agent.calls == ["weekly_report"]


def test_tray_ignores_second_dialog_while_one_is_open(tray):
    started, release = threading.Event(), threading.Event()
    runs = []

    def slow_dialog():
        runs.append(1)
        started.set()
        release.wait(timeout=5)

    handler = tray.in_background(slow_dialog)
    handler()
    assert started.wait(timeout=5)
    handler()                     # ignored: a dialog is already open
    release.set()
    assert runs == [1]


def test_tray_quit_stops_agent_and_icon(tray, agent):
    stopped = []
    tray.icon.stop = lambda: stopped.append(True)
    menu_item(tray.icon.menu, "Quit")(tray.icon)
    assert agent.calls == ["quit"] and stopped == [True]


def test_tray_icon_image_per_state():
    pytest.importorskip("pystray")
    from agent.tray import ICON_SIZE_PIXELS, make_icon_image

    calm, pressured = make_icon_image("Calm"), make_icon_image("Pressured")
    assert calm.size == (ICON_SIZE_PIXELS, ICON_SIZE_PIXELS)
    centre = (ICON_SIZE_PIXELS // 2, ICON_SIZE_PIXELS // 2)
    assert calm.getpixel(centre) != pressured.getpixel(centre)


# ---------------------------------------------------------------- macOS menu bar wiring (agent/menubar.py)

def fake_rumps_modules():
    """Minimal stand-ins for rumps and PyObjCTools, enough to build CommitMenuBar without macOS."""
    rumps = types.ModuleType("rumps")
    rumps.quits = []

    class MenuItem:
        def __init__(self, title, callback=None):
            self.title, self.callback, self.state, self.children = title, callback, 0, []

        def set_callback(self, callback):
            self.callback = callback

        def add(self, item):
            self.children.append(item)

    class App:
        def __init__(self, name, title=None, quit_button=None):
            self.title = title

    class Timer:
        def __init__(self, callback, interval):
            pass

        def start(self):
            pass

    rumps.MenuItem, rumps.App, rumps.Timer, rumps.separator = MenuItem, App, Timer, None
    rumps.quit_application = lambda: rumps.quits.append(True)
    pyobjc_tools = types.ModuleType("PyObjCTools")
    pyobjc_tools.AppHelper = types.SimpleNamespace(callAfter=lambda function, *args: function(*args))
    return rumps, pyobjc_tools


def test_menubar_is_wired_to_the_shared_actions(agent, monkeypatch):
    rumps, pyobjc_tools = fake_rumps_modules()
    monkeypatch.setitem(sys.modules, "rumps", rumps)
    monkeypatch.setitem(sys.modules, "PyObjCTools", pyobjc_tools)
    monkeypatch.delitem(sys.modules, "agent.menubar", raising=False)
    menubar = importlib.import_module("agent.menubar")
    system = FakeSystem()
    monkeypatch.setattr(menubar, "system", system)

    bar = menubar.CommitMenuBar(agent)
    assert bar.title == "Commit · Calm"
    assert bar.load_item.title == "Current load score: 42"
    bar.on_pause(None)
    assert agent.engine.paused and bar.pause_item.callback is None and bar.resume_item.callback is not None
    bar.on_resume(None)
    assert not agent.engine.paused
    bar.on_dnd_auto(None)
    assert bar.dnd_auto_item.state == 1 and bar.dnd_ask_item.state == 0
    bar.on_categoriser_mode(bar.mode_items["rules"])
    assert agent.config.get("categoriser.mode") == "rules" and bar.mode_items["rules"].state == 1
    bar.on_open_dashboard(None)
    assert system.opened == ["http://127.0.0.1:8765/"]
    bar.on_quit(None)
    assert agent.calls == ["quit"] and rumps.quits == [True]
