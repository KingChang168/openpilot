from pathlib import Path
import re
from types import SimpleNamespace
import unittest
import wave

import numpy as np

from openpilot.selfdrive.ui.asurada import (
  ARM_WINDOW_NS, AUDIO_NS, CHARGE_NS, CHARGE_STEPS, DURATION_NS, FRESH_NS, FUTURE_NS, HOLD_NS, INVALID_GRACE_NS, LIMIT_KNEE,
  PEDAL_RELEASE_NS, SAMPLE_RATE, SHIFT_HOLD_NS, START_LEAD_NS, STOMP_HOLD_NS, VOICE_CUES, VOICE_FADE_S, VOICE_GAIN, VOICE_KEEP,
  WARNING_SOUNDS,
  BoostTrigger, accel_pedal, audio_slice, fresh, gateway_gear, is_warning, load_audio, soft_limit, synth_effects,
)

N, D, S, M, PADDLE = 6, 8, 9, 13, 14
MS = 1_000_000
STOMP_MS = STOMP_HOLD_NS // MS
SHIFT_MS = SHIFT_HOLD_NS // MS
WINDOW_MS = ARM_WINDOW_NS // MS
GRACE_MS = INVALID_GRACE_NS // MS
FLOOR, DEEP, MILD = 95, 85, 40


