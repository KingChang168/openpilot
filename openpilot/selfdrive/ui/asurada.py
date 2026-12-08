"""Read-only Caddy throttle/gear trigger and ASURADA presentation timing.

A shift from D (or any other gear) into S/M arms one run. If the driver starts
accelerating within ARM_WINDOW_NS of that shift (pedal at or above PEDAL_ON_PCT
for PEDAL_HOLD_NS, no brake), the countdown starts. Staying in S/M, e.g. for a
hill climb, never re-arms. A run ends on the brake, an openpilot alert, or the
pedal staying below PEDAL_OFF_PCT for PEDAL_RELEASE_NS. A downshift for engine
braking has no pedal, so it only triggers if the driver accelerates within the
window. ASURADA never controls the car.
"""

from pathlib import Path
import wave

import numpy as np


PARAM = "AsuradaBoostEnabled"
CADDY = "VOLKSWAGEN_CADDY_MK5"

GATEWAY_ADDRESS = 0x3DC  # Gateway_73
MOTOR_51_ADDRESS = 0x10B  # Motor_51

# Gateway_73.GE_Fahrstufe as seen on the Caddy in 2026-12-07/08 logs:
#   8 = D, 9 = S (lever), 13 = M (lever in the tiptronic gate),
#   14 = temporary manual from D via the paddles (reverts to D by itself).
GEAR_S = 9
GEAR_M_LEVER = 13
GEAR_M_PADDLE = 14
BOOST_GEARS = (GEAR_S, GEAR_M_LEVER, GEAR_M_PADDLE)
VALID_GEARS = (5, 6, 7, 8, 9, 10, 13, 14)

# Pedal thresholds with hysteresis. A press of PEDAL_ON_PCT held for PEDAL_HOLD_NS
# starts a run; it only ends after the pedal stays below PEDAL_OFF_PCT for
# PEDAL_RELEASE_NS, so easing off a little mid-run does not end it.
PEDAL_ON_PCT = 20.0
PEDAL_OFF_PCT = 15.0
PEDAL_HOLD_NS = 500_000_000
PEDAL_RELEASE_NS = 1_000_000_000
# The qualifying press must begin within this long after shifting into S/M.
ARM_WINDOW_NS = 10_000_000_000

DURATION_NS = 10_000_000_000
HOLD_NS = 300_000_000
# Commit this much before the presentation time so soundd can line up audio.
START_LEAD_NS = 200_000_000
FRESH_NS = 200_000_000
# The caller samples now_ns before draining the socket, so a packet published during the
# drain is stamped slightly after now_ns. Those are the freshest samples, not stale ones;
# rejecting them ended every run on the 2026-12-08 drive (1866 false CAN_INVALIDs).
FUTURE_NS = 50_000_000
# During a run, CAN input may be missing or invalid this long before the run ends.
INVALID_GRACE_NS = 300_000_000
SAMPLE_RATE = 48_000
# load_audio() normalizes the mixed timeline to this peak; soundd plays it at full volume.
PEAK = 0.95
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


def accel_pedal(frames):
  for frame in reversed(frames):
    if frame.address == MOTOR_51_ADDRESS and frame.src == 0 and len(frame.dat) >= 4:
      # Motor_51.Accel_Pedal_Pressure: start bit 12, width 9, Intel, 0.4 %/bit.
      return ((int.from_bytes(frame.dat[:4], "little") >> 12) & 0x1FF) * 0.4
  return None


def fresh(now_ns, stamp_ns):
  return stamp_ns != 0 and -FUTURE_NS <= now_ns - stamp_ns < FRESH_NS


# selfdriveState.alertStatus: 0 normal, 1 userPrompt, 2 critical.
ALERT_STATUS_NORMAL = 0
# AudibleAlert: warningSoft, warningImmediate, prompt, promptRepeat, promptDistracted.
# engage / disengage / refuse and other chimes are informational.
WARNING_SOUNDS = (4, 5, 6, 7, 8)


def is_warning(alert_status, alert_sound):
  """Only warnings stop ASURADA; ACC/MADS state and informational alerts are covered."""
  return alert_status != ALERT_STATUS_NORMAL or alert_sound in WARNING_SOUNDS


