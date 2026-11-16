"""
agent/menu_actions.py — what each menu item DOES, shared by the macOS menu bar (menubar.py)
and the Windows tray icon (tray.py).

Why this file exists: the two menus look different (rumps vs pystray) but must behave the same.
Keeping the actions here means they are written once, and tests can run them without any GUI.
Nothing in this file is OS-specific: it talks to the OS only through the platform module (`system`).

Actions that show dialogs wait for the user. The menu bar calls them directly; the tray runs
them on a background thread (see tray.py).
"""

from __future__ import annotations

from agent import consent, keychain
from server.app import get_or_create_token

PAIRING_TEXT = ("Copy this pairing token into the Commit Chrome extension "
                "(click the extension's icon → Pairing token → Save).")

# (categoriser mode, menu label), in menu order.
CATEGORISER_MODES = [("off", "Off"), ("rules", "Rules only"), ("local", "Local AI (Ollama)"), ("api", "My own API key")]

# Categoriser modes that need a consent switch first (README 4.1 switches 3 and 4).
MODE_CONSENT_KEYS = {"local": "title_local", "api": "title_api"}


class MenuActions:
    """The menu's actions. Each method calls the running CommitAgent and the platform module."""

    def __init__(self, agent, system):
        """
        In:  the CommitAgent (agent/main.py) and the platform module (agent.platform.system).
        """
        self.agent = agent
        self.system = system

    # ------------------------------------------------------------ what the menu shows

    def state_title(self) -> str:
        """Text for the menu-bar title / tray tooltip, e.g. "Commit · Calm"."""
        return f"Commit · {self.agent.engine.status['state']}"

    def load_score_text(self) -> str:
        """Text for the first (disabled) menu item, e.g. "Current load score: 42"."""
        score = self.agent.engine.status["load_score"]
        return f"Current load score: {score:.0f}" if score is not None else "Current load score: –"

    def is_paused(self) -> bool:
        return self.agent.engine.paused

    def dnd_is_automatic(self) -> bool:
        return self.agent.config.get("dnd.mode") == "auto"

    def categoriser_mode(self) -> str:
        return self.agent.config.get("categoriser.mode")

    def checkins_enabled(self) -> bool:
        """Check-ins run only when switched on AND consented."""
        choices = self.agent.storage.get_setting(consent.CONSENT_KEY, {}).get("choices", {})
        return bool(self.agent.config.get("checkins.enabled") and choices.get("checkins"))

    def timeout(self) -> int:
        """Dialog timeout for menu dialogs (the user opened them, so they get the longer time)."""
        return self.agent.config.get("dialogs.onboarding_timeout_seconds")

    # ------------------------------------------------------------ quick actions (no dialogs)

    def pause(self) -> None:
        self.agent.pause()

    def resume(self) -> None:
        self.agent.resume()

    def open_dashboard(self) -> None:
        self.system.open_url(self.agent.dashboard_url())

    def set_dnd_mode(self, mode: str) -> None:
        """In: "ask" or "auto"."""
        self.agent.config.set("dnd.mode", mode)

    def toggle_checkins(self) -> None:
        """Turning check-ins on also records consent for them (switch 5)."""
        turn_on = not self.checkins_enabled()
        self.agent.config.set("checkins.enabled", turn_on)
        saved = self.agent.storage.get_setting(consent.CONSENT_KEY)
        saved["choices"]["checkins"] = turn_on
        consent.save_consent(self.agent.storage, saved["choices"])

    def recalibrate(self) -> None:
        self.agent.engine.restart_calibration()
        self.system.notify("Commit", consent.CALIBRATION_TEXT)

    def open_privacy_policy(self) -> None:
        self.system.open_url(consent.PRIVACY_POLICY.as_uri())

    def weekly_report(self) -> None:
        self.agent.open_weekly_report()

    # ------------------------------------------------------------ actions with dialogs

    def change_consent(self) -> bool:
        """
        Ask the consent questions again.

        Out: True if the app must quit (the user withdrew the required activity-counts consent).
        """
        choices = consent.ask_consent_choices(self.system, self.timeout())
        if choices is None:
            return False  # timed out: keep the previous choices
        if not choices.get("activity_counts"):
            # Record the withdrawal; next launch starts the consent flow again.
            consent.save_consent(self.agent.storage, choices)
            self.agent.storage.set_setting(consent.ONBOARDING_KEY, False)
            self.system.notify("Commit", "Commit has stopped. Your stored data is kept until you delete it or it expires.")
            return True
        consent.save_consent(self.agent.storage, choices)
        return False

    def dnd_setup(self) -> None:
        """Shortcuts setup (macOS) or the manual Do Not Disturb explanation (Windows)."""
        consent.dnd_setup(self.system, self.agent.config, self.timeout())

    def show_pairing_token(self) -> None:
        """Show the token so the user can copy it into the Chrome extension (README 9.2)."""
        token = get_or_create_token(self.agent.storage)
        self.system.ask_text(PAIRING_TEXT, default_text=token, timeout_seconds=self.timeout())

    def ensure_title_consent(self, consent_key: str) -> bool:
        """Local AI needs consent switch 3, API key mode switch 4. Ask now if it was not given."""
        saved = self.agent.storage.get_setting(consent.CONSENT_KEY)
        if saved["choices"].get(consent_key):
            return True
        title, explanation = next((t, e) for key, t, e, _, _ in consent.CONSENT_ITEMS if key == consent_key)
        answer = self.system.ask(f"{title}\n\n{explanation}\n\nAllow this?", ["No", "Yes"], default_button="No",
                                 timeout_seconds=self.timeout())
        if answer != "Yes":
            return False
        saved["choices"][consent_key] = True
        consent.save_consent(self.agent.storage, saved["choices"])
        return True

    def set_categoriser_mode(self, mode: str) -> None:
        """Switch the website categoriser mode, asking for the matching consent first."""
        consent_key = MODE_CONSENT_KEYS.get(mode)
        if consent_key is not None and not self.ensure_title_consent(consent_key):
            return
        self.agent.config.set("categoriser.mode", mode)
        if mode == "api" and not keychain.get_api_key():
            self.system.notify("Commit", "Now add your key: Settings → Website categories → Set API key…")

    def model_settings(self) -> None:
        """Change the model name (and, for API mode, the OpenAI-compatible address)."""
        mode = self.categoriser_mode()
        if mode not in ("local", "api"):
            self.system.notify("Commit", "Choose Local AI or My own API key first.")
            return
        settings = self.agent.config.get(f"categoriser.{mode}")
        if mode == "api":
            base_url = self.system.ask_text("API address (any OpenAI-compatible endpoint):", settings["base_url"],
                                            timeout_seconds=self.timeout())
            if base_url is None:
                return
            settings["base_url"] = base_url.strip()
        model = self.system.ask_text("Model name (for Ollama, see `ollama list`):", settings["model"], timeout_seconds=self.timeout())
        if model is None:
            return
        settings["model"] = model.strip()
        self.agent.config.set(f"categoriser.{mode}", settings)

    def set_api_key(self) -> None:
        """Type the API key; it is saved only in the OS keychain (P8), never in the database or logs."""
        api_key = self.system.ask_text(f"Paste your API key. It is stored only in the {self.system.KEYCHAIN_NAME}.",
                                       hidden=True, timeout_seconds=self.timeout())
        if api_key:
            keychain.set_api_key(api_key.strip())
            self.system.notify("Commit", f"API key saved in the {self.system.KEYCHAIN_NAME}.")

    def test_ai(self) -> None:
        _, message = self.agent.categoriser.test_connection()
        self.system.ask(message, ["OK"], timeout_seconds=self.timeout())
