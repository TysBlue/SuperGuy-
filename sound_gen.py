"""
sound_gen.py — Procedurally generate all game sound effects as WAV files.
Called once at startup; skips files that already exist.
"""

import os
import wave
import numpy as np

SR = 22050  # sample rate


def _save(path, samples):
    data = np.clip(samples, -32767, 32767).astype(np.int16)
    with wave.open(path, 'w') as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(data.tobytes())


def generate_all(folder):
    """Generate all sounds into folder. Skips files that already exist."""

    # ── Wind (looping ambient) ────────────────────────────────────────────────
    p = os.path.join(folder, 'wind.wav')
    if not os.path.exists(p):
        dur  = 3.0
        n    = int(SR * dur)
        rng  = np.random.RandomState(1)
        raw  = rng.normal(0, 1, n)
        k    = np.ones(120) / 120           # low-pass blur = airy rush
        filt = np.convolve(raw, k, 'same')
        filt /= np.max(np.abs(filt)) + 1e-9
        _save(p, filt * 26000)

    # ── Fireball (crackling fire burst + forward whoosh) ─────────────────────
    p = os.path.join(folder, 'whoosh.wav')
    if not os.path.exists(p):
        dur = 0.45
        t   = np.linspace(0, dur, int(SR * dur))
        rng = np.random.RandomState(7)
        # Fire crackle: high-pass noise
        noise  = rng.normal(0, 1, len(t))
        kernel = np.ones(4) / 4
        lp     = np.convolve(noise, kernel, 'same')
        crackle = noise - lp                        # high-freq crackle
        # Rising mid-freq tone for the "fwoosh" character
        freq   = 280 + t * 420
        phase  = np.cumsum(2 * np.pi * freq / SR)
        tone   = np.sin(phase) * 0.4
        # Combine: sharp attack, moderate decay
        env    = np.minimum(t * 60, 1.0) * np.exp(-t * 4.5)
        mixed  = (crackle * 0.6 + tone) * env
        mixed /= np.max(np.abs(mixed)) + 1e-9
        _save(p, mixed * 27000)

    # ── Explosion ─────────────────────────────────────────────────────────────
    p = os.path.join(folder, 'explode.wav')
    if not os.path.exists(p):
        dur = 1.1
        t   = np.linspace(0, dur, int(SR * dur))
        rng = np.random.RandomState(2)
        noise  = rng.normal(0, 1, len(t))
        thud   = np.sin(2 * np.pi * 55 * t) * 0.7
        crack  = np.sin(2 * np.pi * 180 * t) * 0.3
        env    = np.exp(-t * 4) * np.minimum(t * 50, 1.0)
        mixed  = (noise + thud + crack) * env
        mixed /= np.max(np.abs(mixed)) + 1e-9
        _save(p, mixed * 28000)

    # ── Launch jump ───────────────────────────────────────────────────────────
    p = os.path.join(folder, 'launch.wav')
    if not os.path.exists(p):
        dur = 0.55
        t   = np.linspace(0, dur, int(SR * dur))
        # Rising tone + noise burst
        freq  = 120 + t * 600
        phase = np.cumsum(2 * np.pi * freq / SR)
        rng   = np.random.RandomState(3)
        noise = rng.normal(0, 0.35, len(t))
        env   = np.exp(-t * 2.5) * np.minimum(t * 25, 1.0)
        mixed = (np.sin(phase) * 0.7 + noise) * env
        _save(p, mixed * 28000)

    # ── Intro rush (long rising wind for takeoff sequence) ───────────────────
    p = os.path.join(folder, 'rush.wav')
    if not os.path.exists(p):
        dur = 4.5
        t   = np.linspace(0, dur, int(SR * dur))
        rng = np.random.RandomState(4)
        raw = rng.normal(0, 1, len(t))
        # Progressive high-pass: thin shriek as speed increases
        k_size = np.clip((1 - t / dur) * 200, 5, 200).astype(int)
        filt = raw.copy()
        for i in range(len(t)):
            k = k_size[i]
            lo = max(0, i - k)
            filt[i] = raw[i] - np.mean(raw[lo:i+1])
        # Envelope: fade in over first second, hold, fade out at end
        env = np.minimum(t / 0.8, 1.0) * np.minimum((dur - t) / 0.4, 1.0)
        filt *= env
        filt /= np.max(np.abs(filt)) + 1e-9
        _save(p, filt * 29000)
