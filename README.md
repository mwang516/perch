# Perch

A camera watches my desk. A Python agent on the Mac combines what the camera sees (judged by TypeSafe's Jev model) with what the Mac itself knows (frontmost app, Chrome domain, idle time) to work out what I'm doing, logs it, and shows the day on a local dashboard.

Modes: `computer` (with a `coding` tag), `gaming`, `other`, `away`, `unknown`.

## How it works

```
iPhone (Continuity Camera)
   │ frames
   ▼
agent (desk.py) ── sampler decides when a frame is worth sending
   │                    │
   │ Mac signals        ▼
   │ (app, domain,   Jev: five snap questions about the frame
   │  idle time)        │
   ▼                    ▼
        SQLite: one row per observation + a thumbnail
                        │
                        ▼
   engine (pure function) replays the rows into modes at read time
                        │
                        ▼
              API (FastAPI) → dashboard (React)
```

- **Jev answers camera-only questions.** All fusion with Mac signals happens in code (`engine.py`), so camera-only and fused accuracy can be compared on the same logs.
- **Modes are never stored.** The API replays logged observations through the engine on every request, so changing a threshold re-derives every past day. Because the replay can see what came next, each switch is recorded from the moment the evidence changed rather than the moment the live engine became sure.
- **The sampler is adaptive.** It sends on scene change, app switch, the Mac going idle, or a 25 s heartbeat, with one request in flight at a time and a daily token cap.

## Running it

Requires macOS, Python 3.14 in `.venv`, and Node 20+.

```bash
.venv/bin/python -m pip install -r requirements.txt
npm --prefix dashboard install
cp .env.example .env                     # then put your TypeSafe key in it
cp settings.example.toml settings.toml   # then set camera_name
.venv/bin/python check.py                # says what is still missing, and lists the cameras it can see
```

`settings.toml` holds everything personal to one desk: which camera to open, which apps count as games or coding, the gesture keystroke, and any engine thresholds. It is not committed. Every key overrides a default of the same name in `config.py`.

Start the agent from a terminal that has camera permission:

```bash
.venv/bin/python desk.py
```

Start the dashboard (API plus the built page on one port):

```bash
npm --prefix dashboard run build
.venv/bin/python -m uvicorn api:app --port 8765
```

Then open http://localhost:8765.

| Page | What it shows |
|---|---|
| Day | Timeline, totals per mode, coding time, the week |
| Trends | 7, 30 or 90 days: totals against the period before, each day, averages by weekday, CSV export |
| Live | The newest frames, Jev's answers, and which rule decided each mode; refreshes every 3 s |
| Label | Hand-label saved frames with keys 1–5, towards a target of 300; Jev's answers are hidden |
| Accuracy | Final mode vs each frame's own verdict vs camera alone, by frame and by time; why misses happened; reaction time; confusion matrices; calibration |
| Stats | Latency, cost, failures, and why frames were sent |

The Day, Trends, Live and Accuracy pages have an engine-threshold panel for trying values before keeping them in an `[engine]` table in `settings.toml`.

## Always on

`alwayson/install.sh` builds `~/Applications/Perch.app`, a menu bar app that runs the agent and the dashboard, and registers it to start at login. `alwayson/uninstall.sh` removes it. The agent stays dormant, logging nothing, whenever the camera is missing.

The menu starts **focus sessions** (25, 50 or 90 minutes, or until stopped): if the camera sees you off the computer for 90 seconds, or your chair empty for 5 minutes, a notification nudges you, and the Day page lists each session with how it went.

The menu also has Pause (for 30 minutes, 1 hour, 2 hours, or until resumed), Open dashboard, Restart and Quit. Whenever nothing is being recorded, the menu bar says so in words beside the icon ("Paused til 5:30", "No camera"), and a notification follows once the camera has been missing for two minutes, an open-ended pause has lasted an hour, or ten Jev calls in a row have failed. Notifications wait until the Mac is in use and repeat hourly; `notifications = false` in `settings.toml` turns them off.

## Gestures

Off by default. `gestures.py` maps MediaPipe hand gestures to actions (play/pause, track skip, mic mute, volume, a keystroke). See the gesture settings in `settings.example.toml`.

## Results

To be filled from the Accuracy and Stats pages once real frames are labeled: accuracy per mode, camera-only vs fused, calibration error, latency, and cost per day.

## Files

| File | Role |
|---|---|
| `desk.py` | The agent loop |
| `camera.py`, `sampler.py`, `jev.py`, `signals.py` | Capture, when to send, the Jev call, Mac signals |
| `questions.py` | The Jev questions and frame prep |
| `engine.py`, `replay.py` | Mode engine and replay over logged observations |
| `lifecycle.py` | Sessions, live mode, token budget, the not-recording watchdog |
| `config.py`, `settings.example.toml`, `check.py` | Defaults, the personal settings file that overrides them, and the setup check |
| `db.py` | SQLite schema and writes |
| `api.py`, `dashboard/` | API and dashboard |
| `menubar.py`, `alwayson/` | Menu bar app and installer |
| `gestures.py` | Gesture recognition and actions |
| `fake.py` | Synthetic data for development |
| `HANDOFF.md` | Design decisions and current status |