class Drive:
  """Feed a BoostTrigger at 20 ms steps, like the 50 Hz pedal signal."""

  def __init__(self):
    self.trigger = BoostTrigger()
    self.now = 1_000_000_000

  def step(self, gear, pedal, ms=20, brake=False, alert=False, road_ready=True, valid=True):
    start = 0
    for _ in range(max(1, ms // 20)):
      self.now += 20 * MS
      start = self.trigger.update(self.now, gear, pedal, brake=brake, alert=alert, road_ready=road_ready, valid=valid)
    return start

  def shift(self, to_gear, pedal=0, frm=D, **kwargs):
    self.step(frm, pedal, **kwargs)
    return self.step(to_gear, pedal, **kwargs)

  def run(self, gear=D, pedal=FLOOR):
    """Start a run by flooring it and return its start time."""
    first = self.now + 20 * MS
    start = self.step(gear, pedal, ms=STOMP_MS)
    assert start == first + STOMP_HOLD_NS, (start, first)
    return start


class TestParsing(unittest.TestCase):
  def test_gateway_bus_and_payload(self):
    frame = SimpleNamespace(address=0x3DC, src=0, dat=bytes((0, 0, 0, 0, 0, 0xAD, 0, 0)))
    self.assertEqual(gateway_gear([frame]), 13)
    frame.src = 128
    self.assertIsNone(gateway_gear([frame]))
    frame.src = 0
    frame.dat = b"short"
    self.assertIsNone(gateway_gear([frame]))

  def test_motor_51_pedal(self):
    # Real frame from the 2026-12-08 drive: 0x5B raw -> 36.4 %
    dat = bytes.fromhex("cbbf050000507efe000000020008ff0100000000000000000000000000000000")
    self.assertAlmostEqual(accel_pedal([SimpleNamespace(address=0x10B, src=0, dat=dat)]), 36.4)
    self.assertIsNone(accel_pedal([SimpleNamespace(address=0x10B, src=128, dat=dat)]))

  def test_fresh(self):
    self.assertTrue(fresh(FRESH_NS, 1))
    self.assertFalse(fresh(FRESH_NS + 1, 1))
    self.assertFalse(fresh(FRESH_NS, 0))
    # Stamped just after now_ns was sampled: read during the same drain, so it is fresh.
    self.assertTrue(fresh(FRESH_NS, FRESH_NS + FUTURE_NS))
    self.assertFalse(fresh(FRESH_NS, FRESH_NS + FUTURE_NS + 1))

  def test_only_warnings_block(self):
    self.assertFalse(is_warning(0, 0))
    self.assertFalse(is_warning(0, 1))  # engage chime
    self.assertTrue(is_warning(1, 0))
    self.assertTrue(is_warning(0, 5))
    self.assertTrue(is_warning(0, 9))  # first "Pay Attention": normal status, preAlert sound
    self.assertTrue(is_warning(0, 11))  # warningImmediateUser

  def test_every_alert_sound_is_classified(self):
    # Read the schema itself, so a sound added upstream fails here until it is classified.
    schema = (Path(__file__).resolve().parents[3] / "cereal/log.capnp").read_text(encoding="utf-8")
    body = re.search(r"enum AudibleAlert \{(.*?)\}", schema, re.DOTALL).group(1)
    sounds = {name: int(number) for name, number in re.findall(r"(\w+) @(\d+);", body)}
    informational = {"none", "engage", "disengage", "refuse", "complete"}
    self.assertEqual({number for name, number in sounds.items() if name not in informational}, set(WARNING_SOUNDS))


class TestStomp(unittest.TestCase):
  def test_floor_it_in_any_forward_gear_starts(self):
    for gear in (D, S, M, PADDLE):
      d = Drive()
      d.step(gear, 0)
      first = d.now + 20 * MS
      # Committed START_LEAD_NS early so soundd can line up the audio.
      self.assertEqual(d.step(gear, FLOOR, ms=STOMP_MS - START_LEAD_NS // MS), 0)
      self.assertEqual(d.trigger.reason, "HOLDING")
      self.assertEqual(d.step(gear, FLOOR), first + STOMP_HOLD_NS)
      self.assertEqual((d.trigger.reason, d.trigger.source), ("START", "STOMP"))

  def test_short_stab_or_not_quite_floored_does_not_start(self):
    d = Drive()
    self.assertEqual(d.step(D, FLOOR, ms=STOMP_MS - START_LEAD_NS // MS - 20), 0)
    self.assertEqual(d.step(D, 50), 0)
    self.assertEqual(d.step(D, FLOOR, ms=STOMP_MS - START_LEAD_NS // MS - 20), 0)
    self.assertEqual(d.step(D, 85, ms=5000), 0)

  def test_not_in_neutral_or_reverse(self):
    d = Drive()
    self.assertEqual(d.step(N, FLOOR, ms=2000), 0)
    self.assertEqual(d.trigger.reason, "NOT_FORWARD")

  def test_needs_a_new_press_after_a_run(self):
    d = Drive()
    start = d.run()
    self.assertEqual(d.step(D, FLOOR, ms=(start + DURATION_NS + HOLD_NS - d.now) // MS), 0)
    self.assertEqual(d.trigger.reason, "COMPLETE")
    self.assertEqual(d.step(D, FLOOR, ms=2000), 0)  # still floored: no second run
    d.step(D, 65)  # eased off, but not back up: still no second run
    self.assertEqual(d.step(D, FLOOR, ms=2000), 0)
    d.step(D, 50)  # back up below STOMP_REARM_PCT
    d.run()

  def test_brake_blocks(self):
    d = Drive()
    self.assertEqual(d.step(D, FLOOR, ms=1000, brake=True), 0)
    self.assertEqual(d.trigger.reason, "BRAKE")


class TestShift(unittest.TestCase):
  def test_shift_then_deep_press_starts(self):
    for gear in (S, M, PADDLE):
      d = Drive()
      d.shift(gear)
      self.assertEqual(d.trigger.reason, "ARMED")
      self.assertEqual(d.step(gear, 0, ms=3000), 0)
      first = d.now + 20 * MS
      self.assertEqual(d.step(gear, DEEP, ms=SHIFT_MS - START_LEAD_NS // MS), 0)
      self.assertEqual(d.step(gear, DEEP), first + SHIFT_HOLD_NS)
      self.assertEqual(d.trigger.source, "SHIFT")

  def test_floored_then_paddle_starts_at_the_shift(self):
    # 2026-12-09: the driver floors it, then pulls the paddle ~2 s later.
    d = Drive()
    self.assertEqual(d.step(D, DEEP, ms=2000), 0)
    start = d.shift(PADDLE, DEEP)
    self.assertEqual(start, d.now + START_LEAD_NS)
    self.assertEqual(d.trigger.source, "SHIFT")

  def test_mild_press_after_shift_does_not_start(self):
    # 2026-12-09: 39 % while slowing down started a run. Not any more.
    d = Drive()
    d.shift(PADDLE, MILD)
    self.assertEqual(d.step(PADDLE, MILD, ms=5000), 0)
    # 2026-12-24: 60-79 % used to start; now it takes 80 %.
    self.assertEqual(d.step(PADDLE, 79, ms=5000), 0)

  def test_shift_threshold(self):
    d = Drive()
    d.shift(PADDLE)
    self.assertEqual(d.step(PADDLE, 79.6, ms=1000), 0)
    self.assertTrue(d.step(PADDLE, 80, ms=SHIFT_MS))

  def test_window_expires_at_ten_seconds(self):
    d = Drive()
    d.shift(S)
    self.assertEqual(d.step(S, 0, ms=WINDOW_MS), 0)
    self.assertEqual(d.step(S, 0), 0)
    self.assertEqual(d.trigger.reason, "WINDOW_EXPIRED")
    # A hill climb in S afterwards needs a real stomp.
    self.assertEqual(d.step(S, DEEP, ms=5000), 0)
    self.assertEqual(d.step(S, FLOOR, ms=STOMP_MS)  > 0, True)

  def test_press_begun_in_window_may_finish(self):
    d = Drive()
    d.shift(S)
    d.step(S, 0, ms=WINDOW_MS - 40)
    first = d.now + 20 * MS
    self.assertEqual(d.step(S, DEEP, ms=SHIFT_MS), first + SHIFT_HOLD_NS)

  def test_s_m_switch_is_not_a_new_shift(self):
    d = Drive()
    d.step(S, 0)
    d.step(M, 0)
    self.assertEqual(d.trigger.reason, "NOT_ARMED")
    self.assertEqual(d.step(M, DEEP, ms=1000), 0)

  def test_leaving_s_m_disarms(self):
    d = Drive()
    d.shift(S)
    d.step(D, 0)
    self.assertEqual(d.step(D, DEEP, ms=1000), 0)

  def test_one_run_per_shift(self):
    d = Drive()
    d.shift(S)
    self.assertTrue(d.step(S, DEEP, ms=SHIFT_MS))
    d.step(S, 0, ms=PEDAL_RELEASE_NS // MS + 20)
    self.assertEqual(d.trigger.reason, "PEDAL_RELEASED")
    self.assertEqual(d.step(S, DEEP, ms=2000), 0)

  def test_engine_braking_downshift_never_starts(self):
    d = Drive()
    d.shift(PADDLE, brake=True)
    self.assertEqual(d.step(PADDLE, 0, ms=WINDOW_MS + 1000, brake=True), 0)


class TestRun(unittest.TestCase):
  def test_brake_cancels(self):
    d = Drive()
    d.run()
    self.assertEqual(d.step(D, FLOOR, brake=True), 0)
    self.assertEqual(d.trigger.reason, "BRAKE")

  def test_lift_off_ends_after_release_time(self):
    d = Drive()
    start = d.run()
    self.assertEqual(d.step(D, 0, ms=PEDAL_RELEASE_NS // MS - 20), start)
    self.assertEqual(d.step(D, 0, ms=40), 0)
    self.assertEqual(d.trigger.reason, "PEDAL_RELEASED")

  def test_easing_off_keeps_running(self):
    d = Drive()
    start = d.run()
    self.assertEqual(d.step(D, 20, ms=5000), start)

  def test_lift_in_lead_in_never_presents(self):
    d = Drive()
    d.step(D, FLOOR, ms=STOMP_MS - START_LEAD_NS // MS + 20)
    self.assertTrue(d.trigger.start_ns > d.now)
    self.assertEqual(d.step(D, 0), 0)
    self.assertEqual(d.trigger.reason, "PEDAL_RELEASED")

  def test_paddle_reverting_to_d_keeps_running(self):
    d = Drive()
    d.shift(PADDLE)
    start = d.step(PADDLE, DEEP, ms=SHIFT_MS)
    self.assertTrue(start)
    self.assertEqual(d.step(D, DEEP, ms=3000), start)

  def test_completes_after_charge_and_countdown(self):
    self.assertEqual(DURATION_NS, CHARGE_NS + 10_000_000_000)
    d = Drive()
    start = d.run()
    while d.now < start + DURATION_NS + HOLD_NS - 20 * MS:
      self.assertEqual(d.step(D, DEEP), start)
    self.assertEqual(d.step(D, DEEP), 0)
    self.assertEqual(d.trigger.reason, "COMPLETE")

  def test_alert_road_and_invalid_data(self):
    for kwargs, reason in (({"alert": True}, "ALERT"), ({"road_ready": False}, "ROAD_NOT_READY"),
                           ({"valid": False}, "STATE_INVALID")):
      d = Drive()
      d.run()
      self.assertEqual(d.step(D, FLOOR, **kwargs), 0)
      self.assertEqual(d.trigger.reason, reason)

  def test_brief_can_gap_keeps_running(self):
    d = Drive()
    start = d.run()
    self.assertEqual(d.step(None, None, ms=GRACE_MS - 20), start)
    self.assertEqual(d.step(D, FLOOR), start)
    self.assertEqual(d.step(None, None, ms=GRACE_MS + 20), 0)
    self.assertEqual(d.trigger.reason, "CAN_INVALID")


class TestAudio(unittest.TestCase):
  def test_charge_timing(self):
    self.assertEqual(CHARGE_NS, 700_000_000)
    # The first line starts 80 % into the charge-up.
    self.assertAlmostEqual(VOICE_CUES[0][0], 0.8 * CHARGE_NS / 1e9)
    try:
      from openpilot.selfdrive.ui.mici.widgets.asurada_boost import CHARGE_DURATION
    except ImportError as exc:
      self.skipTest(f"widget unavailable: {exc}")
    self.assertAlmostEqual(CHARGE_DURATION, CHARGE_NS / 1e9)  # picture and sound charge together

  def test_soft_limit(self):
    x = np.linspace(-3, 3, 6001, dtype=np.float32)
    y = soft_limit(x)
    inside = np.abs(x) <= LIMIT_KNEE
    np.testing.assert_array_equal(y[inside], x[inside])
    self.assertLessEqual(float(np.abs(y).max()), 1.0)
    self.assertTrue(np.all(np.diff(y) >= 0))

  def test_charge_bleeps_follow_the_bar(self):
    timeline = synth_effects()
    self.assertEqual(len(timeline), AUDIO_NS * SAMPLE_RATE // 1_000_000_000)
    step = CHARGE_NS / 1e9 / CHARGE_STEPS

    def pitch(seconds):
      # The bleeps sit below the whine (3.4 kHz and up).
      piece = timeline[int(seconds * SAMPLE_RATE):int((seconds + 0.025) * SAMPLE_RATE)]
      spectrum = np.abs(np.fft.rfft(piece * np.hanning(len(piece)), 8 * len(piece)))
      freqs = np.fft.rfftfreq(8 * len(piece), 1 / SAMPLE_RATE)
      return freqs[np.argmax(spectrum * ((freqs > 500) & (freqs < 3200)))]

    def level(start, end):
      # Bleep band only, so the whine underneath does not count.
      piece = timeline[int(start * SAMPLE_RATE):int(end * SAMPLE_RATE)]
      spectrum = np.fft.rfft(piece * np.hanning(len(piece)))
      freqs = np.fft.rfftfreq(len(piece), 1 / SAMPLE_RATE)
      return float(np.sum(np.abs(spectrum[(freqs > 500) & (freqs < 3200)]) ** 2))

    pitches = [pitch(segment * step + 0.002) for segment in range(CHARGE_STEPS)]
    # One bleep per segment as it lights: loud at its start, faded before the next one
    # (until the voice comes in).
    for segment in range(int((VOICE_CUES[0][0] - step) / step)):
      at = segment * step
      self.assertGreater(level(at, at + 0.01), 3 * level(at + step - 0.01, at + step - 0.002), segment)
    # Pitches jump around, but the register climbs.
    half = CHARGE_STEPS // 2
    self.assertGreater(np.mean(pitches[half:]), 1.5 * np.mean(pitches[:half]), pitches)

  def test_mix_levels_and_buffer_edges(self):
    directory = Path(__file__).resolve().parents[2] / "assets/sounds/asurada"
    if not directory.exists():
      self.skipTest("assets not available")
    timeline = load_audio(directory)
    self.assertLess(float(np.abs(timeline).max()), 1.0)
    with wave.open(str(directory / "count-3.wav"), "rb") as file:
      count = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").astype(np.float32) / 32768
    # count-3 lands with the tick as 3 shows, below the knee: effects + clip x gain,
    # and its engine-like tail is cut: only the effects after VOICE_KEEP.
    keep = int(VOICE_KEEP["count-3.wav"] * SAMPLE_RATE)
    body = keep - int(VOICE_FADE_S * SAMPLE_RATE)
    at = round({name: t for t, name in VOICE_CUES}["count-3.wav"] * SAMPLE_RATE)
    self.assertEqual(at, (CHARGE_NS + 7_000_000_000) * SAMPLE_RATE // 1_000_000_000)
    effects = synth_effects()
    np.testing.assert_allclose(timeline[at:at + body], effects[at:at + body] + count[:body] * VOICE_GAIN, atol=1e-5)
    np.testing.assert_allclose(timeline[at + keep:at + len(count)], effects[at + keep:at + len(count)], atol=1e-6)
    # Nothing plays while 0 holds.
    self.assertEqual(float(np.abs(timeline[(CHARGE_NS + 10_000_000_000) * SAMPLE_RATE // 1_000_000_000:]).max()), 0.0)
    np.testing.assert_array_equal(audio_slice(timeline, -2, 5), np.r_[0, 0, timeline[:3]])
    np.testing.assert_array_equal(audio_slice(timeline, len(timeline) - 2, 5), np.r_[timeline[-2:], 0, 0, 0])

  def test_soundd_plays_whole_blocks_and_ducks_op(self):
    try:
      from openpilot.selfdrive.ui import soundd
    except ImportError as exc:
      self.skipTest(f"soundd unavailable: {exc}")
    player = object.__new__(soundd.Soundd)
    timeline = np.full(AUDIO_NS * SAMPLE_RATE // 1_000_000_000, 0.5, dtype=np.float32)
    player._asurada_audio = timeline
    player.current_alert = 0
    chime = np.full(4096, 0.4, dtype=np.float32)
    player.get_sound_data = lambda frames: chime[:frames].copy()
    out = np.zeros((4096, 1), dtype=np.float32)
    info = SimpleNamespace(outputBufferDacTime=0.1, currentTime=0.0)
    now = soundd.time.monotonic_ns()
    # The lease ends 1 ms from now, long before the block would finish playing: still a whole block.
    player._asurada_lease = (now - 1_000_000_000, now + 1_000_000)
    player.callback(out, 4096, info, None)
    np.testing.assert_allclose(out[:, 0], 0.5 + 0.4 * soundd.OP_DUCK, atol=1e-6)
    player._asurada_lease = (now - 1_000_000_000, now - 1)
    player.callback(out, 4096, info, None)
    np.testing.assert_allclose(out[:, 0], 0.4, atol=1e-6)


class TestWidget(unittest.TestCase):
  def setUp(self):
    try:
      from openpilot.selfdrive.ui.mici.widgets import asurada_boost
    except ImportError as exc:
      self.skipTest(f"widget unavailable: {exc}")
    self.ab = asurada_boost

  def test_segment_lines_fall_on_the_corners(self):
    ab = self.ab
    bounds = ab.segment_bounds()
    self.assertEqual(len(bounds), ab.SEGMENT_COUNT + 1)
    self.assertTrue(all(b > a for a, b in zip(bounds, bounds[1:], strict=False)))
    for corner in (ab.VERTICAL_LENGTH, ab.VERTICAL_LENGTH + ab.ARC_LENGTH, ab.TOTAL_LENGTH):
      self.assertTrue(any(abs(b - corner) < 1e-9 for b in bounds), corner)

  def test_one_segment_per_countdown_second(self):
    ab = self.ab
    self.assertEqual(ab.SEGMENT_COUNT, 10)
    for second in range(10):
      lit, number, boost_on, _ = ab._run_state(ab.CHARGE_DURATION + second + 0.5)
      self.assertEqual((lit, number, boost_on), (10 - second, 10 - second, True))
    # Charge-up fills all ten.
    self.assertEqual(ab._run_state(ab.CHARGE_DURATION - 1e-6)[0], 10)
    self.assertEqual(ab._run_state(0.0)[0], 0)

  def test_flicker_only_on_update(self):
    ab = self.ab
    change = ab.CHARGE_DURATION + 3  # 7 -> 6 and a segment goes out
    self.assertEqual(ab._run_state(change + 0.01)[3], ab.FLICKER[0][1])
    levels = [ab._run_state(change + t / 1000)[3] for t in range(0, 200, 5)]
    self.assertGreater(sum(1 for a, b in zip(levels, levels[1:], strict=False) if a != b), 3)  # it flickers
    # Settled until the next update.
    for t in (0.25, 0.5, 0.9):
      self.assertEqual(ab._run_state(change + t)[3], 1.0)
    # The charge-up updates every CHARGE_DURATION / SEGMENT_COUNT and flickers on each.
    step = ab.CHARGE_DURATION / ab.SEGMENT_COUNT
    self.assertEqual(ab._run_state(2 * step + 0.01)[3], ab.FLICKER[0][1])
    self.assertEqual(ab._run_state(2 * step + 0.05)[3], 1.0)


if __name__ == "__main__":
  unittest.main()
