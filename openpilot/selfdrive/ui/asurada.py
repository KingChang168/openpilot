"""Read-only Caddy gear trigger and ASURADA presentation timing."""

from pathlib import Path
import wave

import numpy as np


PARAM = "AsuradaBoostEnabled"
CADDY = "VOLKSWAGEN_CADDY_MK5"
GATEWAY_ADDRESS = 0x3DC
# Provisional Caddy trigger codes, not a definition of the individual manual gears.
# Do not add other raw values until a labeled shift log confirms them.
BOOST_GEARS = (9, 13)
# An unverified value must neither trigger nor re-arm the countdown.
VALID_GEARS = (5, 6, 7, 8, 9, 10, 13)
DURATION_NS = 10_000_000_000
HOLD_NS = 300_000_000
START_LEAD_NS = 200_000_000
FRESH_NS = 200_000_000
SAMPLE_RATE = 48_000
VOICE_CUES = (
  (0, "boost-start.wav"),
  (5, "five-second-callout.wav"),
  (7, "count-3.wav"),
  (8, "count-2.wav"),
  (9, "count-1.wav"),
)


def gateway_gear(frames):
  for frame in reversed(frames):
    if frame.address == GATEWAY_ADDRESS and frame.src == 0 and len(frame.dat) == 8:
      # Gateway_73.GE_Fahrstufe: start bit 40, width 4, Intel.
      return frame.dat[5] & 0xF
  return None


def fresh(now_ns, stamp_ns):
  return stamp_ns != 0 and 0 <= now_ns - stamp_ns < FRESH_NS


def stopped_without_brake(car_state):
  return car_state.canValid and car_state.standstill and car_state.vEgoRaw == 0 and not car_state.brakePressed


class GearTrigger:
  def __init__(self):
    self.gear = None
    self.start_ns = 0
    self.pending_until_ns = 0
    self.presented = False

  def _cancel(self):
    self.start_ns = 0
    self.pending_until_ns = 0

  def update(self, now_ns, gear, allowed, *, road_ready):
    gear = gear if gear in VALID_GEARS else None
    changed = self.gear is not None and self.gear != gear
    self.gear = gear
    if gear not in BOOST_GEARS:
      # Reset a completed/cancelled run only on a verified exit from S/M.
      if gear is not None:
        self.presented = False
      self._cancel()
      return 0
    if not allowed:
      self._cancel()
      return 0

    if self.start_ns:
      if not road_ready or now_ns >= self.start_ns + DURATION_NS + HOLD_NS:
        self._cancel()
        return 0
      if now_ns >= self.start_ns:
        self.presented = True
      return self.start_ns

    # S/M transitions can retry a missed trigger, but not a countdown that
    # was already shown. Never start just because the brake was released.
    if changed and not self.presented:
      self.pending_until_ns = now_ns + FRESH_NS
    if now_ns >= self.pending_until_ns:
      self.pending_until_ns = 0
    elif road_ready:
      self.start_ns = now_ns + START_LEAD_NS
      self.pending_until_ns = 0
    return self.start_ns


def load_audio(directory: Path):
  """Pre-mix the ten quiet ticks and the five speech clips on the sample clock."""
  timeline = np.zeros(10 * SAMPLE_RATE, dtype=np.float32)
  beep = None
  for seconds, filename in (*VOICE_CUES, (0, "beep.wav")):
    with wave.open(str(directory / filename), "rb") as clip:
      if (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) != (1, 2, SAMPLE_RATE):
        raise ValueError(f"Unexpected ASURADA clip format: {filename}")
      samples = np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
    if filename == "beep.wav":
      beep = samples * 0.20
    else:
      start = seconds * SAMPLE_RATE
      timeline[start:start + len(samples)] += samples
  if beep is not None:
    for second in range(10):
      start = second * SAMPLE_RATE + SAMPLE_RATE // 2
      timeline[start:start + len(beep)] += beep
  return np.clip(timeline, -1.0, 1.0)


def audio_slice(timeline, offset, frames):
  result = np.zeros(frames, dtype=np.float32)
  start = max(0, offset)
  stop = min(len(timeline), offset + frames)
  if stop > start:
    result[start - offset:stop - offset] = timeline[start:stop]
  return result
