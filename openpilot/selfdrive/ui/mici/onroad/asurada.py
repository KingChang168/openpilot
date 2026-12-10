"""C4-only ASURADA fullscreen renderer for a hard-accelerating Caddy."""

from opendbc.car.volkswagen.values import VolkswagenFlags

from openpilot.cereal import messaging
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.ui.asurada import CADDY, PARAM, BoostTrigger, accel_pedal, fresh, gateway_gear, is_warning
from openpilot.selfdrive.ui.mici.widgets.asurada_boost import AsuradaBoost

# Reasons on the normal idle path; only transitions into other reasons are logged.
QUIET_REASONS = ("NOT_S_M", "NOT_ARMED", "NOT_FORWARD", "HOLDING", "INIT")
MAX_CAN_PER_FRAME = 64


class AsuradaOnroad:
  def __init__(self):
    self._socket = None
    self._renderer = None
    self._reset()

  def _reset(self):
    self._socket = None
    self._gear = None, 0
    self._pedal = None, 0
    self._trigger = BoostTrigger()
    self._logged = (0, "INIT")

  def _read_can(self, now_ns):
    if self._socket is None:
      self._socket = messaging.sub_sock("can")
    # A backlog is harmless: stale samples are rejected by the freshness check.
    for _ in range(MAX_CAN_PER_FRAME):
      packet = messaging.recv_one_or_none(self._socket)
      if packet is None:
        break
      if not packet.valid:
        self._gear = None, 0
        self._pedal = None, 0
        continue
      gear = gateway_gear(packet.can)
      if gear is not None:
        self._gear = gear, packet.logMonoTime
      pedal = accel_pedal(packet.can)
      if pedal is not None:
        self._pedal = pedal, packet.logMonoTime

  def _log(self, now_ns, start_ns, gear, pedal, brake, alert):
    reason = self._trigger.reason
    key = (start_ns, reason)
    if key == self._logged or (not start_ns and reason in QUIET_REASONS and self._logged[1] in QUIET_REASONS):
      return
    self._logged = key
    cloudlog.event("asurada", reason=reason, source=self._trigger.source, start_ns=start_ns, gear=gear, pedal=pedal, brake=brake, alert=alert,
                   elapsed_s=round((now_ns - start_ns) / 1e9, 2) if start_ns else None)

  def update(self, now_ns, ui_state, road_visible):
    sm = ui_state.sm
    cp = ui_state.CP
    supported = cp is not None and cp.carFingerprint == CADDY and bool(cp.flags & VolkswagenFlags.ALT_GEAR)
    if not (ui_state.started and ui_state.ignition and supported and ui_state.params.get_bool(PARAM)):
      if self._socket is not None:
        self._reset()
      return 0

    self._read_can(now_ns)
    gear, gear_stamp = self._gear
    pedal, pedal_stamp = self._pedal
    gear = gear if fresh(now_ns, gear_stamp) else None
    pedal = pedal if fresh(now_ns, pedal_stamp) else None

    car_state = sm["carState"]
    drive_state = sm["selfdriveState"]
    services_ok = all(sm.valid[s] and fresh(now_ns, sm.logMonoTime[s]) for s in ("carState", "selfdriveState"))
    # ACC / MADS state is ignored; informational alerts are drawn over. Warnings win.
    alert = is_warning(drive_state.alertStatus.raw, drive_state.alertSound.raw)
    brake = bool(car_state.brakePressed)

    start_ns = self._trigger.update(now_ns, gear, pedal, brake=brake, alert=alert, road_ready=road_visible,
                                    valid=services_ok and car_state.canValid)
    self._log(now_ns, start_ns, gear, pedal, brake, alert)

    if start_ns and now_ns >= start_ns:
      if self._renderer is None:
        self._renderer = AsuradaBoost()
      self._renderer.draw_run((now_ns - start_ns) / 1e9)
    return start_ns
