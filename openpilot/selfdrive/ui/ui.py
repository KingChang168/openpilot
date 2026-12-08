#!/usr/bin/env python3
import os
import time

from openpilot.cereal import messaging
from openpilot.common.hardware import COMMA_HARDWARE
from openpilot.common.realtime import Priority, config_realtime_process, set_core_affinity
from openpilot.system.ui.lib.application import gui_app
from openpilot.selfdrive.ui.layouts.main import MainLayout
from openpilot.selfdrive.ui.mici.layouts.main import MiciMainLayout
from openpilot.selfdrive.ui.mici.onroad.asurada import AsuradaOnroad
from openpilot.selfdrive.ui.ui_state import device, ui_state

BIG_UI = gui_app.big_ui()


def main():
  cores = {5, }
  # above plannerd and radard
  config_realtime_process(0, Priority.CTRL_HIGH)

  gui_app.init_window("UI")
  if BIG_UI:
    MainLayout()
  else:
    mici_layout = MiciMainLayout()
    asurada = AsuradaOnroad()

  pm = messaging.PubMaster(['uiDebug'])
  for should_render, frame_time, cpu_time in gui_app.render():
    extra_start = time.monotonic()
    ui_state.update(defer_device=True)

    asurada_start = 0
    if not BIG_UI:
      road_ready = mici_layout.take_asurada_road_ready()
      asurada_start = asurada.update(time.monotonic_ns(), ui_state, should_render and road_ready)

    # Apply the latest overlay state before the brightness and inactivity decisions.
    device.update(asurada_active=bool(asurada_start))

    if should_render:
      # reaffine after power save offlines our core
      if COMMA_HARDWARE and os.sched_getaffinity(0) != cores:
        try:
          set_core_affinity(list(cores))
        except OSError:
          pass

      extra_cpu = time.monotonic() - extra_start
      msg = messaging.new_message('uiDebug')
      msg.uiDebug.cpuTimeMillis = (cpu_time + extra_cpu) * 1000
      msg.uiDebug.frameTimeMillis = frame_time * 1000
      msg.uiDebug.asuradaStartMonoTime = asurada_start
      pm.send('uiDebug', msg)


if __name__ == "__main__":
  main()
