# Superman Flight — Setup & Controls

## Install

```bash
cd ~/superman_flight
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
source venv/bin/activate   # (skip if already active)
python main.py
```

Two windows will open:
- **The game** (3D world, first-person view)
- **Pose Tracker** (your webcam feed with skeleton overlay)

Press **q** in the Pose Tracker window to hide the camera preview.
Press **ESC** in the game window to quit.

---

## Controls

| Pose | Action |
|---|---|
| Both arms spread wide (> 2× shoulder width) | Activate flying |
| Drop arms to sides | Stop flying (gravity pulls you down) |
| Arms level but tilted right | Turn right |
| Arms level but tilted left | Turn left |
| Raise both arms above shoulders | Pitch up / climb |
| Lower both arms below shoulders | Pitch down / dive |

**Tip:** Stand back far enough that the webcam can see your full arms outstretched.
Good lighting on your upper body helps tracking.

---

## Troubleshooting

**"No pose detected" in the camera window**
→ Move further back from the webcam, improve room lighting.

**Pose Tracker window doesn't appear**
→ Edit `main.py`, find `HandTracker(show_preview=True)` and change to `False`.
  The game still works; tracking status shows in the HUD.

**Turning feels backwards**
→ In `main.py`, find `yaw -= ctrl_roll` and change `-=` to `+=`.

**Pitch feels backwards**
→ In `main.py`, find `pitch -= ctrl_pitch` and change `-=` to `+=`.

---

## Files

| File | Purpose |
|---|---|
| `main.py` | Ursina game loop, world, HUD |
| `hand_tracker.py` | MediaPipe pose tracking (background thread) |
| `requirements.txt` | Python dependencies |

Edit `hand_tracker.py` freely — it's isolated from game logic.
Tune the constants at the top of each file to adjust feel.
