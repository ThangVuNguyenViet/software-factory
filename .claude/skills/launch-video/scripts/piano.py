#!/usr/bin/env python3
"""Plays a list of key presses on a sampled piano, so the sound under a film starts on the frame the key is pressed.

  python3 -I piano.py keys.json samples/ out.wav --start 0.5 --length 21

keys.json: [{"seconds": 0.8, "keys": [76], "right": true}, ...] with MIDI numbers; a wrong key is cut short.
samples/: the Salamander Grand Piano, one velocity, files named A4v8.ogg, C4v8.ogg, D#4v8.ogg, F#4v8.ogg
(npm package @audio-samples/piano-velocity8). It is CC BY 3.0: credit "Salamander Grand Piano by Alexander Holm" in the post.
Needs numpy and ffmpeg.
"""
import argparse
import json
import pathlib
import subprocess
import wave

import numpy as np

RATE = 48000
SAMPLED = {0: "C", 3: "D#", 6: "F#", 9: "A"}
FADE = 0.25


def load(folder, cache, key):
    """The sample nearest to `key`, bent to its pitch."""
    nearest = min((k for k in range(21, 109) if k % 12 in SAMPLED), key=lambda k: abs(k - key))
    if nearest not in cache:
        file = folder / f"{SAMPLED[nearest % 12]}{nearest // 12 - 1}v8.ogg"
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(file), "-t", "7", "-ac", "2", "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True, check=True).stdout
        sound = np.frombuffer(raw, np.float32).reshape(-1, 2)
        cache[nearest] = sound[max(0, int(np.argmax(np.abs(sound).max(1) > 0.01)) - 60):]
    sound = cache[nearest]
    at = np.arange(0, len(sound) - 2, 2 ** ((key - nearest) / 12))
    whole = at.astype(int)
    part = (at - whole)[:, None].astype(np.float32)
    return sound[whole] * (1 - part) + sound[whole + 1] * part


def held(at, key, right, presses):
    """How long a press sounds: lightly pedalled, up to the next press of the same key; the last ones ring."""
    if not right:
        return 1.0
    if at > presses[-1][0] - 0.4:
        return 4.5
    again = [t for t, k, _ in presses if k == key and t > at]
    return min(2.2 if key < 60 else 1.1, again[0] - at if again else 9)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("keys", type=pathlib.Path)
    parser.add_argument("samples", type=pathlib.Path)
    parser.add_argument("out")
    parser.add_argument("--start", type=float, default=0, help="second of the recording the film starts at")
    parser.add_argument("--length", type=float, required=True, help="seconds of sound")
    args = parser.parse_args()
    presses = [(cue["seconds"] - args.start, key, cue["right"]) for cue in json.loads(args.keys.read_text()) for key in cue["keys"]]
    mix = np.zeros((int(args.length * RATE), 2), np.float32)
    cache = {}
    for number, (at, key, right) in enumerate(presses):
        first = int(at * RATE)
        if not 0 <= first < len(mix):
            continue
        note = load(args.samples, cache, key)[:int((held(at, key, right, presses) + FADE) * RATE)].copy()
        fade = min(len(note), int(FADE * RATE))
        note[-fade:] *= np.linspace(1, 0, fade)[:, None] ** 2
        note = note[:len(mix) - first] * (0.55 if key < 60 else 0.8) * (1 + 0.08 * np.sin(number * 1.7))
        mix[first:first + len(note)] += note
    for delay, level in ((0.031, 0.16), (0.047, 0.12), (0.071, 0.08)):  # a small room
        by = int(delay * RATE)
        mix[by:] += mix[:-by][:, ::-1].copy() * level
    mix *= 0.8 / np.abs(mix).max()
    with wave.open(args.out, "wb") as file:
        file.setnchannels(2)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes((mix * 32767).astype(np.int16).tobytes())


if __name__ == "__main__":
    main()