class BoostTrigger:
  """One run per shift into S/M; every decision is visible through `reason`."""

  def __init__(self):
    self.prev_gear = None
    self.shift_ns = 0       # when the driver shifted into S/M; 0 = not armed
    self.start_ns = 0
    self.press_ns = 0       # when the current qualifying press began
    self.release_ns = 0     # when the pedal dropped below the threshold during a run
    self.invalid_ns = 0     # when CAN input went missing during a run
    self.reason = "INIT"    # why the trigger is idle, or why the last run ended

  def _stop(self, reason):
    # Any end of a run, or any invalid input, uses up the shift.
    self.shift_ns = 0
    self.start_ns = 0
    self.press_ns = 0
    self.release_ns = 0
    self.invalid_ns = 0
    self.reason = reason
    return 0

  def _idle(self, reason):
    self.press_ns = 0
    self.reason = reason
    return 0

  def update(self, now_ns, gear, pedal, *, brake, alert, road_ready, valid=True):
    """Return the countdown start time (0 when idle). Read `reason` for why."""
    if not valid or gear not in VALID_GEARS or pedal is None:
      self.prev_gear = None
      if valid and self.start_ns:
        # A brief CAN gap mid-run keeps the run; only a sustained one ends it.
        self.invalid_ns = self.invalid_ns or now_ns
        if now_ns - self.invalid_ns < INVALID_GRACE_NS and now_ns < self.start_ns + DURATION_NS + HOLD_NS:
          return self.start_ns
      return self._stop("CAN_INVALID" if valid else "STATE_INVALID")
    self.invalid_ns = 0

    in_s_m = gear in BOOST_GEARS
    if in_s_m and self.prev_gear is not None and self.prev_gear not in BOOST_GEARS and not self.start_ns:
      # D -> S, D -> M (paddle) or any other verified gear -> S/M. S <-> M is not a new shift.
      self.shift_ns = now_ns
      self.press_ns = 0
    self.prev_gear = gear
    pressed = pedal >= PEDAL_ON_PCT

    if self.start_ns:
      held = pedal >= PEDAL_OFF_PCT
      # Shifting back to D mid-run (lever S/M -> D, or the paddle mode reverting) keeps
      # the run while the driver is still accelerating; only the driver's inputs end it.
      if brake:
        return self._stop("BRAKE")
      if alert:
        return self._stop("ALERT")
      if not road_ready:
        return self._stop("ROAD_NOT_READY")
      if not held and now_ns < self.start_ns:
        # Lifted during the lead-in: never show a run that did not happen.
        return self._stop("PEDAL_RELEASED")
      if held:
        self.release_ns = 0
      else:
        self.release_ns = self.release_ns or now_ns
        if now_ns - self.release_ns >= PEDAL_RELEASE_NS:
          return self._stop("PEDAL_RELEASED")
      if now_ns >= self.start_ns + DURATION_NS + HOLD_NS:
        return self._stop("COMPLETE")
      return self.start_ns

    if not in_s_m:
      self.shift_ns = 0
      return self._idle("NOT_S_M")
    if not self.shift_ns:
      return self._idle("NOT_ARMED")
    # The press must begin inside the window; one that began in time may finish its hold.
    if not self.press_ns and now_ns - self.shift_ns > ARM_WINDOW_NS:
      return self._stop("WINDOW_EXPIRED")

    for blocked, reason in ((not pressed, "ARMED"), (brake, "BRAKE"),
                            (alert, "ALERT"), (not road_ready, "ROAD_NOT_READY")):
      if blocked:
        return self._idle(reason)

    self.press_ns = self.press_ns or now_ns
    if now_ns - self.press_ns >= PEDAL_HOLD_NS - START_LEAD_NS:
      self.start_ns = self.press_ns + PEDAL_HOLD_NS
      self.release_ns = 0
      self.reason = "START"
      return self.start_ns
    self.reason = "HOLDING"
    return 0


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
  # The clips peak around 0.47, too quiet in the car; bring the whole mix up to PEAK.
  peak = float(np.abs(timeline).max())
  if peak > 0:
    timeline *= PEAK / peak
  return np.clip(timeline, -1.0, 1.0)


def audio_slice(timeline, offset, frames):
  result = np.zeros(frames, dtype=np.float32)
  start = max(0, offset)
  stop = min(len(timeline), offset + frames)
  if stop > start:
    result[start - offset:stop - offset] = timeline[start:stop]
  return result
