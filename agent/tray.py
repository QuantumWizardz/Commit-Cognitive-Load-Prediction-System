"""
agent/tray.py — the Windows tray icon (README module M1.10 and section 11), built with pystray.

The Windows version of menubar.py, with the same menu:
    Current load score · Pause tracking · Resume · Open dashboard · Weekly report (PDF) · Settings ▸ ·
    Delete all my data · Quit
The icon's dot shows the state (Calm / Interrupted / Pressured / Paused / Learning), and hovering
shows it as text. A left click opens the dashboard.

What each item does lives in menu_actions.py (shared with the macOS menu bar).

Threads: pystray runs menu clicks on the tray's own thread, and the menu stays frozen until a click
handler returns. So quick actions (pause, switches) run directly, while actions that show dialogs
run on a background thread, one at a time.
"""

from __future__ import annotations

import logging
import threading
from typing import Callable

import pystray
from PIL import Image, ImageDraw

from agent.menu_actions import CATEGORISER_MODES, MenuActions
from agent.platform import system

log = logging.getLogger(__name__)

REFRESH_SECONDS = 5           # how often the icon, tooltip and load score are updated

# Icon drawing: a black circle with a coloured dot (colours from the dashboard design, README 10.3).
ICON_SIZE_PIXELS = 64         # pystray scales it to the tray size
ICON_BACKGROUND = "#111111"   # black, like the dashboard's buttons
DOT_INSET_PIXELS = 18         # distance from the icon edge to the coloured dot
STATE_COLOURS = {
    "Calm": "#8BD49A",          # light green (Neutral)
    "Interrupted": "#F5B041",   # amber
    "Pressured": "#E5534B",     # red
    "Learning": "#F3F06A",      # the dashboard's yellow accent
    "Paused": "#9E9E9E",        # grey
}
OTHER_STATE_COLOUR = "#9E9E9E"   # e.g. "Starting"


