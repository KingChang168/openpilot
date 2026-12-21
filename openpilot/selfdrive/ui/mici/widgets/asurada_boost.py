"""Raylib port of the supplied ASURADA BOOST V5.1 vector reference."""

import math
import re
import time

import numpy as np
import raylib_nb as rl


WIDTH = 536
HEIGHT = 240

BOOST_DURATION = 10.0
CHARGE_DURATION = 0.7  # matches asurada.CHARGE_NS
SEGMENT_COUNT = 10
# Segments per part of the bar (vertical, arc, horizontal), so the segment lines fall on
# the corners. Each part is split evenly.
SEGMENT_SPLIT = (2, 2, 6)

BAR_THICKNESS = 90
OUTER_RADIUS = 145
INNER_RADIUS = 55
CENTER_RADIUS = 100

SEGMENT_GAP = 3.0
VERTICAL_LENGTH = 95
HORIZONTAL_LENGTH = 391

ARC_LENGTH = CENTER_RADIUS * math.pi / 2
TOTAL_LENGTH = (
    VERTICAL_LENGTH
    + ARC_LENGTH
    + HORIZONTAL_LENGTH
)

BACKGROUND = "#000000"
ACTIVE_RED = "#FF2026"
INACTIVE_RED = "#240305"
SEGMENT_BORDER = "#6B0A0D"
DIGIT_COLOR = "#FFFFFF"

# When the display updates (a segment and the digit change), the digits and the lit bar
# flicker like a fluorescent tube striking, then hold steady: (until seconds, brightness).
FLICKER = ((0.04, 0.25), (0.08, 1.0), (0.12, 0.4), (0.16, 1.0), (0.20, 0.7))

BOOST_FONT_SIZE = 47

# ==================================================
# 2. Progress bar geometry
# ==================================================

def gauge_point(s, outer):
    r = OUTER_RADIUS if outer else INNER_RADIUS

    # Left vertical section
    if s < VERTICAL_LENGTH:
        return (
            OUTER_RADIUS - r,
            HEIGHT - s,
        )

    # Top-left quarter-circle section
    if s < VERTICAL_LENGTH + ARC_LENGTH:
        a = (
            math.pi
            + (s - VERTICAL_LENGTH)
            / CENTER_RADIUS
        )

        return (
            OUTER_RADIUS + r * math.cos(a),
            OUTER_RADIUS + r * math.sin(a),
        )

    # Top horizontal section
    return (
        OUTER_RADIUS
        + s
        - VERTICAL_LENGTH
        - ARC_LENGTH,
        OUTER_RADIUS - r,
    )


def segment_bounds():
    """Path positions of the segment edges: each part of the bar split evenly."""
    assert sum(SEGMENT_SPLIT) == SEGMENT_COUNT
    bounds = [0.0]
    for length, count in zip((VERTICAL_LENGTH, ARC_LENGTH, HORIZONTAL_LENGTH), SEGMENT_SPLIT, strict=True):
        start = bounds[-1]
        bounds += [start + length * (k + 1) / count for k in range(count)]
    return bounds


def generate_segments():
    segments = []

    bounds = segment_bounds()

    for i in range(SEGMENT_COUNT):

        a, b = bounds[i], bounds[i + 1]

        if i != 0:
            a += SEGMENT_GAP / 2

        if i != SEGMENT_COUNT - 1:
            b -= SEGMENT_GAP / 2

        outer = [
            gauge_point(
                a + (b - a) * j / 23,
                True,
            )
            for j in range(24)
        ]

        inner = [
            gauge_point(
                b - (b - a) * j / 23,
                False,
            )
            for j in range(24)
        ]

        segments.append(outer + inner)

    return segments


DIGIT_MAP = [
    [0, 1, 2, 3, 4, 5],     # 0
    [1, 2],                 # 1
    [0, 1, 6, 4, 3],        # 2
    [0, 1, 6, 2, 3],        # 3
    [5, 6, 1, 2],           # 4
    [0, 5, 6, 2, 3],        # 5
    [0, 5, 6, 4, 2, 3],     # 6
    [0, 1, 2],              # 7
    [0, 1, 2, 3, 4, 5, 6],  # 8
    [0, 1, 2, 3, 5, 6],     # 9
]

DIGIT_PATHS = [
    "M12 0 H60 L69 8 L59 16 H13 L4 8Z",
    "M63 19 L71 10 L78 19 V62 L70 70 L63 62Z",
    "M63 83 L70 75 L78 83 V126 L70 135 L63 126Z",
    "M13 130 H59 L69 138 L60 146 H12 L4 138Z",
    "M0 83 L8 75 L15 83 V126 L8 135 L0 126Z",
    "M0 19 L8 10 L15 19 V62 L8 70 L0 62Z",
    "M13 65 H59 L68 73 L59 81 H13 L4 73Z",
]

BRACKET_PATH = (
    "M-13 1 H-25 V145 H-13 "
    "M186 1 H198 V145 H186"
)

# ==================================================
# 4. Custom BOOST vector glyphs
# ==================================================

