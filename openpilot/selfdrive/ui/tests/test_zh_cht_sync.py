import ast
import json
import re
import string
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from openpilot.selfdrive.ui.translations.potools import _static_string, parse_po, extract_offroad_strings
from openpilot.system.ui.lib import multilang as lang


ROOT = Path(__file__).resolve().parents[4]
PO = ROOT / 'openpilot/selfdrive/ui/translations/app_zh-CHT.po'


class TestTraditionalChineseSync(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    _, cls.entries = parse_po(PO)
    cls.translations, _ = lang.load_translations(PO)

  def test_no_duplicate_or_empty_translations(self):
    assert all(count == 1 for count in Counter(e.msgid for e in self.entries).values())
    assert all(e.msgstr or e.msgstr_plural for e in self.entries)

  def test_c4_settings_and_onboarding_labels_translated(self):
    translations = {**lang.C4_ZH_CHT_TRANSLATIONS, **self.translations}

    def check_label(arg):
      if isinstance(arg, ast.IfExp):
        check_label(arg.body)
        check_label(arg.orelse)
      elif isinstance(arg, ast.BoolOp) and isinstance(arg.op, ast.Or):
        check_label(arg.values[-1])
      elif (text := _static_string(arg)) and text not in ('prime', 'prime lite', 'connect.comma.ai'):
        assert translations.get(text), (relative, arg.lineno, text)

    ui = ROOT / 'openpilot/selfdrive/ui'
    for relative in ('mici/layouts/onboarding.py', 'mici/layouts/settings/developer.py', 'mici/layouts/settings/driving.py',
                     'mici/layouts/settings/device/device_layout.py', 'mici/layouts/settings/device/prime.py',
                     'mici/layouts/settings/network/__init__.py', 'mici/layouts/settings/network/wifi_ui.py',
                     'mici/onroad/augmented_road_view.py', 'sunnypilot/mici/layouts/onboarding.py', 'sunnypilot/mici/layouts/sunnylink.py'):
      tree = ast.parse((ui / relative).read_text(encoding='utf-8'))
      for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
          continue
        for kw in node.keywords:
          if kw.arg in ('title', 'description'):
            check_label(kw.value)
        if isinstance(node.func, ast.Attribute) and node.func.attr in ('set_text', 'set_value'):
          for arg in node.args[:1]:
            check_label(arg)
        if isinstance(node.func, ast.Name) and node.func.id in ('BigButton', 'GreyBigButton', 'BigConfirmationCircleButton', 'BigPillButton',
                                                               'BigParamControl', 'BigMultiParamToggle', 'UnifiedLabel'):
          label_count = 1 if node.func.id in ('BigParamControl', 'BigMultiParamToggle', 'UnifiedLabel') else 2
          for arg in node.args[:label_count]:
            check_label(arg)

  def test_c4_compatibility_table_has_no_duplicate_keys(self):
    tree = ast.parse((ROOT / 'openpilot/system/ui/lib/multilang.py').read_text(encoding='utf-8'))
    for node in tree.body:
      if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'C4_ZH_CHT_TRANSLATIONS' for t in node.targets):
        keys = [ast.literal_eval(key) for key in node.value.keys]
        assert len(keys) == len(set(keys))

  def test_c4_model_and_camera_labels(self):
    translations = {**lang.C4_ZH_CHT_TRANSLATIONS, **self.translations}
    for text in ('record & upload cabin camera', 'small models', 'big models', 'small model', 'big model',
                 'active', 'Default', 'unavailable', 'getting ready', 'queued',
                 'refresh models', 'clear cache', 'fetching...', 'clearing...', 'ready'):
      assert translations.get(text) and translations[text] != text, text
    assert translations['active model'] == '目前模型'
    assert translations['looking for driver'] == '正在偵測駕駛'

  def test_placeholders_preserved(self):
    def placeholders(text):
      fields = [field for _, field, _, _ in string.Formatter().parse(text) if field is not None]
      return sorted(fields + re.findall(r'%(?:n|\d+)', text))

    for entry in self.entries:
      for translated in ([entry.msgstr] if not entry.is_plural else entry.msgstr_plural.values()):
        assert placeholders(entry.msgid) == placeholders(translated), entry.msgid

  def test_offroad_alerts_are_translated(self):
    alerts = json.loads((ROOT / 'openpilot/selfdrive/selfdrived/alerts_offroad.json').read_text())
    for key, alert in alerts.items():
      if alert['text'] != '%1':
        assert self.translations.get(alert['text']), key
    for text in ('install now', 'Big Model',
                 "Failed to get available branches. Ensure you're connected to the internet and try again."):
      assert self.translations.get(text), text

  def test_offroad_alert_translates_before_substitution(self):
    with patch.object(lang, 'tr', side_effect=lambda text: self.translations.get(text, text)):
      alerts = json.loads((ROOT / 'openpilot/selfdrive/selfdrived/alerts_offroad.json').read_text())
      template = alerts['Offroad_ChestnutUsbSlow']['text']
      text = lang.translate_offroad_alert(template, '480 Mbps')
      assert '連線速度過慢' in text and '480 Mbps' in text and '%1' not in text
      extra = 'Chestnut power restored. Restart the car to retry.'
      assert lang.translate_offroad_alert('%1', extra) == self.translations[extra]

  def test_untranslated_alert_is_unchanged(self):
    with patch.object(lang, 'tr', side_effect=lambda text: text):
      assert lang.translate_offroad_alert('GPU temperature %1', '85 °C') == 'GPU temperature 85 °C'

  def test_offroad_alert_catalog_is_complete(self):
    for entry in extract_offroad_strings(ROOT):
      assert self.translations.get(entry.msgid), entry.msgid

  def test_lane_and_speed_limit_alerts_fit_the_c4_title(self):
    # C4 draws titles of up to 12 characters at its largest size, where a line holds five
    # Chinese characters and the screen two lines. Longer lines break mid-word or are cut off.
    for text in ('Lane Departure Detected', 'Lane Change Unavailable: Road Edge',
                 'Auto adjusting to speed limit', 'Auto adjusting to last speed limit'):
      lines = self.translations[text].split('\n')
      assert len(lines) <= 2 and all(len(line) <= 5 for line in lines), (text, lines)

  def test_formatted_alerts_use_templates(self):
    templates = ('Drive above %1 to engage', 'Remount Device (Pitch: %1°, Yaw: %2°)', 'Driving Personality: %1', '%1 hours')
    with patch.object(lang, 'tr', side_effect=lambda text: self.translations.get(text, text)):
      assert lang.translate_template('Drive above 50 km/h to engage', templates) == self.translations[templates[0]].replace('%1', '50 km/h')
      text = lang.translate_template('Remount Device (Pitch: -1.5°, Yaw: 2.0°)', templates)
      assert '-1.5°' in text and '2.0°' in text and '%' not in text and 'Pitch' not in text
      assert self.translations['Standard'] in lang.translate_template('Driving Personality: Standard', templates)
      assert lang.translate_template('radard, plannerd', templates) == 'radard, plannerd'
      alerts = json.loads((ROOT / 'openpilot/selfdrive/selfdrived/alerts_offroad.json').read_text())
      assert '3 小時後' in lang.translate_offroad_alert(alerts['Offroad_ConnectivityNeededPrompt']['text'], '3 hours')

  def test_asurada_description_matches_the_threshold(self):
    source = (ROOT / 'openpilot/selfdrive/ui/asurada.py').read_text(encoding='utf-8')
    threshold = re.search(r'^SHIFT_PCT = (\d+)', source, re.M)[1]
    text = next(t for t in self.translations if t.startswith('Caddy: floor it'))
    assert f'at least {threshold}% throttle' in text and f'油門達 {threshold}%，' in self.translations[text]

  def test_new_c4_settings_and_esim_labels(self):
    for text in ('scroll for details', 'add profile', 'scan QR code', 'nickname', 'slide to delete',
                 'not an LPA code', 'hold QR code to camera', 'installing profile', 'please wait',
                 'Select the software branch to download on the next update check.'):
      assert self.translations.get(text) and self.translations[text] != text, text


if __name__ == '__main__':
  unittest.main()
