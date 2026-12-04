from openpilot.cereal import log

LaneChangeState = log.LaneChangeState
LaneChangeDirection = log.LaneChangeDirection


class RoadEdgeAlertGate:
  """Keep a pre-change alert from retriggering on the same turn signal."""

  def __init__(self):
    self.blinker_direction = LaneChangeDirection.none
    self.started = False

  def update(self, left_blinker, right_blinker, state, direction) -> bool:
    blinker = LaneChangeDirection.none
    if left_blinker != right_blinker:
      blinker = LaneChangeDirection.left if left_blinker else LaneChangeDirection.right

    if blinker != self.blinker_direction:
      self.blinker_direction = blinker
      self.started = False

    if blinker == LaneChangeDirection.none or direction != blinker:
      return False

    if state in (LaneChangeState.laneChangeStarting, LaneChangeState.laneChangeFinishing):
      self.started = True
    return state == LaneChangeState.preLaneChange and not self.started
