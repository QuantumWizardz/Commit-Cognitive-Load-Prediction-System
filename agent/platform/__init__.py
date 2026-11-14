"""
agent/platform — operating-system specific code.

`system` is the module for the current OS. Other modules use it like:

    from agent.platform import system
    system.notify("Commit", "Hello")

macOS uses macos.py; Windows (Phase 4) uses windows.py. Both offer the same functions and the
same flags (SUPPORTS_DND_CONTROL, NEEDS_PERMISSION_SETUP, KEYCHAIN_NAME). Other systems are not supported.
"""

import sys

if sys.platform == "darwin":
    from agent.platform import macos as system
elif sys.platform == "win32":
    from agent.platform import windows as system
else:
    raise RuntimeError("Commit supports macOS and Windows only.")

__all__ = ["system"]
