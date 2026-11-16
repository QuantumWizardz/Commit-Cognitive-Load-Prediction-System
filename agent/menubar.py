"""
agent/menubar.py — the macOS menu-bar icon (README module M1.10), built with rumps.

Title shows the state: Calm / Interrupted / Pressured / Paused / Learning.
Menu: Current load score · Pause tracking · Resume · Open dashboard · Settings ▸ ·
      Delete all my data · Quit.

What each item does lives in menu_actions.py (shared with the Windows tray icon, tray.py);
this file only builds the rumps menu and connects the items to those actions.
The menu runs on the main thread. Long work (dialogs, the minute loop) happens elsewhere.
"""

from __future__ import annotations

import rumps
from PyObjCTools import AppHelper

from agent.menu_actions import CATEGORISER_MODES, MenuActions
from agent.platform import system

REFRESH_SECONDS = 5   # how often the title and load score are updated


class CommitMenuBar(rumps.App):
    """The menu-bar app. All actions call methods of MenuActions (and so of the CommitAgent)."""

    def __init__(self, agent):
        super().__init__("Commit", title="Commit", quit_button=None)
        self.agent = agent
        self.actions = MenuActions(agent, system)
        # The dashboard's "Delete all my data" runs on a server thread; the app must quit on the main thread.
        self.agent.request_quit = lambda: AppHelper.callAfter(rumps.quit_application)

        self.load_item = rumps.MenuItem("Current load score: –")
        self.pause_item = rumps.MenuItem("Pause tracking", callback=self.on_pause)
        self.resume_item = rumps.MenuItem("Resume", callback=self.on_resume)
        self.dnd_ask_item = rumps.MenuItem("Do Not Disturb: ask first", callback=self.on_dnd_ask)
        self.dnd_auto_item = rumps.MenuItem("Do Not Disturb: always automatic", callback=self.on_dnd_auto)
        self.checkins_item = rumps.MenuItem("Load check-ins", callback=self.on_toggle_checkins)

        # Website categories: one checkable item per categoriser mode.
        self.mode_items = {}
        categories_menu = rumps.MenuItem("Website categories")
        for mode, label in CATEGORISER_MODES:
            item = rumps.MenuItem(label, callback=self.on_categoriser_mode)
            self.mode_items[mode] = item
            categories_menu.add(item)
        for item in [
            None,
            rumps.MenuItem("AI model…", callback=self.on_model_settings),
            rumps.MenuItem("Set API key…", callback=self.on_set_api_key),
            rumps.MenuItem("Test AI connection", callback=self.on_test_ai),
        ]:
            categories_menu.add(item if item is not None else rumps.separator)

        settings_menu = rumps.MenuItem("Settings")
        for item in [
            self.dnd_ask_item,
            self.dnd_auto_item,
            self.checkins_item,
            None,
            categories_menu,
            rumps.MenuItem("Extension pairing token…", callback=self.on_pairing_token),
            None,
            rumps.MenuItem("Re-run calibration", callback=self.on_recalibrate),
            rumps.MenuItem("Consent choices…", callback=self.on_consent),
            rumps.MenuItem("Do Not Disturb setup…", callback=self.on_dnd_setup),
            rumps.MenuItem("Privacy policy", callback=self.on_privacy_policy),
        ]:
            settings_menu.add(item if item is not None else rumps.separator)

        self.menu = [
            self.load_item,
            None,
            self.pause_item,
            self.resume_item,
            rumps.MenuItem("Open dashboard", callback=self.on_open_dashboard),
            rumps.MenuItem("Weekly report (PDF)", callback=self.on_weekly_report),
            settings_menu,
            None,
            rumps.MenuItem("Delete all my data", callback=self.on_delete),
            rumps.MenuItem("Quit", callback=self.on_quit),
        ]
        self.timer = rumps.Timer(self.refresh, REFRESH_SECONDS)
        self.timer.start()
        self.refresh(None)

    # ------------------------------------------------------------ display

    def refresh(self, _sender) -> None:
        """Update the title, load score, and which items are enabled/checked."""
        self.title = self.actions.state_title()
        self.load_item.title = self.actions.load_score_text()

        paused = self.actions.is_paused()
        # rumps shows an item greyed out when it has no callback.
        self.pause_item.set_callback(None if paused else self.on_pause)
        self.resume_item.set_callback(self.on_resume if paused else None)

        auto = self.actions.dnd_is_automatic()
        self.dnd_ask_item.state = int(not auto)
        self.dnd_auto_item.state = int(auto)
        self.checkins_item.state = int(self.actions.checkins_enabled())
        current_mode = self.actions.categoriser_mode()
        for mode, item in self.mode_items.items():
            item.state = int(mode == current_mode)

    # ------------------------------------------------------------ menu callbacks

    def on_pause(self, _sender) -> None:
        self.actions.pause()
        self.refresh(None)

    def on_resume(self, _sender) -> None:
        self.actions.resume()
        self.refresh(None)

    def on_open_dashboard(self, _sender) -> None:
        self.actions.open_dashboard()

    def on_dnd_ask(self, _sender) -> None:
        self.actions.set_dnd_mode("ask")
        self.refresh(None)

    def on_dnd_auto(self, _sender) -> None:
        self.actions.set_dnd_mode("auto")
        self.refresh(None)

    def on_toggle_checkins(self, _sender) -> None:
        self.actions.toggle_checkins()
        self.refresh(None)

    def on_recalibrate(self, _sender) -> None:
        self.actions.recalibrate()
        self.refresh(None)

    def on_consent(self, _sender) -> None:
        """Ask the consent questions again. Withdrawing the required one stops Commit."""
        if self.actions.change_consent():
            self.on_quit(None)
            return
        self.refresh(None)

    def on_dnd_setup(self, _sender) -> None:
        self.actions.dnd_setup()

    def on_privacy_policy(self, _sender) -> None:
        self.actions.open_privacy_policy()

    # ------------------------------------------------------------ Phase 2: websites and report

    def on_weekly_report(self, _sender) -> None:
        self.actions.weekly_report()

    def on_pairing_token(self, _sender) -> None:
        self.actions.show_pairing_token()

    def on_categoriser_mode(self, sender) -> None:
        mode = next(key for key, item in self.mode_items.items() if item is sender)
        self.actions.set_categoriser_mode(mode)
        self.refresh(None)

    def on_model_settings(self, _sender) -> None:
        self.actions.model_settings()

    def on_set_api_key(self, _sender) -> None:
        self.actions.set_api_key()

    def on_test_ai(self, _sender) -> None:
        self.actions.test_ai()

    def on_delete(self, _sender) -> None:
        if self.agent.confirm_and_delete_all_data():
            rumps.quit_application()

    def on_quit(self, _sender) -> None:
        self.agent.quit()
        rumps.quit_application()