BOOST_PATHS = [

    # B
    (
        "M0 0 H27 L35 8 V17 L29 23 "
        "L35 29 V40 L27 48 H0 Z "
        "M9 9 V19 H23 L26 16 V12 L23 9 Z "
        "M9 28 V39 H23 L26 36 V31 L23 28 Z"
    ),

    # O
    (
        "M8 0 H27 L35 8 V40 L27 48 "
        "H8 L0 40 V8 Z "
        "M12 9 L9 12 V36 L12 39 "
        "H23 L26 36 V12 L23 9 Z"
    ),

    # O
    (
        "M8 0 H27 L35 8 V40 L27 48 "
        "H8 L0 40 V8 Z "
        "M12 9 L9 12 V36 L12 39 "
        "H23 L26 36 V12 L23 9 Z"
    ),

    # S
    (
        "M8 0 H35 V9 H12 L9 12 V17 "
        "L12 20 H27 L35 28 V40 L27 48 "
        "H0 V39 H23 L26 36 V31 L23 28 "
        "H8 L0 20 V8 Z"
    ),

    # T
    (
        "M0 0 H35 V9 H22 V48 "
        "H13 V9 H0 Z"
    ),
]

def _state(remaining):
  remaining = min(BOOST_DURATION, max(0.0, remaining))
  return math.ceil(remaining * SEGMENT_COUNT / BOOST_DURATION), math.ceil(remaining)


def _flicker(since_change):
  """Brightness 0..1 at seconds since the display last updated; 1 once it has settled."""
  for until, level in FLICKER:
    if since_change < until:
      return level
  return 1.0


def _run_state(elapsed):
  """(segments lit from the far end, digit, BOOST lit, brightness) at seconds into a run.

  The brightness flickers after each update and applies to the digits and the lit bar.
  """
  if elapsed < CHARGE_DURATION:
    elapsed = max(0.0, elapsed)
    progress = elapsed / CHARGE_DURATION
    lit, number = _charge_state(progress)
    # A segment lights and the digit steps every CHARGE_DURATION / SEGMENT_COUNT.
    return lit, number, int(progress * 10) % 2 == 0, _flicker(elapsed % (CHARGE_DURATION / SEGMENT_COUNT))
  countdown = elapsed - CHARGE_DURATION
  lit, number = _state(BOOST_DURATION - countdown)
  # A segment goes out and the digit drops on each whole second of the countdown.
  since_change = countdown % 1.0 if countdown < BOOST_DURATION else countdown - BOOST_DURATION
  return lit, number, True, _flicker(since_change)


def _charge_state(progress):
  progress = min(1.0, max(0.0, progress))
  # Ten digit steps in the charge time; 10 itself is the first countdown frame.
  return math.ceil(progress * SEGMENT_COUNT), min(9, int(progress * 10))


def _path_contours(path):
  tokens = iter(re.findall(r"[MLHVZ]|-?\d+(?:\.\d+)?", path))
  contours = []
  points = []
  for command in tokens:
    if command == "Z":
      contours.append(points)
      points = []
    elif command in ("M", "L"):
      if command == "M" and points:
        contours.append(points)
        points = []
      points.append((float(next(tokens)), float(next(tokens))))
    elif command == "H":
      points.append((float(next(tokens)), points[-1][1]))
    elif command == "V":
      points.append((points[-1][0], float(next(tokens))))
    else:
      raise ValueError(f"Unsupported path command: {command}")
  if points:
    contours.append(points)
  return contours


def _triangulate(contours):
  # Each horizontal slab has straight edges and a fixed intersection order.
  # Pair intersections by parity so the B and O counters remain transparent.
  points = [point for contour in contours for point in contour]
  levels = sorted({point[1] for point in points})
  edges = []
  for contour in contours:
    for a, b in zip(contour, contour[1:] + contour[:1], strict=True):
      if a[1] == b[1]:
        continue
      if a[1] > b[1]:
        a, b = b, a
      slope = (b[0] - a[0]) / (b[1] - a[1])
      edges.append((a[1], b[1], a[0], slope))

  vertices = []
  for top, bottom in zip(levels, levels[1:]):
    middle = (top + bottom) / 2
    spans = sorted(
      (x + (top - low) * slope, x + (bottom - low) * slope)
      for low, high, x, slope in edges if low <= middle < high
    )
    spans.sort(key=lambda span: sum(span))
    for left, right in zip(spans[::2], spans[1::2], strict=True):
      tl, tr = (left[0], top), (right[0], top)
      bl, br = (left[1], bottom), (right[1], bottom)
      vertices.extend((tl, bl, br, tl, br, tr))
  return tuple(vertices)


def _normal(a, b):
  dx, dy = b[0] - a[0], b[1] - a[1]
  length = math.hypot(dx, dy)
  return -dy / length, dx / length


def _offset_polygon(points, distance):
  # Miter joins, as used by the reference progress-path strokes.
  normals = [_normal(a, b) for a, b in zip(points, points[1:] + points[:1], strict=True)]
  result = []
  for i, (x, y) in enumerate(points):
    a, b = normals[i - 1], normals[i]
    factor = distance / (1 + a[0] * b[0] + a[1] * b[1])
    result.append((x + factor * (a[0] + b[0]), y + factor * (a[1] + b[1])))
  return result