def make_icon_image(state: str) -> Image.Image:
    """
    Draw the tray icon for a state.

    In:  the state name, e.g. "Calm".
    Out: a square RGBA image: a black circle with a dot in the state's colour.
    """
    image = Image.new("RGBA", (ICON_SIZE_PIXELS, ICON_SIZE_PIXELS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((0, 0, ICON_SIZE_PIXELS - 1, ICON_SIZE_PIXELS - 1), fill=ICON_BACKGROUND)
    dot_end = ICON_SIZE_PIXELS - 1 - DOT_INSET_PIXELS
    draw.ellipse((DOT_INSET_PIXELS, DOT_INSET_PIXELS, dot_end, dot_end), fill=STATE_COLOURS.get(state, OTHER_STATE_COLOUR))
    return image


class CommitTray:
    """The tray icon and its menu. All actions call methods of MenuActions (and so of the CommitAgent)."""

    def __init__(self, agent):
        self.agent = agent
        self.actions = MenuActions(agent, system)
        self.dialog_lock = threading.Lock()      # only one dialog action at a time
        self.refresh_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.shown_view: tuple | None = None     # what the icon and menu show now (see current_view)

        state = agent.engine.status["state"]
        self.icon = pystray.Icon("Commit", make_icon_image(state), self.actions.state_title(), menu=self.build_menu())
        # The dashboard's "Delete all my data" runs on a server thread. icon.stop() is safe from any thread.
        self.agent.request_quit = self.icon.stop

    # ------------------------------------------------------------ the menu

    def build_menu(self) -> pystray.Menu:
        """
        The menu, built once. Texts, ticks and greyed-out items are functions, which pystray
        reads again each time refresh() calls icon.update_menu().
        """
        item, separator = pystray.MenuItem, pystray.Menu.SEPARATOR

        categories_menu = pystray.Menu(
            *[item(label, self.in_background(lambda chosen=mode: self.actions.set_categoriser_mode(chosen)),
                   checked=lambda _item, chosen=mode: self.actions.categoriser_mode() == chosen, radio=True)
              for mode, label in CATEGORISER_MODES],
            separator,
            item("AI model…", self.in_background(self.actions.model_settings)),
            item("Set API key…", self.in_background(self.actions.set_api_key)),
            item("Test AI connection", self.in_background(self.actions.test_ai)),
        )
        settings_menu = pystray.Menu(
            item("Do Not Disturb: ask first", self.quick(lambda: self.actions.set_dnd_mode("ask")),
                 checked=lambda _item: not self.actions.dnd_is_automatic(), radio=True),
            item("Do Not Disturb: always automatic", self.quick(lambda: self.actions.set_dnd_mode("auto")),
                 checked=lambda _item: self.actions.dnd_is_automatic(), radio=True),
            item("Load check-ins", self.quick(self.actions.toggle_checkins),
                 checked=lambda _item: self.actions.checkins_enabled()),
            separator,
            item("Website categories", categories_menu),
            item("Extension pairing token…", self.in_background(self.actions.show_pairing_token)),
            separator,
            item("Re-run calibration", self.quick(self.actions.recalibrate)),
            item("Consent choices…", self.in_background(self.change_consent)),
            item("Do Not Disturb setup…", self.in_background(self.actions.dnd_setup)),
            item("Privacy policy", self.quick(self.actions.open_privacy_policy)),
        )
        return pystray.Menu(
            item(lambda _item: self.actions.load_score_text(), None, enabled=False),
            separator,
            item("Pause tracking", self.quick(self.actions.pause), enabled=lambda _item: not self.actions.is_paused()),
            item("Resume", self.quick(self.actions.resume), enabled=lambda _item: self.actions.is_paused()),
            item("Open dashboard", self.quick(self.actions.open_dashboard), default=True),   # default = left click
            item("Weekly report (PDF)", self.in_background(self.actions.weekly_report)),
            item("Settings", settings_menu),
            separator,
            item("Delete all my data", self.in_background(self.delete_all_data)),
            item("Quit", self.quit),
        )

    # ------------------------------------------------------------ running actions

    def quick(self, action: Callable[[], None]) -> Callable[[], None]:
        """
        Wrap a fast action (no dialogs) as a menu handler: run it now, then update the menu.
        Errors are logged and never stop the tray (README rule 7).
        """
        def handler() -> None:
            try:
                action()
            except Exception:
                log.exception("Menu action failed; continuing.")
            self.refresh()
        return handler

    def in_background(self, action: Callable[[], None]) -> Callable[[], None]:
        """
        Wrap an action that shows dialogs as a menu handler: run it on a background thread so the
        tray stays responsive. If another dialog action is still open, the click is ignored
        (like the macOS menu bar, which shows one dialog at a time).
        """
        def run() -> None:
            try:
                action()
                self.refresh()
            except Exception:
                log.exception("Menu action failed; continuing.")
            finally:
                self.dialog_lock.release()

        def handler() -> None:
            if not self.dialog_lock.acquire(blocking=False):
                log.info("A Commit dialog is already open; menu click ignored.")
                return
            threading.Thread(target=run, name="tray-action", daemon=True).start()
        return handler

    def change_consent(self) -> None:
        """Ask the consent questions again. Withdrawing the required one stops Commit."""
        if self.actions.change_consent():
            self.quit()

    def delete_all_data(self) -> None:
        """Menu "Delete all my data" (P9): asks first; if deleted, Commit quits."""
        if self.agent.confirm_and_delete_all_data():
            self.stop_event.set()
            self.icon.stop()

    def quit(self) -> None:
        """Stop everything, then remove the tray icon (run() then returns). The icon goes away even if stopping fails."""
        self.stop_event.set()
        try:
            self.agent.quit()
        except Exception:
            log.exception("Stopping Commit failed; quitting anyway.")
        self.icon.stop()

    # ------------------------------------------------------------ display

    def current_view(self) -> tuple:
        """Everything the icon and menu show, so refresh() can tell whether anything changed."""
        return (self.actions.state_title(), self.actions.load_score_text(), self.actions.is_paused(),
                self.actions.dnd_is_automatic(), self.actions.checkins_enabled(), self.actions.categoriser_mode())

    def refresh(self) -> None:
        """
        Update the icon, tooltip and menu, but only when something changed: pystray rebuilds
        the whole menu on update_menu(), which should not happen every few seconds while it is open.
        """
        with self.refresh_lock:
            view = self.current_view()
            if view == self.shown_view:
                return
            self.icon.icon = make_icon_image(self.agent.engine.status["state"])
            self.icon.title = view[0]
            self.icon.update_menu()
            self.shown_view = view

    def refresh_loop(self) -> None:
        """Background thread: refresh every few seconds until the tray stops."""
        while not self.stop_event.wait(REFRESH_SECONDS):
            try:
                self.refresh()
            except Exception:
                log.exception("Tray refresh failed; continuing.")

    def run(self) -> None:
        """Show the tray icon. Blocks until Quit (or delete all data); call it from the main thread."""
        threading.Thread(target=self.refresh_loop, name="tray-refresh", daemon=True).start()
        self.icon.run()
        self.stop_event.set()
