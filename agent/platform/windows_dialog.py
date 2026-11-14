"""
agent/platform/windows_dialog.py — shows ONE small Commit dialog window, then exits.

Why this file exists: on Windows, windows.py runs this script in its own `pythonw` process for
every dialog, the way macos.py runs `osascript`. Tk then has its own process and main thread,
so it never runs on the tray icon's thread, and the agent can kill a stuck dialog.

How it talks to the agent (JSON, so no quoting problems):
    in  (stdin):  {"kind": "ask" | "ask_text" | "choose", "title", "prompt", "timeout_seconds",
                   "buttons", "default_button"            (ask)
                   "default_text", "hidden"               (ask_text)
                   "items"}                               (choose)
    out (stdout): one line {"answer": <text or null>}.
                  null means the dialog was closed, cancelled, or timed out.

The window closes itself after timeout_seconds. Nothing typed into it is written anywhere except
the one answer line on stdout (privacy rule P12).

This file only uses the standard library (json, sys, tkinter, ctypes).
"""

import json
import sys
import tkinter as tk
from tkinter import ttk

TEXT_WRAP_PIXELS = 420         # long prompts wrap at this width
MIN_WIDTH_PIXELS = 360         # short dialogs (e.g. 👍/👎) are at least this wide, so the title is readable
PADDING_PIXELS = 16            # space around the window content
BUTTON_GAP_PIXELS = 6          # space between buttons
ENTRY_WIDTH_CHARS = 48         # width of the text field in ask_text
HIDDEN_CHARACTER = "•"         # shown instead of each typed character for secrets (API key)
KEYBOARD_DELAY_MS = 1000       # keys are ignored this long after the window opens, so a key the user was
                               # typing in another app (e.g. Enter) cannot answer the dialog by accident
MILLISECONDS_PER_SECOND = 1000
DPI_AWARE_PER_MONITOR = 2      # Windows setting so the text is sharp on high-DPI screens


def make_text_sharp() -> None:
    """
    Tell Windows this process handles high-DPI screens itself, so Tk text is not blurry.
    Does nothing (and never fails) on systems without this setting.
    """
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(DPI_AWARE_PER_MONITOR)
    except Exception:  # not Windows, or an old Windows without shcore
        pass


