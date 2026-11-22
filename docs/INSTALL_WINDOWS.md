# Install and run Commit on Windows

From a fresh Windows 11 PC to Commit running with the Chrome extension and the dashboard.
For a full feature-by-feature test, continue with `docs/RUN_AND_TEST.md` afterwards (written for macOS;
the steps after setup are the same on Windows).

Time needed: about 20 minutes.

---

## 1. Install the tools (once)

| Tool | Version | Get it | Needed for |
|---|---|---|---|
| Python | 3.14 | python.org → Downloads. In the installer tick **Add python.exe to PATH** | the app |
| Node.js | 22 LTS or newer | nodejs.org → LTS | building the dashboard (and the extension tests) |
| Google Chrome | any recent | google.com/chrome | the extension (Brave, Edge, Arc, Vivaldi, Opera also work) |
| Ollama *(optional)* | latest | ollama.com/download | AI categories **without** sending titles anywhere |

Check in a new PowerShell window:
```powershell
python --version   # Python 3.14.x
node --version     # v22.x or newer
npm --version
```

---

## 2. Set up the project (once)

Open PowerShell in the project folder (e.g. `D:\Rajat\Commit`):

```powershell
python -m venv venv
venv\Scripts\activate              # the prompt now starts with (venv)
pip install -r requirements.txt
```

> If PowerShell says *"running scripts is disabled on this system"*, run this once and try again:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

Build the dashboard:
```powershell
cd dashboard
npm install
npm run build                      # ✓ built — creates dashboard\dist\
cd ..
```

Check that the ML model files are there:
```powershell
dir shared\models                  # condition_model.pkl, features.json, load_model.pkl, model_card.md
```

Run the tests (optional):
```powershell
pytest
```
*All tests pass.* (The extension tests are skipped if Node.js is not installed.)

---

## 3. Start Commit

Every time you want to use Commit:
```powershell
cd D:\Rajat\Commit
venv\Scripts\activate
python -m agent.main
```
Keep this window open while Commit runs. **To stop:** tray icon → **Quit** (or Ctrl+C in this window).

On the **first start** a short setup appears:

| Screen | Choose |
|---|---|
| Welcome | **Continue** |
| 1. Activity counts (required) | **I agree** |
| 2. Website tracking | **Yes** (needed for the extension) |
| 3. Title categorisation on this computer | **Yes** if you will use Ollama |
| 4. Title categorisation with my own API key | **Yes** if you will use Groq / another API |
| 5. Load check-in pop-ups | **Yes** |
| Do Not Disturb on Windows | **OK** (Windows cannot be switched by apps; Commit asks *you* to turn it on) |

*A coloured dot appears in the system tray (bottom right; click **^** if hidden). Hover: **Commit · Learning**.*
Commit first learns your normal pattern for 15 active minutes.

**Tray icon:** left-click opens the dashboard. Right-click shows the menu (Pause, Weekly report, Settings, Quit …).

---

## 4. Open the dashboard

Left-click the tray icon, or go to **http://127.0.0.1:8765/** in Chrome.

*Home shows a greeting, today's stat cards and the timeline.*
If it says "not built yet", redo the `npm run build` step in Part 2 and reload.

---

## 5. Install and pair the Chrome extension

1. Chrome → `chrome://extensions` → switch on **Developer mode** (top right) → **Load unpacked** →
   choose the `extension` folder inside the project (e.g. `D:\Rajat\Commit\extension`).
2. *A "Welcome to the Commit extension" page opens.*
3. Pin it: puzzle icon → pin **Commit — website time**.
4. Copy the pairing token: dashboard → **Settings → Chrome extension pairing → Copy**
   (or tray → Settings → **Extension pairing token…**).
5. Click the Commit icon in Chrome → paste into **Pairing token** → **Save**.
6. *The status turns green: "Connected · Learning" (or Calm / Interrupted / …).*

Browse normally; website time appears on the dashboard's **Activity** page within a minute or two.

---

## 6. Choose how website titles are categorised

Sites like github.com or netflix.com are categorised by built-in rules. For mixed sites (e.g. YouTube) Commit
asks an AI model, using only the page title, which is thrown away afterwards. Pick **one** option in the
dashboard: **Settings → Website categories**.

### Option A: Local AI with Ollama (nothing leaves your PC)
```powershell
ollama pull llama3.2:3b            # one-time download (about 2 GB)
```
Ollama runs in the background after install (check: http://127.0.0.1:11434 says "Ollama is running").
Dashboard: mode **Local AI**, model `llama3.2:3b` → **Save model settings** → **Test connection** →
*"Connected. Test answer: Learning".*

### Option B: Your own API key (e.g. Groq)
Dashboard: mode **My API key** (consent switch 4 must be on) → address `https://api.groq.com/openai/v1` →
the exact model id from your provider → paste the key → **Save model settings** → **Test connection**.
*The key is stored only in Windows Credential Manager, never in a file.*

---

## 7. Where things are

| What | Where |
|---|---|
| Database | `%LOCALAPPDATA%\Commit\Commit\commit.db` |
| Weekly PDF reports | `%LOCALAPPDATA%\Commit\Commit\reports\` |
| Log (counts and errors only) | `%LOCALAPPDATA%\Commit\Commit\Logs\commit.log` |
| API key | Windows Credential Manager → Generic credentials → **Commit** |
| Settings defaults | `config\default.yaml` (your changes from the dashboard are saved in the database) |

Watch the log live in a second PowerShell window:
```powershell
Get-Content "$env:LOCALAPPDATA\Commit\Commit\Logs\commit.log" -Wait -Tail 20
```

---

## 8. Known Windows limits

- **Do Not Disturb is manual.** Commit shows a notification asking you to turn it on, opens Windows
  notification settings, and reminds you when the time is up.
- **Administrator windows** (e.g. an elevated terminal) look idle while in front. Run Commit as administrator to avoid this.
- **Antivirus** may warn because Commit uses a keyboard hook. It only counts key presses, never what you type.
- No installer and no autostart: start Commit from PowerShell as in Part 3.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `python` opens the Microsoft Store | Reinstall Python with **Add to PATH**, or turn off Settings → Apps → Advanced app settings → App execution aliases → *python.exe* |
| `venv\Scripts\activate` is blocked | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `npm` is not recognised | Install Node.js, then open a **new** PowerShell window |
| No tray icon | Click **^** in the taskbar; check the PowerShell window for errors |
| Extension says "App not running" | Start `python -m agent.main`; the port must be 8765 |
| Extension says "Wrong token" | Copy the token again (Part 5 step 4) and Save |
| Extension says "website tracking off" | Dashboard → Settings → Consent choices → turn on Website tracking |
| "port 8765 is already in use" | Another Commit is still running. Quit it from the tray, or end the `python` process in Task Manager |
| Dashboard says "not built yet" | `cd dashboard; npm install; npm run build`, then reload |
| YouTube time is always "Browsing" | Mode must be Local AI or My API key, the matching consent switch on, and **Test connection** must succeed |
| Test connection fails (Ollama) | Is Ollama running, and is the model name exactly the one you pulled (`ollama list`)? |
| Some sites "Browsing" with Groq; log shows HTTP 429 | Free-tier rate limit on output tokens. Use a smaller model or wait a minute; failed titles are retried next time |
| An app shows with an odd name | Check names on the dashboard's **Developer** page and set its category under Settings → App categories |
