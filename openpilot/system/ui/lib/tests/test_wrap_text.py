import unittest
from types import SimpleNamespace
from unittest.mock import patch

from openpilot.system.ui.lib import wrap_text as module

FONT = SimpleNamespace(texture=SimpleNamespace(id=0))


def measure(_font, text, _size, _spacing=0):
  # Chinese characters are two wide, everything else one
  return SimpleNamespace(x=sum(2 if ord(c) > 0x2E80 else 1 for c in text), y=1)


class TestWrapText(unittest.TestCase):
  def wrap(self, text, width):
    module._cache.clear()
    with patch.object(module, 'measure_text_cached', measure), patch.object(module, 'font_fallback', lambda font, _: font):
      return module.wrap_text(FONT, text, 10, width)

  def test_english_wraps_on_spaces(self):
    self.assertEqual(self.wrap('press the brake', 10), ['press the', 'brake'])
    self.assertEqual(self.wrap('one\n\ntwo', 10), ['one', '', 'two'])

  def test_chinese_continues_after_a_latin_word(self):
    self.assertEqual(self.wrap('使用 openpilot 輔助駕駛', 18), ['使用 openpilot 輔', '助駕駛'])

  def test_punctuation_stays_with_its_text(self):
    self.assertEqual(self.wrap('請立即接手。', 10), ['請立即', '接手。'])
    self.assertEqual(self.wrap('自動煞車（AEB）', 10), ['自動煞車', '（AEB）'])
    self.assertEqual(self.wrap('請立即（接手）', 8), ['請立即', '（接手）'])

  def test_no_single_character_on_the_last_line(self):
    self.assertEqual(self.wrap('滑動以解除安裝', 12), ['滑動以解除', '安裝'])

  def test_long_url_breaks_and_nothing_is_lost(self):
    for text in ('請前往 https://community.sunnypilot.ai/ 並提供裝置的 Dongle ID，以便排查問題。', '（VW）速限 [50%] 「測試」', '。。', '（（'):
      for width in range(4, 40, 3):
        lines = self.wrap(text, width)
        self.assertEqual(''.join(''.join(lines).split()), ''.join(text.split()), (text, width))
        self.assertTrue(all(lines))


if __name__ == '__main__':
  unittest.main()
