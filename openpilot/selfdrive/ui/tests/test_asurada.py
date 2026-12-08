from pathlib import Path
from types import SimpleNamespace
import unittest
import wave

import numpy as np

from openpilot.selfdrive.ui.asurada import (
  DURATION_NS, FRESH_NS, HOLD_NS, SAMPLE_RATE, START_LEAD_NS, GearTrigger, audio_slice, fresh, gateway_gear, load_audio, stopped_without_brake,
)


class TestAsurada(unittest.TestCase):
  def test_gateway_bus_and_payload(self):
    frame = SimpleNamespace(address=0x3DC, src=0, dat=bytes((0, 0, 0, 0, 0, 0xAD, 0, 0)))
    self.assertEqual(gateway_gear([frame]), 13)
    frame.src = 128
    self.assertIsNone(gateway_gear([frame]))
    frame.src = 0
    frame.dat = b"short"
    self.assertIsNone(gateway_gear([frame]))

  def test_edge_and_cancellation(self):
    trigger = GearTrigger()
    now = 1_000_000_000
    self.assertEqual(trigger.update(now, 13, True, road_ready=True), 0)
    self.assertEqual(trigger.update(now, 8, False, road_ready=True), 0)
    start = trigger.update(now, 13, True, road_ready=True)
    self.assertEqual(start, now + START_LEAD_NS)
    self.assertEqual(trigger.update(now + 1, 13, False, road_ready=True), 0)
    self.assertEqual(trigger.update(now + 2, 13, True, road_ready=True), 0)
    self.assertEqual(trigger.update(now + 3, 15, True, road_ready=True), 0)
    self.assertEqual(trigger.update(now + 4, 13, True, road_ready=True), 0)
    self.assertEqual(trigger.update(now + 5, 8, True, road_ready=True), 0)
    start = trigger.update(now + 6, 13, True, road_ready=True)
    self.assertEqual(trigger.update(start, 13, True, road_ready=True), start)
    self.assertEqual(trigger.update(start + DURATION_NS + HOLD_NS - 1, 13, True, road_ready=True), start)
    self.assertEqual(trigger.update(start + DURATION_NS + HOLD_NS, 13, True, road_ready=True), 0)
    self.assertEqual(trigger.update(start + DURATION_NS + HOLD_NS + 1, 9, True, road_ready=True), 0)

  def test_s_and_m_share_one_activation(self):
    trigger = GearTrigger()
    now = 1_000_000_000
    self.assertEqual(trigger.update(now, 8, True, road_ready=True), 0)
    start = trigger.update(now + 1, 9, True, road_ready=True)
    self.assertEqual(start, now + 1 + START_LEAD_NS)
    self.assertEqual(trigger.update(start + 1, 13, True, road_ready=True), start)
    self.assertEqual(trigger.update(start + 2, 9, True, road_ready=True), start)
    self.assertEqual(trigger.update(start + 3, 14, True, road_ready=True), 0)
    self.assertEqual(trigger.update(start + 4, 13, True, road_ready=True), 0)
    self.assertEqual(trigger.update(start + 5, 9, True, road_ready=True), 0)
    self.assertEqual(trigger.update(start + 6, 8, True, road_ready=True), 0)
    self.assertEqual(trigger.update(start + 7, 13, True, road_ready=True), start + 7 + START_LEAD_NS)

  def test_brake_gate_retry_and_immediate_cancel(self):
    trigger = GearTrigger()
    now = 1_000_000_000
    cs = SimpleNamespace(canValid=True, standstill=True, vEgoRaw=0.0, gasPressed=False, brakePressed=True)
    self.assertEqual(trigger.update(now, 8, stopped_without_brake(cs), road_ready=True), 0)
    self.assertEqual(trigger.update(now + 1, 9, stopped_without_brake(cs), road_ready=True), 0)
    cs.brakePressed = False
    self.assertEqual(trigger.update(now + 2, 9, stopped_without_brake(cs), road_ready=True), 0)
    start = trigger.update(now + 3, 13, stopped_without_brake(cs), road_ready=True)
    self.assertEqual(start, now + 3 + START_LEAD_NS)
    self.assertEqual(trigger.update(start, 13, stopped_without_brake(cs), road_ready=True), start)
    cs.brakePressed = True
    self.assertEqual(trigger.update(start + 1, 13, stopped_without_brake(cs), road_ready=True), 0)
    cs.brakePressed = False
    self.assertEqual(trigger.update(start + 2, 9, stopped_without_brake(cs), road_ready=True), 0)

  def test_missing_render_frame_does_not_eat_eligible_shift(self):
    trigger = GearTrigger()
    now = 1_000_000_000
    self.assertEqual(trigger.update(now, 8, True, road_ready=True), 0)
    self.assertEqual(trigger.update(now + 1, 9, True, road_ready=False), 0)
    start = trigger.update(now + 2, 9, True, road_ready=True)
    self.assertEqual(start, now + 2 + START_LEAD_NS)
    self.assertEqual(trigger.update(start, 9, True, road_ready=True), start)
    self.assertEqual(trigger.update(start + 1, 9, True, road_ready=False), 0)

  def test_pending_shift_expires_and_can_retry_on_mode_change(self):
    trigger = GearTrigger()
    now = 1_000_000_000
    self.assertEqual(trigger.update(now, 8, True, road_ready=True), 0)
    self.assertEqual(trigger.update(now + 1, 9, True, road_ready=False), 0)
    self.assertEqual(trigger.update(now + 1 + FRESH_NS, 9, True, road_ready=True), 0)
    start = trigger.update(now + 2 + FRESH_NS, 13, True, road_ready=True)
    self.assertEqual(start, now + 2 + FRESH_NS + START_LEAD_NS)

  def test_stationary_and_fresh_gates(self):
    self.assertTrue(fresh(FRESH_NS, 1))
    self.assertFalse(fresh(FRESH_NS + 1, 1))
    self.assertFalse(fresh(FRESH_NS, FRESH_NS + 1))
    for name, value in (("canValid", False), ("standstill", False), ("vEgoRaw", 0.01), ("brakePressed", True)):
      state = SimpleNamespace(canValid=True, standstill=True, vEgoRaw=0.0, brakePressed=False)
      self.assertTrue(stopped_without_brake(state))
      setattr(state, name, value)
      self.assertFalse(stopped_without_brake(state))

  def test_audio_mix_and_buffer_edges(self):
    directory = Path(__file__).resolve().parents[2] / "assets/sounds/asurada"
    timeline = load_audio(directory)

    def samples(filename):
      with wave.open(str(directory / filename), "rb") as file:
        return np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").astype(np.float32) / 32768

    opening = samples("boost-start.wav")
    beep = samples("beep.wav") * 0.20
    midpoint = SAMPLE_RATE // 2
    np.testing.assert_allclose(timeline[midpoint:midpoint + len(beep)], opening[midpoint:midpoint + len(beep)] + beep)
    count = samples("count-3.wav")
    np.testing.assert_array_equal(timeline[7 * SAMPLE_RATE:7 * SAMPLE_RATE + len(count)], count)
    np.testing.assert_array_equal(audio_slice(timeline, -2, 5), np.r_[0, 0, timeline[:3]])
    np.testing.assert_array_equal(audio_slice(timeline, len(timeline) - 2, 5), np.r_[timeline[-2:], 0, 0, 0])


if __name__ == "__main__":
  unittest.main()