class Dialog:
    """One dialog window. `answer` holds the result once the window is closed."""

    def __init__(self, request: dict):
        """
        In:  the request dict described at the top of this file.
        Builds the window; call run() to show it.
        """
        self.request = request
        self.answer = None
        self.focus_widget = None              # gets the keyboard once enabled (set by the add_... steps)
        self.enter_answer = lambda: None      # what Enter answers (set by the add_... steps)
        self.root = tk.Tk()
        self.root.title(request.get("title", "Commit"))
        self.root.resizable(False, False)
        self.root.minsize(MIN_WIDTH_PIXELS, 0)
        self.root.attributes("-topmost", True)   # stay above other windows, like a macOS alert
        self.frame = ttk.Frame(self.root, padding=PADDING_PIXELS)
        self.frame.pack(fill="both", expand=True)

        # Step 1: the question text.
        ttk.Label(self.frame, text=request["prompt"], wraplength=TEXT_WRAP_PIXELS, justify="left").pack(anchor="w")

        # Step 2: the part that depends on the kind of dialog.
        kind = request["kind"]
        if kind == "ask":
            self.add_buttons(request["buttons"], request.get("default_button"))
        elif kind == "ask_text":
            self.add_text_field()
        elif kind == "choose":
            self.add_list()
        else:
            raise ValueError(f"Unknown dialog kind: {kind}")

        # Step 3: closing the window = no answer; the keyboard works after a short delay; the automatic timeout.
        self.root.protocol("WM_DELETE_WINDOW", lambda: self.finish(None))
        self.root.after(KEYBOARD_DELAY_MS, self.enable_keyboard)
        timeout_ms = int(request.get("timeout_seconds", 30) * MILLISECONDS_PER_SECOND)
        self.root.after(timeout_ms, lambda: self.finish(None))

    # ------------------------------------------------------------ building blocks

    def add_buttons(self, labels: list[str], default_label: str | None) -> None:
        """
        A row of buttons on the right. Clicking one makes its label the answer.
        The default button is highlighted; Enter answers with it (see enable_keyboard).
        """
        row = ttk.Frame(self.frame)
        row.pack(anchor="e", pady=(PADDING_PIXELS, 0))
        default_label = default_label or labels[-1]
        for label in labels:
            button = ttk.Button(row, text=label, command=lambda chosen=label: self.finish(chosen))
            button.pack(side="left", padx=(BUTTON_GAP_PIXELS, 0))
            if label == default_label:
                button.configure(default="active")
                self.focus_widget = button
        self.enter_answer = lambda: default_label

    def add_text_field(self) -> None:
        """A text field with Cancel / OK. OK (or Enter) answers with the text."""
        hidden = bool(self.request.get("hidden"))
        self.entry = ttk.Entry(self.frame, width=ENTRY_WIDTH_CHARS, show=HIDDEN_CHARACTER if hidden else "")
        self.entry.insert(0, self.request.get("default_text", ""))
        self.entry.select_range(0, "end")    # easy to copy (pairing token) or to type over
        self.entry.pack(fill="x", pady=(PADDING_PIXELS, 0))
        self.focus_widget = self.entry
        self.add_ok_cancel(lambda: self.entry.get())

    def add_list(self) -> None:
        """A list of items with Cancel / OK. OK, Enter or a double-click answers with the selected item."""
        items = self.request["items"]
        self.listbox = tk.Listbox(self.frame, height=len(items), exportselection=False, activestyle="none")
        for item in items:
            self.listbox.insert("end", item)
        self.listbox.selection_set(0)        # the first item is preselected, like on macOS
        self.listbox.pack(fill="x", pady=(PADDING_PIXELS, 0))
        self.focus_widget = self.listbox
        self.listbox.bind("<Double-Button-1>", lambda _event: self.finish(self.selected_item()))
        self.add_ok_cancel(self.selected_item)

    def add_ok_cancel(self, read_answer) -> None:
        """
        Cancel and OK buttons. OK (and Enter, see enable_keyboard) answers with read_answer(); Cancel answers None.

        In:  a function returning the current answer (the text field or the selected item).
        """
        row = ttk.Frame(self.frame)
        row.pack(anchor="e", pady=(PADDING_PIXELS, 0))
        ttk.Button(row, text="Cancel", command=lambda: self.finish(None)).pack(side="left", padx=(BUTTON_GAP_PIXELS, 0))
        ok_button = ttk.Button(row, text="OK", default="active", command=lambda: self.finish(read_answer()))
        ok_button.pack(side="left", padx=(BUTTON_GAP_PIXELS, 0))
        self.enter_answer = read_answer

    def selected_item(self) -> str | None:
        """The item selected in the list, or None if nothing is selected."""
        selection = self.listbox.curselection()
        return self.listbox.get(selection[0]) if selection else None

    def enable_keyboard(self) -> None:
        """
        Called KEYBOARD_DELAY_MS after the window opens: focus the main control, and let
        Enter answer (default button / OK) and Escape close the dialog.
        Why the delay: Windows may give the new window the keyboard while the user is typing
        elsewhere; a stray Enter must not answer the question for them.
        """
        if self.root is None:
            return
        self.focus_widget.focus_set()
        self.root.bind("<Return>", lambda _event: self.finish(self.enter_answer()))
        self.root.bind("<Escape>", lambda _event: self.finish(None))

    # ------------------------------------------------------------ showing and closing

    def centre_on_screen(self) -> None:
        """Place the window in the middle of the main screen."""
        self.root.update_idletasks()
        width, height = self.root.winfo_width(), self.root.winfo_height()
        left = (self.root.winfo_screenwidth() - width) // 2
        top = (self.root.winfo_screenheight() - height) // 2
        self.root.geometry(f"+{left}+{top}")

    def finish(self, answer: str | None) -> None:
        """Remember the answer and close the window (only the first call counts)."""
        if self.root is None:
            return
        self.answer = answer
        self.root.destroy()
        self.root = None

    def run(self) -> str | None:
        """Show the window until it is answered, closed or timed out. Out: the answer."""
        self.centre_on_screen()
        self.root.lift()
        self.root.mainloop()
        return self.answer


def main() -> None:
    """Read the request from stdin, show the dialog, print the answer as one JSON line."""
    request = json.loads(sys.stdin.read())
    make_text_sharp()
    answer = Dialog(request).run()
    # ensure_ascii keeps the output plain ASCII (e.g. 👍 becomes 👍), so the
    # Windows console code page can never garble it on the way back to the agent.
    print(json.dumps({"answer": answer}, ensure_ascii=True))


if __name__ == "__main__":
    main()
