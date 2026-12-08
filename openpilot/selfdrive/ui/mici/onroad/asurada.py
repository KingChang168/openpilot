"""C4-only ASURADA fullscreen renderer for a stationary Caddy."""

from opendbc.car.volkswagen.values import VolkswagenFlags

from openpilot.cereal import messaging
from openpilot.selfdrive.ui.asurada import CADDY, DURATION_NS, PARAM, GearTrigger, fresh, gateway_gear, stopped_without_brake
from openpilot.selfdrive.ui.mici.widgets.asurada_boost import AsuradaBoost


class AsuradaOnroad:
  def __init__(self):
    self._socket = None
    self._sample = None, 0
    self._trigger = GearTrigger()
    self._renderer = None

  def update(self, now_ns, ui_state, road_visible):
    sm = ui_state.sm
    cp = ui_state.CP
    supported = cp is not None and cp.carFingerprint == CADDY and bool(cp.flags & VolkswagenFlags.ALT_GEAR)
    if not (ui_state.started and ui_state.ignition and supported and ui_state.params.get_bool(PARAM)):
      self._socket = None
      self._sample = None, 0
      self._trigger = GearTrigger()
      return 0

    if self._socket is None:
      self._socket = messaging.sub_sock("can")
    for _ in range(16):
      packet = messaging.recv_one_or_none(self._socket)
      if packet is None:
        break
      if not fresh(now_ns, packet.logMonoTime):
        continue
      if not packet.valid:
        self._sample = None, 0
        self._trigger.update(now_ns, None, False, road_ready=False)
        continue
      gear = gateway_gear(packet.can)
      if gear is not None:
        self._sample = gear, packet.logMonoTime
    else:
      # Drop a backed-up queue rather than act on an incomplete burst.
      self._socket = None
      self._sample = None, 0

    car_state = sm["carState"]
    drive_state = sm["selfdriveState"]
    allowed = (stopped_without_brake(car_state) and not ui_state.engaged
               and not ui_state.has_alert and drive_state.alertSize.raw == 0 and drive_state.alertSound.raw == 0
               and all(sm.valid[service] and fresh(now_ns, sm.logMonoTime[service])
                       for service in ("carState", "selfdriveState", "selfdriveStateSP")))
    gear, stamp = self._sample
    start_ns = self._trigger.update(now_ns, gear if fresh(now_ns, stamp) else None, allowed, road_ready=road_visible)
    if start_ns and now_ns >= start_ns:
      if self._renderer is None:
        self._renderer = AsuradaBoost()
      self._renderer.draw_frame((DURATION_NS - (now_ns - start_ns)) / 1e9)
    return start_ns
