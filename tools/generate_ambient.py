#!/usr/bin/env python3
"""Generate original, offline soundscapes as PCM WAV. Does not play audio."""
import argparse
from array import array
import math
from pathlib import Path
import random
import sys
import wave

RATE = 16000
KINDS = ("rain", "ocean", "forest")


def render(kind, minutes, output, seed=73):
    if kind not in KINDS or not 1 <= minutes <= 180:
        raise ValueError("Choose rain/ocean/forest and 1–180 minutes.")
    rng = random.Random(seed)
    size = int(minutes * 60 * RATE)
    # Filtered noise, slowly varying envelopes and occasional gentle synthetic
    # bird calls. Fixed conservative peak, no samples or recordings borrowed.
    low = slow = 0.0
    phase = 0.0
    chirp_start = -RATE
    chirp_end = -1
    chirp_freq = 1400
    chunk = array("h")
    with Path(output).open("xb") as file, wave.open(file, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(RATE)
        for i in range(size):
            n = rng.uniform(-1, 1)
            low += .027 * (n - low)
            slow += .0017 * (n - slow)
            t = i / RATE
            if kind == "rain":
                signal = .18 * (n-low) + .36 * low
            elif kind == "ocean":
                swell = .38 + .29 * math.sin(t * .74) + .13 * math.sin(t * .29)
                signal = swell * (.11*n + 1.4*low + 1.7*slow)
            else:
                signal = .09 * (n-low) + .22 * low
                if i > chirp_end + 2*RATE and rng.random() < 1/(RATE*4):
                    chirp_start = i
                    chirp_end = i + int(rng.uniform(.25,.55)*RATE)
                    chirp_freq = rng.uniform(1200,2200)
                    phase = 0
                if chirp_start <= i < chirp_end:
                    f = (i-chirp_start)/(chirp_end-chirp_start)
                    phase += (chirp_freq + 500*math.sin(math.pi*f))*2*math.pi/RATE
                    signal += .065*math.sin(phase)*math.sin(math.pi*f)**2
            fade = min(1, i/(RATE*2), (size-i-1)/(RATE*2))
            chunk.append(int(max(-.5,min(.5,signal))*fade*32767))
            if len(chunk) == RATE:
                if sys.byteorder != "little":
                    chunk.byteswap()
                audio.writeframesraw(chunk.tobytes())
                chunk = array("h")
        if chunk:
            if sys.byteorder != "little":
                chunk.byteswap()
            audio.writeframesraw(chunk.tobytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=KINDS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--minutes", type=int, default=30)
    parser.add_argument("--seed", type=int, default=73)
    args = parser.parse_args()
    render(args.kind, args.minutes, args.output, args.seed)
    print("Created:", args.output)
