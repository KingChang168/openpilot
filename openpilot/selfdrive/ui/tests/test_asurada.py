from pathlib import Path
from types import SimpleNamespace
import unittest
import wave

import numpy as np

from openpilot.selfdrive.ui.asurada import (
  ARM_WINDOW_NS, DURATION_NS, FRESH_NS, FUTURE_NS, HOLD_NS, INVALID_GRACE_NS, PEDAL_HOLD_NS, PEDAL_RELEASE_NS,
  PEAK, SAMPLE_RATE, START_LEAD_NS,
  BoostTrigger, accel_pedal, audio_slice, fresh, gateway_gear, is_warning, load_audio,
)

D, S, M, PADDLE = 8, 9, 13, 14
MS = 1_000_000
HOLD_MS = PEDAL_HOLD_NS // MS
COMMIT_MS = (PEDAL_HOLD_NS - START_LEAD_NS) // MS
WINDOW_MS = ARM_WINDOW_NS // MS
GRACE_MS = INVALID_GRACE_NS // MS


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


class TestAsurada(unittest.TestCase):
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

  def test_shift_then_accelerate_starts(self):
    for gear in (S, M, PADDLE):
      d = Drive()
      d.shift(gear)
      self.assertEqual(d.trigger.reason, "ARMED")
      d.step(gear, 0, ms=3000)
      self.assertEqual(d.step(gear, 45, ms=COMMIT_MS - 40), 0)
      start = d.step(gear, 45, ms=60)
      self.assertTrue(start, gear)
      self.assertGreater(start, d.now)  # presentation is still in the lead-in
      self.assertEqual(d.trigger.reason, "START")

  def test_shift_while_already_pressing_starts(self):
    # Paddle kickdown at speed: pedal is already deep when the shift happens.
    d = Drive()
    d.step(D, 80, ms=1000)
    d.step(PADDLE, 80)
    self.assertTrue(d.step(PADDLE, 80, ms=HOLD_MS))

  def test_staying_in_s_never_triggers(self):
    # Hill climb: the drive starts already in S, or stays in S long after the shift.
    d = Drive()
    d.step(S, 0)
    self.assertEqual(d.step(S, 60, ms=3000), 0)
    self.assertEqual(d.trigger.reason, "NOT_ARMED")
    d = Drive()
    d.shift(S)
    d.step(S, 10, ms=WINDOW_MS + 100)
    self.assertEqual(d.trigger.reason, "NOT_ARMED")  # expired and logged once
    self.assertEqual(d.step(S, 60, ms=3000), 0)

  def test_window_expires_at_ten_seconds(self):
    d = Drive()
    d.shift(S)
    d.step(S, 0, ms=WINDOW_MS - 200)
    self.assertTrue(d.step(S, 60, ms=HOLD_MS))  # press began inside the window
    d = Drive()
    d.shift(S)
    d.step(S, 0, ms=WINDOW_MS + 40)
    self.assertEqual(d.step(S, 60, ms=HOLD_MS), 0)

  def test_s_m_lever_switch_is_not_a_new_shift(self):
    d = Drive()
    d.step(S, 0)
    d.step(M, 0)
    self.assertEqual(d.step(M, 60, ms=1000), 0)
    self.assertEqual(d.trigger.reason, "NOT_ARMED")

  def test_one_run_per_shift(self):
    d = Drive()
    d.shift(S)
    self.assertTrue(d.step(S, 60, ms=HOLD_MS))
    d.step(S, 60, ms=2000)
    d.step(S, 0, ms=PEDAL_RELEASE_NS // MS + 40)
    self.assertEqual(d.trigger.reason, "NOT_ARMED")  # run ended, shift used up
    self.assertEqual(d.step(S, 60, ms=2000), 0)
    # Back to D and into S again re-arms.
    d.shift(S)
    self.assertTrue(d.step(S, 60, ms=HOLD_MS))

  def test_leaving_s_m_before_accelerating_disarms(self):
    d = Drive()
    d.shift(PADDLE)
    d.step(D, 0)  # paddle mode timed out
    self.assertEqual(d.step(D, 60, ms=2000), 0)
    self.assertEqual(d.trigger.reason, "NOT_S_M")

  def test_engine_braking_downshift_without_throttle_never_starts(self):
    d = Drive()
    d.shift(PADDLE, brake=True)
    self.assertEqual(d.step(PADDLE, 0, ms=WINDOW_MS + 500, brake=True), 0)
    self.assertEqual(d.step(PADDLE, 0, ms=2000), 0)

  def test_shift_with_brake_then_launch_starts(self):
    # Standstill: shift with the brake held, release, launch within the window.
    d = Drive()
    d.shift(S, brake=True)
    d.step(S, 0, ms=2000, brake=True)
    self.assertEqual(d.trigger.reason, "ARMED")
    d.step(S, 0, ms=500)
    self.assertTrue(d.step(S, 40, ms=HOLD_MS))

  def test_brake_blocks_hold_and_cancels_run(self):
    d = Drive()
    d.shift(S)
    self.assertEqual(d.step(S, 50, ms=1000, brake=True), 0)
    self.assertEqual(d.trigger.reason, "BRAKE")
    start = d.step(S, 50, ms=HOLD_MS)
    self.assertTrue(start)
    self.assertEqual(d.step(S, 50, brake=True), 0)
    self.assertEqual(d.trigger.reason, "BRAKE")
    self.assertEqual(d.step(S, 50, ms=1000), 0)

  def test_short_jab_does_not_start(self):
    d = Drive()
    d.shift(S)
    d.step(S, 60, ms=200)
    self.assertEqual(d.step(S, 10, ms=200), 0)
    self.assertEqual(d.step(S, 60, ms=200), 0)  # hold timer restarted
    self.assertTrue(d.step(S, 60, ms=HOLD_MS))

  def test_lift_off_ends_after_release_time(self):
    d = Drive()
    d.shift(S)
    start = d.step(S, 70, ms=HOLD_MS)
    d.step(S, 70, ms=2000)
    self.assertEqual(d.step(S, 10, ms=PEDAL_RELEASE_NS // MS - 40), start)
    self.assertEqual(d.step(S, 50), start)  # back on the pedal resets the release timer
    d.step(S, 10, ms=PEDAL_RELEASE_NS // MS - 40)
    self.assertEqual(d.step(S, 10, ms=60), 0)
    self.assertEqual(d.trigger.reason, "PEDAL_RELEASED")

  def test_easing_off_between_thresholds_keeps_running(self):
    d = Drive()
    d.shift(S)
    start = d.step(S, 70, ms=HOLD_MS)
    self.assertTrue(start)
    # Below the 20 % start threshold but above the 15 % release threshold: keep going.
    self.assertEqual(d.step(S, 17, ms=3000), start)
    self.assertEqual(d.trigger.reason, "START")

  def test_twenty_percent_press_starts(self):
    d = Drive()
    d.shift(S)
    self.assertTrue(d.step(S, 20, ms=HOLD_MS))
    d2 = Drive()
    d2.shift(S)
    self.assertEqual(d2.step(S, 19.6, ms=HOLD_MS), 0)

  def test_lift_in_lead_in_never_presents(self):
    d = Drive()
    d.shift(S)
    start = d.step(S, 70, ms=COMMIT_MS + 20)
    self.assertTrue(start)
    self.assertLess(d.now, start)
    self.assertEqual(d.step(S, 0), 0)
    self.assertEqual(d.trigger.reason, "PEDAL_RELEASED")

  def test_paddle_reverting_to_d_keeps_running(self):
    d = Drive()
    d.shift(PADDLE)
    start = d.step(PADDLE, 80, ms=HOLD_MS)
    self.assertEqual(d.step(D, 80, ms=3000), start)

  def test_completes(self):
    d = Drive()
    d.shift(M)
    start = d.step(M, 90, ms=HOLD_MS)
    while d.now < start + DURATION_NS + HOLD_NS - 20 * MS:
      self.assertEqual(d.step(M, 90), start)
    self.assertEqual(d.step(M, 90), 0)
    self.assertEqual(d.trigger.reason, "COMPLETE")
    self.assertEqual(d.step(M, 90, ms=2000), 0)

  def test_alert_road_and_invalid_data(self):
    for kwargs, reason in (({"alert": True}, "ALERT"), ({"road_ready": False}, "ROAD_NOT_READY"),
                           ({"valid": False}, "STATE_INVALID")):
      d = Drive()
      d.shift(S)
      self.assertTrue(d.step(S, 60, ms=HOLD_MS))
      self.assertEqual(d.step(S, 60, **kwargs), 0, reason)
      self.assertEqual(d.trigger.reason, reason)
    d = Drive()
    d.shift(S)
    d.step(S, 60, ms=HOLD_MS)
    self.assertEqual(d.step(None, 60, ms=GRACE_MS), d.trigger.start_ns)  # invalid frames at 0..280 ms
    self.assertEqual(d.step(None, 60), 0)  # GRACE_MS after the first invalid frame
    self.assertEqual(d.trigger.reason, "CAN_INVALID")
    self.assertEqual(d.step(S, None), 0)
    # Unknown -> S is not a verified shift.
    self.assertEqual(d.step(S, 60, ms=1000), 0)
    self.assertEqual(d.trigger.reason, "NOT_ARMED")

  def test_only_warnings_block(self):
    normal, user_prompt, critical = 0, 1, 2
    engage, disengage, refuse, warning_soft, warning_immediate, prompt, prompt_repeat, prompt_distracted = 1, 2, 3, 4, 5, 6, 7, 8
    for sound in (0, engage, disengage, refuse):
      self.assertFalse(is_warning(normal, sound), sound)  # informational: draw over it
    for sound in (warning_soft, warning_immediate, prompt, prompt_repeat, prompt_distracted):
      self.assertTrue(is_warning(normal, sound), sound)
    self.assertTrue(is_warning(user_prompt, 0))
    self.assertTrue(is_warning(critical, 0))

  def test_brief_can_gap_keeps_running(self):
    # 12/8: a single invalid frame mid-run ended every run.
    for gear, pedal in ((None, 60), (S, None), (5, 60)):
      d = Drive()
      d.shift(S)
      start = d.step(S, 60, ms=HOLD_MS)
      self.assertTrue(start)
      self.assertEqual(d.step(gear, pedal, ms=GRACE_MS - 40), start)
      self.assertEqual(d.step(S, 60, ms=2000), start)
      # The grace restarts after good data.
      self.assertEqual(d.step(gear, pedal, ms=GRACE_MS - 40), start)
      self.assertEqual(d.step(S, 60), start)

  def test_can_gap_outside_a_run_is_not_held(self):
    d = Drive()
    d.shift(S)
    self.assertEqual(d.step(None, 60), 0)
    self.assertEqual(d.trigger.reason, "CAN_INVALID")

  def test_state_invalid_mid_run_ends_at_once(self):
    d = Drive()
    d.shift(S)
    d.step(S, 60, ms=HOLD_MS)
    self.assertEqual(d.step(S, 60, valid=False), 0)
    self.assertEqual(d.trigger.reason, "STATE_INVALID")

  def test_lever_back_to_d_while_accelerating_keeps_running(self):
    for path in ((S,), (M, S)):
      d = Drive()
      d.shift(path[0])
      start = d.step(path[0], 70, ms=HOLD_MS)
      self.assertTrue(start)
      for gear in path[1:] + (D,):
        self.assertEqual(d.step(gear, 70, ms=1000), start, path)
      self.assertEqual(d.step(D, 70, ms=2000), start, path)

  def test_lift_after_back_to_d_ends(self):
    d = Drive()
    d.shift(S)
    start = d.step(S, 70, ms=HOLD_MS)
    self.assertEqual(d.step(D, 70, ms=1000), start)
    self.assertEqual(d.step(D, 0, ms=PEDAL_RELEASE_NS // MS - 20), start)
    self.assertEqual(d.step(D, 0, ms=40), 0)
    self.assertEqual(d.trigger.reason, "PEDAL_RELEASED")
    # Back in D is not a new shift; going to S again re-arms.
    self.assertEqual(d.step(D, 70, ms=1000), 0)
    d.shift(S, frm=D)
    self.assertEqual(d.trigger.reason, "ARMED")

  def test_fresh(self):
    self.assertTrue(fresh(FRESH_NS, 1))
    self.assertFalse(fresh(FRESH_NS + 1, 1))
    self.assertFalse(fresh(FRESH_NS, 0))
    # Stamped just after now_ns was sampled: read during the same drain, so it is fresh.
    self.assertTrue(fresh(FRESH_NS, FRESH_NS + 1))
    self.assertTrue(fresh(FRESH_NS, FRESH_NS + FUTURE_NS))
    self.assertFalse(fresh(FRESH_NS, FRESH_NS + FUTURE_NS + 1))

  def test_audio_mix_and_buffer_edges(self):
    directory = Path(__file__).resolve().parents[2] / "assets/sounds/asurada"
    if not directory.exists():
      self.skipTest("assets not available")
    timeline = load_audio(directory)

    def samples(filename):
      with wave.open(str(directory / filename), "rb") as file:
        return np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").astype(np.float32) / 32768

    # The whole mix is scaled by one gain so its peak is PEAK.
    self.assertAlmostEqual(float(np.abs(timeline).max()), PEAK, places=5)
    opening = samples("boost-start.wav")
    count = samples("count-3.wav")
    gain = timeline[7 * SAMPLE_RATE + np.argmax(np.abs(count))] / count[np.argmax(np.abs(count))]
    self.assertGreater(gain, 1.5)  # the raw clips peak around 0.47
    beep = samples("beep.wav") * 0.20
    midpoint = SAMPLE_RATE // 2
    np.testing.assert_allclose(timeline[midpoint:midpoint + len(beep)],
                               (opening[midpoint:midpoint + len(beep)] + beep) * gain, rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(timeline[7 * SAMPLE_RATE:7 * SAMPLE_RATE + len(count)], count * gain, rtol=1e-5, atol=1e-6)
    np.testing.assert_array_equal(audio_slice(timeline, -2, 5), np.r_[0, 0, timeline[:3]])
    np.testing.assert_array_equal(audio_slice(timeline, len(timeline) - 2, 5), np.r_[timeline[-2:], 0, 0, 0])


if __name__ == "__main__":
  unittest.main()