def _round_stroke(points, radius):
  vertices = []
  for a, b in zip(points, points[1:]):
    nx, ny = _normal(a, b)
    vertices.extend(_triangulate([[
      (a[0] + nx * radius, a[1] + ny * radius),
      (b[0] + nx * radius, b[1] + ny * radius),
      (b[0] - nx * radius, b[1] - ny * radius),
      (a[0] - nx * radius, a[1] - ny * radius),
    ]]))
  for x, y in points:
    vertices.extend(_triangulate([[
      (x + radius * math.cos(i * math.tau / 32), y + radius * math.sin(i * math.tau / 32))
      for i in range(32)
    ]]))
  return vertices


def _countdown_transform(x, y):
  return 139 + 0.84 * x, 103.68 + 0.84 * y


def _digit_geometry(index, path):
  skew = math.tan(math.radians(-8))
  return _triangulate([
    [_countdown_transform(x + index * 94 + y * skew, y) for x, y in contour]
    for contour in _path_contours(path)
  ])


def _boost_geometry(index, path):
  scale = BOOST_FONT_SIZE / 48
  skew = math.tan(math.radians(-13))
  return _triangulate([
    [(416 + scale * (x + index * 39 - 97 + skew * (y - 24)), 165 + scale * (y - 24))
     for x, y in contour]
    for contour in _path_contours(path)
  ])


def _color(hex_color):
  return rl.Color(*bytes.fromhex(hex_color[1:]), 255)


def _blend(low, high, level):
  return rl.Color(*(round(a + (b - a) * level) for a, b in ((low.r, high.r), (low.g, high.g), (low.b, high.b))), 255)


def _draw_triangles(vertices, color):
  rgba = color.r | color.g << 8 | color.b << 16 | color.a << 24
  rl.cpu.triangles(vertices, np.full(len(vertices), rgba, dtype=np.uint32), rl.cpu.TRIANGLE_LIST)


class AsuradaBoost:
  """Native component for the comma four 536 x 240 drawing surface."""

  def __init__(self):
    self._started_at = None
    self._bar = []
    for segment in generate_segments():
      points = [(round(x, 4), round(y, 4)) for x, y in segment]
      fill = _triangulate([points])
      stroke = _triangulate([_offset_polygon(points, 0.5), _offset_polygon(points, -0.5)])
      self._bar.append((np.asarray(fill, np.float32), np.asarray(stroke, np.float32)))
    self._brackets = np.array([
      _countdown_transform(x, y) for contour in _path_contours(BRACKET_PATH)
      for x, y in _round_stroke(contour, 3.5)
    ], np.float32)
    self._digits = tuple(
      tuple(np.asarray(_digit_geometry(index, path), np.float32) for path in DIGIT_PATHS) for index in range(2)
    )
    self._boost = np.array([
      vertex for index, path in enumerate(BOOST_PATHS) for vertex in _boost_geometry(index, path)
    ], np.float32)
    self._background = _color(BACKGROUND)
    self._active = _color(ACTIVE_RED)
    self._inactive = _color(INACTIVE_RED)
    self._border = _color(SEGMENT_BORDER)
    self._white = _color(DIGIT_COLOR)

  def start(self):
    self._started_at = time.monotonic()

  def cancel(self):
    self._started_at = None

  def draw(self, *, allowed, alert_active):
    """Return whether this component drew a frame. A warning cancels the run."""
    if not allowed or alert_active:
      self.cancel()
    if self._started_at is None:
      return False
    self.draw_run(time.monotonic() - self._started_at)
    return True

  def draw_run(self, elapsed):
    """Draw a run from seconds since its start: CHARGE_DURATION of charge-up, then the countdown.

    Charge-up fills the bar from its far end back, so the countdown drains it the same way it
    filled; the digits count 0 -> 9 and BOOST flashes. Each update flickers, then holds.
    """
    lit, number, boost_on, level = _run_state(elapsed)
    self._draw(lit, number, self._active if boost_on else self._inactive, level)

  def draw_charge(self, progress):
    self.draw_run(progress * CHARGE_DURATION)

  def draw_frame(self, remaining):
    """Draw a deterministic countdown state for the standalone mock and screenshots."""
    self.draw_run(CHARGE_DURATION + BOOST_DURATION - remaining)

  def _draw(self, lit, number, boost_color, level):
    rl.draw_rectangle(0, 0, WIDTH, HEIGHT, self._background)
    rl.cpu.target_raylib()
    bar_color = _blend(self._inactive, self._active, level)
    for i, (fill, stroke) in enumerate(self._bar):
      _draw_triangles(fill, bar_color if i >= SEGMENT_COUNT - lit else self._inactive)
      _draw_triangles(stroke, self._border)
    _draw_triangles(self._brackets, self._white)
    digit_color = _blend(self._background, self._white, level)
    for position, digit in enumerate(divmod(number, 10)):
      for segment, vertices in enumerate(self._digits[position]):
        color = digit_color if segment in DIGIT_MAP[digit] else self._background
        _draw_triangles(vertices, color)
    _draw_triangles(self._boost, boost_color)
