"""
hand_tracker.py — MediaPipe Pose tracker running in a background thread.

Flying:
  Hold both arms straight out in front of you (Superman pose).
  MediaPipe's z coordinate detects depth — wrists closer to camera than shoulders.

Controls:
  is_flying   bool    True when both arms are extended forward at shoulder height
  pitch       float   +1 nose-up (arms angled up), -1 nose-down (arms angled down)
  roll        float   +1 bank-right (tilt right), -1 bank-left (tilt left)

Fireballs:
  Pull one hand back then punch it forward quickly.
  Read fire events with consume_fire_events() — resets flags after reading.
"""

import threading
import time as pytime
import cv2
import mediapipe as mp
import numpy as np

# ── Tuning ────────────────────────────────────────────────────────────────────

SMOOTHING        = 0.30   # higher = smoother but laggier response

# Flying: wrist must be this much CLOSER to camera than shoulder (in MediaPipe z units).
# Increase if flying triggers too easily. Decrease if hard to trigger.
FWD_Z_THRESHOLD  = 0.05
FWD_Y_TOLERANCE  = 0.22   # max vertical gap (wrist vs shoulder), in normalized coords

# Fireball two-phase detection:
#   Phase 1 — COCK:  wrist pulled BEHIND shoulder (larger z = further from cam)
#   Phase 2 — FIRE:  wrist pushed well IN FRONT of shoulder (smaller z)
# IMPORTANT: FIRE_Z_OFFSET must be larger than FWD_Z_THRESHOLD (0.05) so that
# the normal flying pose doesn't auto-trigger a fire after cocking.
COCK_Z_OFFSET    = 0.04   # wrist this far BEHIND shoulder to arm (easy to reach)
FIRE_Z_OFFSET    = 0.09   # wrist this far IN FRONT of shoulder to release
COCK_TIMEOUT     = 3.0    # seconds before cocked state auto-resets
PUNCH_COOLDOWN   = 0.5    # seconds between fireballs from the same hand

MIN_VISIBILITY   = 0.40

# Launch move: raise one fist above your head and hold it there
LAUNCH_Y_ABOVE_NOSE = 0.10   # wrist must be this much above nose (normalized Y)
LAUNCH_HOLD_TIME    = 0.35   # seconds to hold pose before launching
LAUNCH_COOLDOWN     = 2.5    # seconds between launches


