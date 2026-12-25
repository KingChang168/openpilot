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
# 2026-12-24: was 60; the driver wants a deeper press before it starts.
SHIFT_PCT = 80.0
SHIFT_HOLD_NS = 300_000_000
# After a run the pedal must come back up below this before another stomp counts.
STOMP_REARM_PCT = 60.0
# A run ends only after the pedal stays below PEDAL_OFF_PCT for PEDAL_RELEASE_NS,
# so easing off a little mid-run does not end it.
PEDAL_OFF_PCT = 15.0
PEDAL_RELEASE_NS = 1_000_000_000
# The qualifying press must begin within this long after shifting into S/M.
ARM_WINDOW_NS = 10_000_000_000

# 2026-12-09: about 0.7 s; 1 s felt too long.
CHARGE_NS = 700_000_000
COUNTDOWN_NS = 10_000_000_000
DURATION_NS = CHARGE_NS + COUNTDOWN_NS
HOLD_NS = 300_000_000
# The audio runs through the hold, where 0 stays on screen.
AUDIO_NS = DURATION_NS + HOLD_NS
# The bar has 10 segments (experiment); the charge-up lights one at a time, one bleep each.
CHARGE_STEPS = 10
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
# Seconds into the run. The first line starts 80 % into the charge-up; the rest are
# seconds into the countdown, when 5, 3, 2 and 1 show.
_CHARGE_S = CHARGE_NS / 1e9
VOICE_CUES = (
  (0.8 * _CHARGE_S, "boost-start.wav"),
  (_CHARGE_S + 5, "five-second-callout.wav"),
  (_CHARGE_S + 7, "count-3.wav"),
  (_CHARGE_S + 8, "count-2.wav"),
  (_CHARGE_S + 9, "count-1.wav"),
)
# Seconds of each clip to keep. count-3 ends in an engine-like hum after the voice
# (from 0.26 s, ~400 Hz), which the driver did not want.
VOICE_KEEP = {"count-3.wav": 0.25}
VOICE_FADE_S = 0.01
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
# log.SelfdriveState.AudibleAlert: warningSoft, warningImmediateSystem, prompt, promptRepeat,
# promptDistracted, preAlert (first "Pay Attention", sent with a normal alertStatus),
# warningImmediateUser. engage / disengage / refuse / complete are informational.
WARNING_SOUNDS = (4, 5, 6, 7, 8, 9, 11)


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
    if pedal < STOMP_REARM_PCT:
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


def _envelope(n, *, attack, decay):
  t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
  env = np.minimum(1.0, t / attack) * np.exp(-t / decay)
  fade = min(n, int(0.004 * SAMPLE_RATE))
  env[n - fade:] *= np.linspace(1, 0, fade)  # no click at the end
  return env


def _bleep(freq, seconds, *, decay, bend=1.04, sweep_to=None, harmonics=(1.0, 0.6, 0.25)):
  """A computer bleep: strong 2nd harmonic, a slight upward bend over its length.

  sweep_to replaces the bend with an exponential glide (whine, power-down).
  """
  n = int(seconds * SAMPLE_RATE)
  t = np.arange(n, dtype=np.float64) / SAMPLE_RATE
  end = sweep_to if sweep_to is not None else freq * bend
  f = freq * (end / freq) ** (t / seconds)
  phase = 2 * np.pi * np.cumsum(f) / SAMPLE_RATE
  wave_ = sum(gain * np.sin((k + 1) * phase) for k, gain in enumerate(harmonics))
  return (wave_ * _envelope(n, attack=0.002, decay=decay) / sum(harmonics)).astype(np.float32)


def _noise(seconds, lo, hi, *, attack, decay, seed):
  """Band-limited noise burst: the hiss of the boost firing."""
  n = int(seconds * SAMPLE_RATE)
  spectrum = np.fft.rfft(np.random.default_rng(seed).standard_normal(n))
  freqs = np.fft.rfftfreq(n, 1 / SAMPLE_RATE)
  spectrum[(freqs < lo) | (freqs > hi)] = 0
  hiss = np.fft.irfft(spectrum, n)
  hiss /= np.abs(hiss).max()
  return (hiss * _envelope(n, attack=attack, decay=decay)).astype(np.float32)


def _add(timeline, seconds, clip, gain):
  start = int(round(seconds * SAMPLE_RATE))
  end = min(len(timeline), start + len(clip))
  timeline[start:end] += clip[:end - start] * gain


def synth_effects():
  """The electronic effects, generated rather than shipped as files, cued to the animation.

  In the style of a race-car AI computer (2026-12-09 reference): chattering bleeps
  that bend up, a high turbine whine that rises, and a hiss as the boost fires. All synthesized here; no recorded effects.

  Charge-up: one bleep per bar segment as it lights, pitches jumping around a register
  that climbs, over a rising whine; the boost hiss fires as the bar is full and 10 shows.
  Countdown: a double bleep each time the digit drops (3-2-1 higher). Nothing at the end
  (2026-12-09: no thump at full, no power-down).
  """
  timeline = np.zeros(AUDIO_NS * SAMPLE_RATE // 1_000_000_000, dtype=np.float32)
  charge = CHARGE_NS / 1e9
  rng = np.random.default_rng(20261209)
  _add(timeline, 0.0, _bleep(3400, charge, decay=10.0, sweep_to=5200, harmonics=(1.0,)) * np.linspace(0.2, 1.0, int(charge * SAMPLE_RATE)), 0.10)
  step = charge / CHARGE_STEPS
  for segment in range(CHARGE_STEPS):
    register = 600 * 3 ** (segment / (CHARGE_STEPS - 1))  # 600 -> 1800 Hz
    _add(timeline, segment * step, _bleep(register * rng.uniform(1.0, 1.7), min(0.055, step), decay=0.04), 0.30)
  # The boost fires: the hiss swells in as the bar is full.
  _add(timeline, charge, _noise(0.5, 1500, 9000, attack=0.04, decay=0.16, seed=1), 0.30)
  for second in range(1, 10):
    high = second >= 7  # the digit shows 3, 2, 1
    base = 1900 if high else 1300
    _add(timeline, charge + second, _bleep(base, 0.045, decay=0.03), 0.24)
    _add(timeline, charge + second + 0.06, _bleep(base * 1.5, 0.045, decay=0.03), 0.24)
  return timeline


def load_audio(directory: Path):
  """Pre-mix the synthesized effects and the five speech clips on the sample clock."""
  timeline = synth_effects()
  for seconds, filename in VOICE_CUES:
    with wave.open(str(directory / filename), "rb") as clip:
      if (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) != (1, 2, SAMPLE_RATE):
        raise ValueError(f"Unexpected ASURADA clip format: {filename}")
      samples = np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
    if filename in VOICE_KEEP:
      samples = samples[:int(VOICE_KEEP[filename] * SAMPLE_RATE)].copy()
      fade = int(VOICE_FADE_S * SAMPLE_RATE)
      samples[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
    _add(timeline, seconds, samples, VOICE_GAIN)
  return soft_limit(timeline)


def audio_slice(timeline, offset, frames):
  result = np.zeros(frames, dtype=np.float32)
  start = max(0, offset)
  stop = min(len(timeline), offset + frames)
  if stop > start:
    result[start - offset:stop - offset] = timeline[start:stop]
  return result
