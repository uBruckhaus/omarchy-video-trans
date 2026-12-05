# Video Trans

Live translated captions for Omarchy, from **audio output or an explicitly selected microphone**. Click the bar icon to open a native Omarchy popup using the standard shell controls and layout. Translated text appears in an **independent, resizable floating caption window**. Whisper is the first speech-provider choice; llama.cpp, Ollama or an OpenAI-compatible online API translates the recognized text. German is the default target.

![Video Trans: captions over video, the bar popup and its Launch & Bind actions](preview.png)

The preview shows real captions, taken with version 0.4.0 (0.5.0 adds automatic and more caption colours in the same Captions menu): an English narration synthesized with Kokoro over a generated test video, recognized by Whisper and translated to German by a llama.cpp model.

**[User manual](MANUAL.md)** · **[Marketplace description](MARKETPLACE.md)** · **[MIT license](LICENSE)**

## Features

- Multilingual Whisper (in Video Trans's own runtime) detects the spoken language automatically, including after a language change. You can override it with a language code.
- Choose **Audio output** or **Microphone**. Output mode only enumerates sink monitors; microphone mode only enumerates non-monitor sources. No microphone or output fallback.
- FFmpeg speech-band filtering and optional adaptive FFT noise suppression, followed by Silero voice activity detection and Whisper confidence checks. These reduce false captions; they cannot completely separate speech from music or other voices.
- Separate speech-model and translation-model selectors. Whisper runs on CPU with int8, leaving GPU memory for your translator.
- llama.cpp router and Ollama user services support automatic service startup, model discovery and model cleanup. **Choose automatically** (in Translation) considers the target language, multilingual model family and model size, excluding speech-synthesis, embedding and coding-only models. This is an editable heuristic suggestion, not a quality benchmark.
- Online endpoint, model and masked API-key / bearer-token configuration. Compatible with the `/v1/models` and `/v1/chat/completions` protocols, rather than every provider's proprietary API.
- A native Omarchy popup for settings and translation controls, independent of the caption window. Its popup uses a local snapshot of the original Omarchy controls, with fixed typography and spacing across themes, with the native shell palette and borders.
- A resizable floating caption window with adjustable font size, background transparency and border thickness. These appearance controls affect **only the overlay**, never the native widget/panel. Overlay background, text and border colors follow the active Omarchy theme; The background is fully transparent with a 1 px border by default. The border appears when the overlay opens or gains focus, and becomes invisible on focus loss without shifting the captions; both can be adjusted, and −1 uses the theme's popup settings. Text stays opaque as background transparency changes. Theme changes are picked up while the window is open. Each caption stays visible for 5 seconds by default, then expires independently. Adjust **Caption duration (seconds)** from 1 to 120 seconds and **Caption font size** in the main plugin controls, including while translating. The overlay can shrink to approximately three lines at the selected font size. Disable **Follow new captions** in the plugin panel to read older captions without being scrolled away.
- Stop closes the overlay immediately, releases the speech worker and owned resources, then exits the GUI.

## Install

```bash
omarchy plugin add https://github.com/uBruckhaus/omarchy-video-trans.git --enable
```

Then click the **Video Trans** bar icon. The popup shows a **Not ready yet** card that names the one next step and a button that does it:

1. **Set up now** installs missing system packages (`ffmpeg`, `libpulse`, `quickshell`, `uv`; you confirm a password prompt) and an isolated Python runtime under `~/.local/share/video-trans/runtime`, plus the `video-trans` command and desktop actions. The runtime uses CPython 3.12.14 (uv runs in a minimal allowlisted environment inside a private temporary directory with `--no-config`, `--no-project` and `--managed-python`, stripping inherited `UV_*`, `PIP_*`, `PYTHON*`, `VIRTUAL_ENV` and `CONDA_*` variables so `UV_PYTHON_DOWNLOADS_JSON_URL`, mirrors, custom indexes, config files or insecure-host overrides cannot replace uv's built-in CPython SHA256 metadata or hash checks; the interpreter is downloaded again on every rebuild into the runtime's own folder `~/.local/share/video-trans/python`, never taken from uv's shared `~/.local/share/uv/python` or any interpreter installed earlier) and `requirements.lock`, which lists every package, indirect ones included, at an exact version with the SHA256 of each allowed file; `uv pip sync --require-hashes --only-binary :all: --reinstall` installs exactly those files and nothing else. Popup and terminal setup both go through `setup.sh` → `runtime_check.py install`, which holds an exclusive lock (`~/.local/share/video-trans/.setup.lock`) for the whole build, so a second setup started meanwhile stops with *setup is already running*. It reads `requirements.lock` once into a private read-only snapshot, installs exactly that snapshot and, after a successful install, writes a receipt, `runtime/.verified-runtime`, naming the setup policy (`policy=2` since 0.7.10), the snapshot's SHA256, the CPython version and the runtime folder; if the plugin's lock changed during setup, the receipt does not match the new lock, the runtime is not accepted and setup asks to run it again. A runtime without a receipt for the current lock and policy (missing, older, partly built, or set up by 0.7.9 or earlier), or whose `bin/python` does not lead into its own interpreter folder, is deleted, its receipt first, together with that interpreter folder, and made again, never upgraded in place. No entry point runs the runtime's Python before `runtime_check.py` has checked that receipt (a regular file of yours, read without following a link, exactly the expected line): `bridge.sh`, status and setup always run on the system Python (`/usr/bin/python3`, standard library only); the caption controller, its speech worker, the Whisper download child and the tray icon start on the runtime only after the check, otherwise the popup shows the **Not ready yet** setup step. Every one of them is started through `runtime_check.py exec` run fresh from disk on the system Python (`launch.sh`, `tray.sh`, and since 0.7.11 also the controller start in `bridge.py`, the worker start in the controller and the download child in the worker, via `runtime_check.command()`), so the receipt is always checked by the verifier as it is installed at that moment, never by a copy loaded earlier into a long-running controller or worker: it first takes a **shared** lock on the same `.setup.lock` (non-blocking), then checks the receipt, and the runtime process it `exec`s keeps that locked descriptor until it exits. A controller left running through a plugin update hands nothing more to any speech worker, a new one or its idle one: once the installed code (its `*.py` files, `manifest.json`, `requirements.lock`) differs from the code it started with, it closes itself together with an idle worker (*the old version is closing now*; the next action starts the installed version), and while captions run or a download runs it accepts only Stop / Cancel (*stop captions or cancel the download*). The bridge (`bridge.sh`, the `video-trans` command, the popup, tray, bar and desktop actions) checks the same before it forwards anything to a running controller: only read and teardown actions (`state`, `release`, `stop`, `close`, `clear`, `cancel-download`) go to a controller whose reported code fingerprint is not the installed one (a controller of 0.7.10 or older reports none); `toggle` then becomes `stop` while captions or the caption window are open, an idle one is closed, every other action is refused. So check, start and run all happen under the shared lock: a launcher started while setup holds the exclusive lock stops with *setup is already running*, and setup started while any Video Trans process runs on the runtime stops with *Close Video Trans first (it is using the runtime)* (a runtime that is already verified for the current lock simply needs nothing). Setup runs in its own transient systemd scope with a 45-minute limit; only the last 4 KiB of its output are kept, in memory, and when it ends or the limit passes the scope is stopped, which ends every process it started.
2. **Use <device>** chooses the playback device to caption (the default output is offered first; **Other options** has the others and the microphone).
3. **Download Whisper …** caches the selected speech model once.
4. If the chosen translator (llama.cpp or Ollama) is not found, the card offers the other installed one or **Connect an online provider…**.
5. **Choose a model automatically** picks an installed translation model for the target language.

When every step is done the card disappears and **✓ Ready** appears. Setup from a terminal works too: `bash ~/.config/omarchy/plugins/ubruckhaus.video-trans/setup.sh` (packages installed beforehand with `omarchy pkg add ffmpeg libpulse uv`). Setup never starts capture or a translation provider.

The Whisper model (Tiny, Base, Small, Medium, Large v3 or Turbo) is chosen in **Listening**. First **Start** also downloads it if needed; Stop or Close cancels a download, and a download that has not finished after one hour is stopped. Each offered model is pinned to one Hugging Face commit, and its `model.bin` must match the SHA256 published for that commit before it is used; the download goes into a private folder (`~/.local/share/video-trans/whisper/`, mode 0700), every file it needs is checked there (`model.bin` by SHA256, the small files by their Git blob hash), and only then is it moved into place and marked verified; the model loads only from there (no download at load time), never from the shared Hugging Face cache. The full path of an existing local faster-whisper / CTranslate2 model folder also works (your own files, nothing is downloaded); other Hugging Face model names are not downloaded, because they have no pinned revision.

On Omarchy/Wayland the independent caption surface uses Quickshell's **overlay layer**, so it remains above fullscreen video. It belongs to the workspace where it opens: switching workspaces hides it, returning shows the same captions, and capture continues in the background. No Hyprland window rule is required. Drag anywhere inside it with the plain left mouse button to move it (Shift + drag selects text) and its bottom-right handle to resize it; the handle and border appear only while the pointer is over the captions. Scroll the mouse wheel to read earlier captions. ■ Stop and Close caption window in the popup close it and release owned resources.

## Use

The popup follows Screen Narrator's layout: a summary of the active setup, **▶ Start**, **■ Stop** and **Captions** buttons, the next-step card while something is missing, and four collapsible groups:

- **Listening** — capture **Audio output** (what you hear: video, calls) or **Microphone**, the device, and the Whisper model with its download. **Recognition options** holds the spoken-language override, noise suppression and chunk length. Audio output captures every application playing through that device; mute unrelated audio.
- **Translation** — target language, translator (llama.cpp, Ollama or Online) and model. **Choose automatically** considers the target language, multilingual model family and model size, excluding speech-synthesis, embedding and coding-only models; it is a heuristic, not a benchmark, and never downloads models. **Provider settings…** opens a subpage for the server address, model ID and API key (paste with Ctrl+V; Backspace returns).
- **Captions** — clear or close the caption window, follow new captions, **Caption text colour** (Automatic by default: white or black, whichever reads better on the video just above the captions; or the Omarchy theme, white, yellow, cyan, green, orange, pink, blue, black or any `#rrggbb`; the backdrop adapts for contrast), display duration, font size (12–64) and **Caption window appearance** (transparency, border, history; `−1` uses the Omarchy theme default).
- **Panel** — how the popup itself looks and the F12 key:
  - **Corners:** *Like windows (… px)* (the default) follows Hyprland's window rounding (`decoration:rounding`, as the shell reads it), *Slightly rounded (6 px)*, *Rounded (12 px)* or *Square*. It rounds the popup's frame, its cards and manual sections, buttons, drop-downs and their lists, text and number fields, switches and tool tips (frame, cards, lists and tool tips at the full radius, buttons, drop-downs and fields at most 8 px; switches round, or square in *Square*). The bar icon and the caption window keep their own look.
  - **F12 saves a screenshot** (on by default), see below.

  Both are stored in the widget's own entry in `~/.config/omarchy/shell.json` (`"corners"`, and `"screenshotKey": false` when switched off); the defaults are stored as no key. The caption settings stay in `~/.config/video-trans/settings.json`.

### F12: a screenshot of the popup, with a note

While the popup is open, **F12** (without Ctrl, Shift, Alt or Super) saves a picture of the popup, for telling what is wrong with it:

- **Only on F12.** Nothing is captured at any other time, and only the popup itself: Qt draws the popup's own content into the picture (`grabToImage`). No screen capture tool runs, nothing else on the screen (no video, no captions) is in it, and Video Trans does not upload it.
- **Where:** `~/Pictures/Video Trans/video-trans-<date>-<time>.png` (the pictures folder from `~/.config/user-dirs.dirs` when it is set there). The popup then names the file and asks **What is wrong? (optional)**; **Enter** or **Done** saves the text next to the picture as a `.txt` with the same name (at most 4000 characters; no text, no file), **Esc** skips it, and closing the popup keeps what was typed.
- **Private files:** the folder is made `0700` when missing and only used when it is a real folder (not a link) of yours that no one else can write to; pictures and notes are new `0600` files, never written through a link or over an existing file (`-2`, `-3` … are added instead), and a picture that cannot be written completely is removed again.
- **How:** the popup first writes the picture into its own folder `$XDG_RUNTIME_DIR/ubruckhaus.video-trans-shot/` (`0700`, in memory; used only when `$XDG_RUNTIME_DIR` is a real folder of yours that no one else can write to, and every folder above it one that no other account can change, since Qt writes the picture there by name; a picture left there by a save that never ran is removed when the panel loads, or before the next screenshot, once it is two minutes old). `shot_save.py` (Python standard library, system `python3`) is then started with a fixed argument list, never through a shell: `cleanup <plugin id>` (when the panel loads), `prepare <plugin id>`, `save <picture> "Video Trans"` (checks that the picture is a regular file of yours in that folder, at most 32 MiB and a PNG, copies it as above and removes it), and `note <picture> "Video Trans"` with the note on its standard input. Each call answers with one line of JSON. A new F12 waits until the note before it is written; switching F12 off stops new screenshots, not one already being saved.
- **Off:** switch **F12 saves a screenshot** off in the **Panel** group; F12 then does nothing in this popup.

**▶ Start** opens the caption window and begins translation; if a requirement fails, a startup check lists target language, audio capture, Whisper, provider and model with ✓ / ✕. **Captions** opens the window without capturing. The bar icon turns the theme's green while captions run; right-click it to start or stop without opening the popup. Closing the popup leaves captions running; **■ Stop** closes the window, releases owned models and services and exits the controller. Settings save immediately, also while Video Trans is off.

Audio is processed in overlapping 5-second chunks by default. Larger chunks improve sentence context but increase latency. If inference cannot keep up, a bounded audio queue drops older chunks and reports this in the status line. Text is not synchronized to a delayed video. Source-language detection can be uncertain for short/noisy speech; select a source-language override when needed.

## Shortcuts and actions

Setup adds the `video-trans` command and a **Video Trans** application entry whose
desktop actions are **Start / stop captions**, **Start captions**, **Stop captions**,
**Show captions**, **Clear captions**, **Follow new captions on / off**, **Switch caption text black / white**, **Next caption text colour**, **Larger caption text**, **Smaller caption text**, **Capture audio
output**, **Capture microphone**, **Download Whisper model**, **Auto-select model**
and **Refresh models**. In Launch & Bind, open **Apps → Video Trans → Shortcuts**, choose
the action and assign your key. The default application action opens the bar popup.
If you set Video Trans up before these actions existed, press **Add shortcut actions** in the popup's **Captions** group (or run `bash install-shortcuts.sh` in the plugin folder). Setup does not assign a key automatically, and it leaves an existing `video-trans`
command or desktop entry that it did not create untouched.

The same actions work from a terminal:

```bash
video-trans toggle | start | stop | show | clear
video-trans follow [on|off|toggle]
video-trans font bigger|smaller|<12-64>     # caption text size
video-trans text-color auto|theme|white|yellow|cyan|green|orange|pink|blue|black|#rrggbb|next|toggle
video-trans target French          # one of the popup's target languages
video-trans input Microphone       # or "Audio output"
video-trans download | cancel-download | models | suggest
video-trans settings               # open the bar popup
video-trans status                 # current state as JSON
```

`stop`, `clear` and `status` never start Video Trans. Target language and input
changes are saved directly while it is off, and refused while captions are running.

Video Trans also shows a tray icon whenever its bar widget is loaded, like Screen Narrator. Launch & Bind lists it under **Plugins → Running in the bar**; its menu has these entries plus **Translate to** and **Audio input** submenus and **Settings…**, and each entry can be clicked or bound with **Shortcut…**. The icon fills with the theme's green while captions run. The tray is a small separate process (`tray.py`, started by the bar widget); its entries run `video-trans <action>`, so the caption controller and models still load only when needed. Entry labels stay fixed in every state so saved shortcuts keep working.

## Providers and authentication

### llama.cpp

Default endpoint: `http://127.0.0.1:8080`. Requires a configured **user** service named `llama-server.service` and a router exposing model discovery, chat completions and `/models/unload`. Video Trans uses your existing installation and model presets; it does not install llama.cpp or download translation models.

If the endpoint is already reachable, no service is started. Otherwise Video Trans starts the user service. On Stop or Close it unloads models it used that were not already loaded at discovery, then stops a service it started. Pre-existing loaded models and pre-existing services are retained. An older single-model server lacking router status/unload is treated as shared and is not forcibly stopped.

### Ollama

Default endpoint: `http://127.0.0.1:11434`. If unreachable, Video Trans tries the `ollama.service` user unit, then launches its own `ollama serve` child if no user unit is available. Install Ollama and pull models yourself first. Video Trans never starts or stops a system-wide Ollama service.

Models newly used by Video Trans are unloaded using `keep_alive: 0`. Pre-existing loaded models are retained. An owned Ollama process/service is stopped. A non-loopback llama.cpp or Ollama endpoint is used directly and no user service is started.

### Online

Enter an OpenAI-compatible HTTPS base URL (with or without `/v1`), a model and an **API key or existing bearer access token**. The key is sent as `Authorization: Bearer …`. If your provider does not expose model discovery, enter the model manually and click Start.

Browser OAuth sign-in, subscription-login scraping, provider-specific APIs and automatic token refresh are not implemented. Use a provider-issued API key or a valid access token from an authentication flow you manage. Plain HTTP is accepted only for loopback endpoints (`127.0.0.0/8`, `::1`, or `localhost` when it resolves only to those). Any other address, also a llama.cpp or Ollama server on your network, must use HTTPS: Video Trans refuses a remote `http://` endpoint before anything is sent, and it never follows a redirect, so text cannot be moved to another host or down to HTTP. The popup always shows, right under **▶ Start**, where recognized text goes, for every endpoint: the translator and its address, e.g. *Recognized text goes to llama.cpp at 127.0.0.1:8080* or *… the server at api.openai.com:443 (HTTPS)*, followed by *llama.cpp (or: That server) may pass it on to other services (for example a cloud model); Video Trans cannot check this.* A loopback address is not a promise that text stays on this computer: the program listening there can forward it.

For a loopback endpoint (`localhost`, `127.0.0.0/8`, `::1`), Video Trans first opens the connection and then checks, on that connected socket and before writing a single byte, who owns its other end: the entry in `/proc/net/tcp` or `/proc/net/tcp6` whose addresses are exactly this connection's (our address and port, the server's address and port) must belong to your own user account (since 0.7.11; earlier versions looked up the listener before connecting, so a listener that changed in between was not caught). If another account owns it, or no owner can be found, the connection is closed and nothing is sent: no health check (also not the popup's readiness probe), no model list, no recognised speech. Video Trans also does not start a service behind that port or offer to switch to it, and it shows an error instead. Provider replies are still treated as untrusted. Every reply is read under a 4 MiB cap with one overall deadline (request timeout + 5 s) that covers the connection, headers and body. Only uncompressed replies are accepted. At most 200 model IDs are kept, each up to 160 characters of `A-Z a-z 0-9 . _ : / @ + -`. A translation is cut at 1000 characters. The bar icon polls the controller for only its running state and target language, never the model list or status text.

Whisper runs in Video Trans's own runtime and audio is not sent to the translator. **Only recognized text is sent to the selected translation endpoint**, for every provider; what that endpoint does with it (for example passing it to a cloud model) is outside Video Trans's control. Online API charges are governed by your provider account. No translation requests occur until Start.

## Resource lifecycle and local data

- **Automatic caption colour** (the default) samples the screen: every 2 seconds, while the caption window is open and Automatic is selected, `grim` captures a 60-pixel strip just above the caption window (below it when the window touches the top), downscaled to 5 %. The image is read from memory, only its mean brightness is kept, and Video Trans neither stores, logs nor sends it. Choose any other caption colour to stop the sampling.
- The shell widget loads no AI model. Simply opening the native popup reads settings/device metadata without starting the overlay process. Changing settings or requesting an action starts a separate hidden caption controller as needed; refreshing models may start the selected llama.cpp or Ollama user service, but does not itself request inference. Closing a popup without an open overlay releases that controller. A private owner-only local socket connects the native panel and caption process. It, the setup status and the locks live in `$XDG_RUNTIME_DIR` only when that is a real folder of yours that no one else can write to (and every folder above it is closed to other accounts); otherwise in `/tmp/video-trans-<uid>/` (`0700`, checked to be yours), never directly in shared `/tmp`. The Python clients (`bridge.py`, `gui.py`, `tray.py`) check that the socket's other end runs as your account (`SO_PEERCRED`) before sending anything; the QML bar widget and overlay cannot read peer credentials, rely on the verified private runtime folder and never send secrets. The caption controller checks every incoming connection the same way, reads at most 64 KiB per request line, and starts under a lock, so two starts at once never replace each other's socket; token values are never returned in panel status responses.
- Stop hides the overlay immediately, terminates capture, completes any in-flight inference request, unloads owned translation models, stops owned services and exits the speech worker process. Close hides the window immediately and waits asynchronously for this cleanup before exiting.
- Model downloads run as cancellable children with a one-hour limit; startup (download, model load, provider) is stopped after 70 minutes. Ordinary provider requests have a 60-second read timeout; service shutdown may take up to 70 seconds. The speech worker runs in its own transient systemd scope (`video-trans-worker-….scope`). If it has not exited 20 seconds after Stop or Close, the scope is stopped: every process in it gets TERM, then KILL after 5 seconds, whatever it did to its process group, and a provider user service the worker had started (`llama-server.service`, `ollama.service`) is stopped too.
- The GUI process releases its memory on exit. Previously loaded/shared translation models remain loaded intentionally. There is no cross-application model lease protocol: another application using a model newly loaded by Video Trans can be affected by that model's unload; use a dedicated endpoint when sharing concurrent workloads.
- Forced process kills, machine power loss and a provider refusing its unload API can prevent graceful cleanup. The status line reports cleanup errors when available.

| Data | Default location |
| --- | --- |
| Preferences | `~/.config/video-trans/settings.json` |
| Optional saved API keys/tokens | `~/.config/video-trans/credentials.json` (0600) |
| Isolated Python runtime | `~/.local/share/video-trans/runtime/` and its interpreter, `~/.local/share/video-trans/python/` |
| Whisper models | `~/.local/share/video-trans/whisper/` (private, verified; earlier versions used the Hugging Face cache, which can be deleted) |
| Captions/audio | In memory only; not saved to disk |
| Popup corners and F12 setting | the widget's entry in `~/.config/omarchy/shell.json` |
| F12 screenshots and notes (only when you press F12) | `~/Pictures/Video Trans/` (0700 folder, 0600 files) |

XDG config/data paths are respected. Credentials are stored only if **Save token on this device** is selected; the file is owner-only plaintext, not an encrypted keychain. Provider tokens never go into the repository or settings file. No telemetry. Credentials and preferences remain after removing the plugin.

## Update and remove

Stop translation before updating or removing the plugin.

```bash
omarchy plugin update ubruckhaus.video-trans
bash ~/.config/omarchy/plugins/ubruckhaus.video-trans/setup.sh
```

Rerun setup after updates to synchronize the isolated runtime with the pinned dependencies; until then a runtime whose receipt does not match the new lock or setup policy is not used (after updating from 0.7.9 or earlier, setup runs once more and downloads the interpreter again). Setup cannot rebuild the runtime while Video Trans runs on it (*Close Video Trans first (it is using the runtime)*): stop captions and close the caption window (a caption controller still running from before the update gets no new work: when idle it closes by itself, with its idle speech worker, on the next action; while captions or a download run it says *Video Trans was updated while it was running* and accepts only Stop or Cancel, in the popup or with `video-trans stop`); the tray icon ends by itself within about 10 seconds once the runtime no longer matches the lock or the setup policy, and comes back after setup. A tray icon still running from 0.7.9 or earlier only watches the lock: if setup after updating from such a version still says the runtime is in use, run `omarchy restart shell` (or log out and in) and run setup again.

```bash
omarchy plugin remove ubruckhaus.video-trans
```

Removal deletes the plugin checkout and bar integration. It retains preferences, saved credentials, the isolated runtime, cached Whisper models and any F12 screenshots in `~/Pictures/Video Trans/`. See the [manual](MANUAL.md#remove-and-clean-up) for optional cleanup. Removal leaves the `video-trans` command and desktop entry; delete `~/.local/bin/video-trans` and `~/.local/share/applications/video-trans.desktop` if you no longer want them. Setup never edits Hyprland bindings or replaces user configuration.

## Development and checks

```bash
bash setup.sh
~/.local/share/video-trans/runtime/bin/python -m unittest discover -s tests -v
omarchy plugin validate .
bash -n setup.sh launch.sh bridge.sh tray.sh start.sh stop.sh toggle.sh
/usr/bin/python3 -m unittest tests.test_runtime_check tests.test_readiness tests.test_bridge tests.test_shot_save   # also run before setup, on the system Python
```

`PanelShotNative.qml`, `shot_save.py` (with `tests/test_shot_save.py`) and `corners.js` come from the author's shared plugin kit and are the same in Screen Narrator.

Tests cover device-type isolation, capture filters, provider protocols, ownership cleanup, credential permissions, target-sensitive model suggestions, Omarchy theme defaults, appearance overrides, plain-text caption rendering, retained captions and asynchronous close. They do not require models, audio capture or paid API calls. A full local integration check also passed: playback through a temporary silent sink → noise filtering → Whisper English detection → Gemma German translation → worker/service cleanup. Whisper rejected a synthetic non-speech noise sample. Online and Ollama integration need their respective accounts/installations.

See [MARKETPLACE.md](MARKETPLACE.md) for listing details. MIT licensed. Independent community plugin.

The target-language check validates the selected translation target; it does not benchmark model fluency. Whisper detects the **source** language, independently of the target. English-only speech models require an English source override. For online endpoints without a model-list API, provider/model checks remain pending until the first successful translation verifies them.

Optional desktop check: `QT_QPA_PLATFORM=wayland ~/.local/share/video-trans/runtime/bin/python scripts/smoke_fullscreen.py` verifies fullscreen stacking and workspace visibility with a temporary test window.

Optional shortcut in `~/.config/hypr/bindings.lua` (replaces the stock Clipboard manager binding):

```lua
hl.unbind("SUPER + CTRL + V")
o.bind("SUPER + CTRL + V", "Video Trans: toggle translated captions", { launch = "bash " .. os.getenv("HOME") .. "/.config/omarchy/plugins/ubruckhaus.video-trans/toggle.sh" })
```

Super + Ctrl + V toggles the overlay: opening starts translation; closing stops capture and releases owned resources.

## Popup layout and manual

Click **User Manual** in the popup for built-in guidance. See [MANUAL.md](MANUAL.md) for the full manual. Popup layout stays fixed across desktop themes; colors and borders match the native shell.
