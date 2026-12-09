"""Read-only Caddy throttle/gear trigger and ASURADA presentation timing.

Two ways to start a run, both only while moving forward (D/S/M):
  * Stomp: the pedal at or above STOMP_PCT for STOMP_HOLD_NS, in any forward gear.
    Hill climbs rarely go this deep; on the 2026-12-09 drives it only happened on
    the hard accelerations the driver wanted to see.
  * Shift: a shift from D (or any other gear) into S/M arms one run; the pedal at
    or above SHIFT_PCT for SHIFT_HOLD_NS starts it. Time the pedal was already
    deep before the shift counts, so flooring it and then pulling the paddle
    starts at once. The press must begin within ARM_WINDOW_NS of the shift.
A run ends on the brake, a warning, or the pedal staying below PEDAL_OFF_PCT for
PEDAL_RELEASE_NS. ASURADA never controls the car.

A run is CHARGE_NS of charge-up (bar fills, digits 0 -> 9, rising tone) followed by
the COUNTDOWN_NS countdown.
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
GEAR_D = 8
GEAR_S = 9
GEAR_M_LEVER = 13
GEAR_M_PADDLE = 14
BOOST_GEARS = (GEAR_S, GEAR_M_LEVER, GEAR_M_PADDLE)
FORWARD_GEARS = (GEAR_D, *BOOST_GEARS)
VALID_GEARS = (5, 6, 7, 8, 9, 10, 13, 14)

# 2026-12-09: on the drive the driver floors it first and pulls the paddle about 2 s
# later, and 39 % presses while slowing down also started runs. Deep presses only.
STOMP_PCT = 90.0
STOMP_HOLD_NS = 300_000_000
SHIFT_PCT = 60.0
SHIFT_HOLD_NS = 300_000_000
# A run ends only after the pedal stays below PEDAL_OFF_PCT for PEDAL_RELEASE_NS,
# so easing off a little mid-run does not end it.
PEDAL_OFF_PCT = 15.0
PEDAL_RELEASE_NS = 1_000_000_000
# The qualifying press must begin within this long after shifting into S/M.
ARM_WINDOW_NS = 10_000_000_000

CHARGE_NS = 1_000_000_000
COUNTDOWN_NS = 10_000_000_000
DURATION_NS = CHARGE_NS + COUNTDOWN_NS
HOLD_NS = 300_000_000
# The audio runs through the hold, where 0 stays on screen.
AUDIO_NS = DURATION_NS + HOLD_NS
# The bar has 16 segments; the charge-up lights one at a time.
CHARGE_STEPS = 16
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
# The speech clips peak around 0.47; this brings them to about 0.9 (loud enough in the car,
# fine on its own). Everything ends in soft_limit(), never a hard clip.
VOICE_GAIN = 1.9
# Seconds into the run, i.e. after the charge-up.
VOICE_CUES = (
  (1, "boost-start.wav"),
  (6, "five-second-callout.wav"),
  (8, "count-3.wav"),
  (9, "count-2.wav"),
  (10, "count-1.wav"),
)
LIMIT_KNEE = 0.8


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
  """Stomp or shift-then-accelerate; every decision is visible through `reason`."""

  def __init__(self):
    self.prev_gear = None
    self.shift_ns = 0       # when the driver shifted into S/M; 0 = not armed
    self.start_ns = 0
    self.deep_ns = 0        # since when the pedal has been at or above SHIFT_PCT
    self.stomp_ns = 0       # since when the pedal has been at or above STOMP_PCT
    self.stomp_ready = True  # a stomp needs the pedal to come back up after a run
    self.release_ns = 0     # when the pedal dropped below PEDAL_OFF_PCT during a run
    self.invalid_ns = 0     # when CAN input went missing during a run
    self.source = None      # "STOMP" or "SHIFT" for the current / last run
    self.reason = "INIT"    # why the trigger is idle, or why the last run ended

  def _stop(self, reason):
    # Any end of a run, or any invalid input, uses up the shift and the stomp.
    if self.start_ns:
      self.stomp_ready = False
    self.shift_ns = 0
    self.start_ns = 0
    self.release_ns = 0
    self.invalid_ns = 0
    self.reason = reason
    return 0

  def _start(self, now_ns, since_ns, hold_ns, source):
    # Pedal time before this call counts, so a press that is already long enough starts
    # START_LEAD_NS from now; otherwise exactly when the hold completes.
    self.start_ns = max(since_ns + hold_ns, now_ns + START_LEAD_NS)
    self.release_ns = 0
    self.source = source
    self.reason = "START"
    return self.start_ns

  def update(self, now_ns, gear, pedal, *, brake, alert, road_ready, valid=True):
    """Return the run start time (0 when idle). Read `reason` for why."""
    if not valid or gear not in VALID_GEARS or pedal is None:
      self.prev_gear = None
      self.deep_ns = self.stomp_ns = 0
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
    self.prev_gear = gear
    self.deep_ns = (self.deep_ns or now_ns) if pedal >= SHIFT_PCT else 0
    self.stomp_ns = (self.stomp_ns or now_ns) if pedal >= STOMP_PCT else 0
    if pedal < SHIFT_PCT:
      self.stomp_ready = True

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

    expired = False
    if not in_s_m:
      self.shift_ns = 0
    elif self.shift_ns and not self.deep_ns and now_ns - self.shift_ns > ARM_WINDOW_NS:
      # The press must begin inside the window; one that began in time may finish its hold.
      self.shift_ns = 0
      expired = True

    for blocked, reason in ((gear not in FORWARD_GEARS, "NOT_FORWARD"), (brake, "BRAKE"),
                            (alert, "ALERT"), (not road_ready, "ROAD_NOT_READY")):
      if blocked:
        self.reason = "WINDOW_EXPIRED" if expired else reason
        return 0

    if self.stomp_ns and self.stomp_ready and now_ns - self.stomp_ns >= STOMP_HOLD_NS - START_LEAD_NS:
      return self._start(now_ns, self.stomp_ns, STOMP_HOLD_NS, "STOMP")
    if self.shift_ns and self.deep_ns and now_ns - self.deep_ns >= SHIFT_HOLD_NS - START_LEAD_NS:
      return self._start(now_ns, self.deep_ns, SHIFT_HOLD_NS, "SHIFT")

    if expired:
      self.reason = "WINDOW_EXPIRED"
    elif self.deep_ns:
      self.reason = "HOLDING"
    elif self.shift_ns:
      self.reason = "ARMED"
    else:
      self.reason = "NOT_ARMED" if in_s_m else "NOT_S_M"
    return 0


def soft_limit(x, knee=LIMIT_KNEE):
  """Linear up to the knee, then a smooth tanh shoulder that levels off at 1."""
  x = np.asarray(x, dtype=np.float32)
  mag = np.abs(x)
  over = mag > knee
  if not np.any(over):
    return x
  out = x.copy()
  out[over] = np.sign(x[over]) * (knee + (1 - knee) * np.tanh((mag[over] - knee) / (1 - knee)))
  return out


def _blip(freq, seconds, *, decay, sweep_to=None):
  """A soft square (odd harmonics 1, 3, 5) with a 2 ms attack and exponential decay.

  Odd harmonics give the electronic edge; stopping at the 5th keeps it clean on the
  small speaker. sweep_to glides the pitch exponentially.
  """
  t = np.arange(int(seconds * SAMPLE_RATE), dtype=np.float64) / SAMPLE_RATE
  f = freq if sweep_to is None else freq * (sweep_to / freq) ** (t / seconds)
  phase = 2 * np.pi * np.cumsum(np.broadcast_to(f, t.shape)) / SAMPLE_RATE
  wave_ = np.sin(phase) + np.sin(3 * phase) / 3 + np.sin(5 * phase) / 5
  envelope = np.minimum(1.0, t / 0.002) * np.exp(-t / decay)
  envelope[-int(0.003 * SAMPLE_RATE):] *= np.linspace(1, 0, int(0.003 * SAMPLE_RATE))  # no click at the end
  return (wave_ * envelope / 1.4).astype(np.float32)


def _add(timeline, seconds, clip, gain):
  start = int(round(seconds * SAMPLE_RATE))
  end = min(len(timeline), start + len(clip))
  timeline[start:end] += clip[:end - start] * gain


def synth_effects():
  """The electronic effects, generated rather than shipped as files, cued to the animation.

  Charge-up: one pip per bar segment as it lights, two octaves up, over a rising hum,
  then a two-tone hit as the bar is full and 10 shows. Countdown: a tick each time the
  digit drops (3-2-1 higher), and a falling power-down while 0 holds on screen.
  """
  timeline = np.zeros(AUDIO_NS * SAMPLE_RATE // 1_000_000_000, dtype=np.float32)
  charge = CHARGE_NS / 1e9
  _add(timeline, 0.0, _blip(140, charge, decay=10.0, sweep_to=560) * np.linspace(0.3, 1.0, int(charge * SAMPLE_RATE)), 0.10)
  for segment in range(CHARGE_STEPS):
    _add(timeline, segment * charge / CHARGE_STEPS, _blip(330 * 4 ** (segment / (CHARGE_STEPS - 1)), 0.05, decay=0.025), 0.30)
  _add(timeline, charge, _blip(1320, 0.16, decay=0.06), 0.30)
  _add(timeline, charge, _blip(1980, 0.16, decay=0.05), 0.20)
  for second in range(1, 10):
    high = second >= 7  # the digit shows 3, 2, 1
    _add(timeline, charge + second, _blip(1500 if high else 1000, 0.05, decay=0.015), 0.26 if high else 0.20)
  _add(timeline, charge + 10, _blip(880, HOLD_NS / 1e9, decay=0.15, sweep_to=220), 0.30)
  return timeline


def load_audio(directory: Path):
  """Pre-mix the synthesized effects and the five speech clips on the sample clock."""
  timeline = synth_effects()
  for seconds, filename in VOICE_CUES:
    with wave.open(str(directory / filename), "rb") as clip:
      if (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) != (1, 2, SAMPLE_RATE):
        raise ValueError(f"Unexpected ASURADA clip format: {filename}")
      samples = np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
    _add(timeline, seconds, samples, VOICE_GAIN)
  return soft_limit(timeline)


def audio_slice(timeline, offset, frames):
  result = np.zeros(frames, dtype=np.float32)
  start = max(0, offset)
  stop = min(len(timeline), offset + frames)
  if stop > start:
    result[start - offset:stop - offset] = timeline[start:stop]
  return result