class HandTracker:

    def __init__(self, show_preview: bool = True):
        self.show_preview = show_preview
        self._lock        = threading.Lock()
        self._running     = False
        self._thread      = None

        self.is_flying    = False
        self.pitch        = 0.0
        self.roll         = 0.0
        self.confidence   = 0.0
        self._s_pitch     = 0.0
        self._s_roll      = 0.0

        self._fire_left    = False
        self._fire_right   = False

        # Two-phase punch state per hand: 'idle' → 'cocked' → fires → 'idle'
        self._l_phase      = 'idle'
        self._r_phase      = 'idle'
        self._l_cock_t     = 0.0   # how long left hand has been cocked
        self._r_cock_t     = 0.0
        self._last_fire_l  = 0.0
        self._last_fire_r  = 0.0

        # Launch (fist to sky)
        self._launch_event = False
        self._launch_timer = 0.0
        self._launch_last  = -999.0

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self):
        self._running = True
        self._thread  = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        print("[HandTracker] started")

    def stop(self):
        self._running = False

    def get_state(self) -> dict:
        with self._lock:
            return {
                "is_flying":  self.is_flying,
                "pitch":      self.pitch,
                "roll":       self.roll,
                "confidence": self.confidence,
            }

    def consume_fire_events(self) -> tuple:
        """Returns (fire_left, fire_right) bools and resets both to False."""
        with self._lock:
            fl, fr          = self._fire_left, self._fire_right
            self._fire_left = self._fire_right = False
        return fl, fr

    def consume_launch_event(self) -> bool:
        """Returns True once when a fist-to-sky launch is detected, then resets."""
        with self._lock:
            v = self._launch_event
            self._launch_event = False
        return v

    # ── Background thread ─────────────────────────────────────────────────────

    def _run(self):
        mp_pose   = mp.solutions.pose
        mp_draw   = mp.solutions.drawing_utils
        mp_styles = mp.solutions.drawing_styles
        LM        = mp_pose.PoseLandmark

        pose = mp_pose.Pose(
            static_image_mode=False,
            model_complexity=0,
            smooth_landmarks=True,
            min_detection_confidence=0.5,
            min_tracking_confidence=0.5,
        )

        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            print("[HandTracker] ERROR: cannot open webcam")
            return

        prev_now = pytime.time()

        while self._running:
            ok, frame = cap.read()
            if not ok:
                continue

            frame    = cv2.flip(frame, 1)   # mirror so preview feels natural
            rgb      = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            res      = pose.process(rgb)
            now      = pytime.time()
            frame_dt = max(0.0, now - prev_now)
            prev_now = now

            if res.pose_landmarks:
                lm   = res.pose_landmarks.landmark
                l_sh = lm[LM.LEFT_SHOULDER]
                r_sh = lm[LM.RIGHT_SHOULDER]
                l_wr = lm[LM.LEFT_WRIST]
                r_wr = lm[LM.RIGHT_WRIST]
                nose = lm[LM.NOSE]

                conf = min(l_wr.visibility, r_wr.visibility,
                           l_sh.visibility, r_sh.visibility)

                if conf >= MIN_VISIBILITY:

                    # ── Flying ───────────────────────────────────────────────
                    # MediaPipe z: smaller = closer to camera.
                    # Arms forward → wrist z drops below shoulder z.
                    l_fwd  = (l_wr.z < l_sh.z - FWD_Z_THRESHOLD and
                              abs(l_wr.y - l_sh.y) < FWD_Y_TOLERANCE)
                    r_fwd  = (r_wr.z < r_sh.z - FWD_Z_THRESHOLD and
                              abs(r_wr.y - r_sh.y) < FWD_Y_TOLERANCE)
                    flying = l_fwd and r_fwd

                    # ── Steering ─────────────────────────────────────────────
                    # Tilt right → left wrist drops (higher y) → positive roll
                    raw_roll  = float(np.clip((l_wr.y - r_wr.y) * 2.5, -1.0, 1.0))
                    sh_mid_y  = (l_sh.y + r_sh.y) / 2.0
                    wr_mid_y  = (l_wr.y + r_wr.y) / 2.0
                    raw_pitch = float(np.clip((sh_mid_y - wr_mid_y) * 3.0, -1.0, 1.0))

                    a = SMOOTHING
                    self._s_pitch = a * raw_pitch + (1 - a) * self._s_pitch
                    self._s_roll  = a * raw_roll  + (1 - a) * self._s_roll

                    # ── Punch detection (two-phase) ──────────────────────────
                    fire_l = fire_r = False

                    def _step(phase, cock_t, wrist_z, shoulder_z, last_fire_t):
                        behind  = wrist_z >  shoulder_z + COCK_Z_OFFSET
                        forward = wrist_z <  shoulder_z - FIRE_Z_OFFSET
                        fired   = False
                        if phase == 'idle':
                            if behind:
                                phase  = 'cocked'
                                cock_t = 0.0
                        else:  # cocked
                            cock_t += frame_dt
                            if forward and now - last_fire_t > PUNCH_COOLDOWN:
                                fired  = True
                                phase  = 'idle'
                                cock_t = 0.0
                            elif cock_t > COCK_TIMEOUT:
                                phase  = 'idle'   # timed out, reset quietly
                                cock_t = 0.0
                        return phase, cock_t, fired

                    self._l_phase, self._l_cock_t, fire_l = _step(
                        self._l_phase, self._l_cock_t, l_wr.z, l_sh.z, self._last_fire_l)
                    self._r_phase, self._r_cock_t, fire_r = _step(
                        self._r_phase, self._r_cock_t, r_wr.z, r_sh.z, self._last_fire_r)
                    if fire_l: self._last_fire_l = now
                    if fire_r: self._last_fire_r = now

                    # ── Launch detection (fist above head) ──────────────────
                    # MediaPipe Y: smaller = higher in frame.
                    # Fist above nose → wrist.y significantly less than nose.y
                    fist_up = (l_wr.y < nose.y - LAUNCH_Y_ABOVE_NOSE or
                               r_wr.y < nose.y - LAUNCH_Y_ABOVE_NOSE)

                    if fist_up:
                        self._launch_timer += frame_dt
                    else:
                        self._launch_timer = 0.0

                    launch_event = (self._launch_timer >= LAUNCH_HOLD_TIME and
                                    now - self._launch_last > LAUNCH_COOLDOWN)
                    if launch_event:
                        self._launch_last  = now
                        self._launch_timer = 0.0

                    with self._lock:
                        self.is_flying  = flying
                        self.pitch      = self._s_pitch
                        self.roll       = self._s_roll
                        self.confidence = conf
                        if fire_l:        self._fire_left    = True
                        if fire_r:        self._fire_right   = True
                        if launch_event:  self._launch_event = True

                    if self.show_preview:
                        label = "FLYING!" if flying else "Stretch arms FORWARD"
                        col   = (0, 220, 0) if flying else (0, 120, 255)
                        cv2.putText(frame, label,                     (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 1.0, col,           2)
                        cv2.putText(frame, f"Roll  {raw_roll:+.2f}",  (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.65,(255,255,255), 2)
                        cv2.putText(frame, f"Pitch {raw_pitch:+.2f}", (10, 90), cv2.FONT_HERSHEY_SIMPLEX, 0.65,(255,255,255), 2)
                        # Show live z-delta so user knows how close they are to thresholds
                        l_dz = l_wr.z - l_sh.z   # negative = forward, positive = behind
                        r_dz = r_wr.z - r_sh.z
                        lstate = "COCKED!" if self._l_phase == 'cocked' else ("FIRED!" if fire_l else "")
                        rstate = "COCKED!" if self._r_phase == 'cocked' else ("FIRED!" if fire_r else "")
                        l_col = (0,220,0) if self._l_phase=='cocked' else (200,200,200)
                        r_col = (0,220,0) if self._r_phase=='cocked' else (200,200,200)
                        cv2.putText(frame, f"L dz:{l_dz:+.3f} need>{COCK_Z_OFFSET:.2f} or<-{FIRE_Z_OFFSET:.2f}", (10,115), cv2.FONT_HERSHEY_SIMPLEX, 0.55, l_col, 1)
                        cv2.putText(frame, f"R dz:{r_dz:+.3f} need>{COCK_Z_OFFSET:.2f} or<-{FIRE_Z_OFFSET:.2f}", (10,135), cv2.FONT_HERSHEY_SIMPLEX, 0.55, r_col, 1)
                        if lstate: cv2.putText(frame, f"L: {lstate}", (10, 158), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0,200,255), 2)
                        if rstate: cv2.putText(frame, f"R: {rstate}", (10, 182), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0,200,255), 2)
                        if fist_up:
                            pct = min(self._launch_timer / LAUNCH_HOLD_TIME, 1.0)
                            cv2.putText(frame, f"LAUNCH {int(pct*100)}%", (10, 205), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0,255,255), 2)

                else:
                    with self._lock:
                        self.is_flying  = False
                        self.confidence = conf
                    if self.show_preview:
                        cv2.putText(frame, "Low visibility", (10, 32),
                                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 80, 255), 2)

                if self.show_preview:
                    mp_draw.draw_landmarks(
                        frame, res.pose_landmarks,
                        mp_pose.POSE_CONNECTIONS,
                        landmark_drawing_spec=mp_styles.get_default_pose_landmarks_style(),
                    )

            else:
                with self._lock:
                    self.is_flying  = False
                    self.confidence = 0.0
                if self.show_preview:
                    cv2.putText(frame, "No pose detected", (10, 32),
                                cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255), 2)

            if self.show_preview:
                try:
                    cv2.imshow("Pose Tracker — q to close", frame)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        self.show_preview = False
                        cv2.destroyAllWindows()
                except Exception:
                    self.show_preview = False

        cap.release()
        if self.show_preview:
            cv2.destroyAllWindows()
        pose.close()
        print("[HandTracker] stopped")

