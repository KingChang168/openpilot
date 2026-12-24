from importlib.resources import files
import json
import os
import re
from typing import TYPE_CHECKING
from openpilot.common.basedir import BASEDIR
from openpilot.common.swaglog import cloudlog

if TYPE_CHECKING:
  from openpilot.common.params import Params
else:
  try:
    from openpilot.common.params import Params
  except (ImportError, OSError):
    Params = None

SYSTEM_UI_DIR = os.path.join(BASEDIR, "openpilot/system", "ui")
UI_DIR = files("openpilot.selfdrive.ui")
TRANSLATIONS_DIR = UI_DIR.joinpath("translations")
LANGUAGES_FILE = TRANSLATIONS_DIR.joinpath("languages.json")

FONT_FALLBACK_LANGUAGES = [
  "th",
  "zh-CHT",
  "zh-CHS",
  "ko",
  "ja",
]

C4_ZH_CHT_TRANSLATIONS = {
  "Next, we'll confirm comma four can see you.": "接著確認 comma four 能否看見您。",
  "sunnypilot uses the cabin camera to monitor driver attentiveness.": "sunnypilot 用車內鏡頭監測駕駛是否專注。",
  "If it does not have a clear view of the driver, unplug and remount.": "若看不清駕駛，請拔除電源並重新安裝。",
  "welcome to sunnypilot": "歡迎使用 sunnypilot",
  "sunnypilot is a driver assistance system.": "sunnypilot 是駕駛輔助系統。",
  "It can assist with steering, accelerating, and braking.": "可協助轉向、加速及煞車。",
  "It works with an attentive driver, not without one. You must be ready to take over at all times.": "駕駛必須全程專注，隨時準備接手。",
  "sunnypilot is not a self-driving car. You are fully responsible for driving the car.": "sunnypilot 不是自動駕駛。駕駛須負全部行車責任。",
  "engaging\nsunnypilot": "啟用 sunnypilot",
  "Engage sunnypilot with your cruise control buttons.": "使用巡航控制鍵啟用 sunnypilot。",
  "While engaged, you can override the accelerator and steering at any time.": "啟用時，您仍可隨時接管油門與方向盤。",
  "Disengage at any time by pressing the brake or your car's cancel button.": "踩煞車或按取消鍵可隨時解除。",
  "See your car's manual for info and limits that may apply.": "相關資訊與限制請參閱車主手冊。",
  "read more about openpilot limitations": "瞭解 openpilot 的限制",
  "changing\nlanes": "變換車道",
  "sunnypilot can perform assisted lane changes.": "sunnypilot 可協助變換車道。",
  "Above 20 mph (32 km/h), signal and nudge the wheel to initiate.": "車速超過 20 mph（32 km/h）時，打方向燈並輕推方向盤即可啟動。",
  "Check the lane is clear. Once started, sunnypilot won't stop for other cars.": "請先確認車道淨空。開始變換後，系統不會因其他車輛而停止變換。",
  "sunnypilot adaptive cruise control": "sunnypilot 主動巡航",
  "On certain supported cars, sunnypilot controls your speed.": "部分支援車款可由 sunnypilot 控制車速。",
  "sunnypilot uses your set speed as a maximum, not a target speed to drive.": "設定的速度是上限，並非目標車速。",
  "It can slow for curves, stop for stop signs, stop for red lights, and more.": "可在彎道減速、遇停車標誌或紅燈停車等。",
  "Adjust the max speed using your cruise control buttons.": "使用巡航控制鍵調整速度上限。",
  "ssh keys": "SSH 金鑰",
  "ASURADA BOOST": "ASURADA BOOST",
  "Show eGPU Temperatures": "顯示外接 GPU 溫度",
  "prime adds 24/7 LTE to device and 1 year of cloud storage in connect.": "prime 提供全天候 LTE 連線及一年的 connect 雲端儲存空間。",
  "prime lets you view live video and GPS location remotely in connect.": "prime 可透過 connect 遠端查看即時影像與 GPS 位置。",
  "prime also includes commacare extended device warranty.": "prime 也包含 commacare 裝置延長保固。",
  "manage prime": "管理 prime",
  "scan to open\ndevice prime settings": "掃碼開啟\n裝置 prime 設定",
  "finish setup": "完成設定",
  "scan QR code or visit connect.comma.ai": "掃描 QR 碼或前往 connect.comma.ai",
  "connect lets you review recent driving footage and bookmark events.": "在 connect 可回看近期行車影像並標記事件。",
  "dismiss": "關閉",
  "next": "下一步",
  "back": "返回",
  "not set": "未設定",
  "record & upload cabin camera": "錄製並上傳\n車內鏡頭影像",
  "Upload cabin camera data to help improve driver monitoring.": "上傳車內鏡頭資料，協助改善駕駛監控。",
  "Record microphone audio while driving.\nAudio is included in dashcam videos in sunnylink.":
    "行車時錄製麥克風音訊。\nsunnylink 的行車紀錄影片會包含錄音。",
  "small models": "小模型",
  "big models": "大模型",
  "small model": "小模型",
  "big model": "大模型",
  "active": "使用中",
  "unavailable": "無法使用",
  "getting ready": "準備中",
  "queued": "等待中",
  "refresh models": "重新整理模型",
  "clear cache": "清除快取",
  "fetching...": "取得中…",
  "clearing...": "清除中…",
  "No models available": "沒有可用模型",
  "No models are available for this hardware yet. Connect to the internet and refresh the model list.":
    "目前沒有適用於此硬體的模型。請連上網路並重新整理模型清單。",
  "scroll to continue": "向下捲動以繼續",
  "enable alpha\nlongitudinal": "啟用 Alpha\n縱向控制",
  "enabling alpha longitudinal": "啟用 Alpha 縱向控制",
  "WARNING: alpha longitudinal control may disable Automatic Emergency Braking (AEB)": "警告：Alpha 縱向控制可能會停用自動緊急煞車（AEB）。",
  "On this car, openpilot defaults to the stock system's built-in ACC.": "此車輛的 openpilot 預設使用原廠 ACC。",
  "Enabling this will switch to openpilot longitudinal control.": "啟用後將改由 openpilot 控制加速與煞車。",
  "Using Experimental mode is recommended with openpilot longitudinal control alpha.": "使用 openpilot Alpha 縱向控制時，建議搭配實驗模式。",
  "enable\nexperimental mode": "啟用\n實驗模式",
  "enabling\nexperimental mode": "啟用\n實驗模式",
  "openpilot defaults to driving in chill mode.": "openpilot 預設使用一般模式駕駛。",
  "Experimental mode enables alpha-level features that aren't ready for chill mode.": "實驗模式會啟用尚未成熟、尚不適用於一般模式的 Alpha 功能。",
  "End-to-End Longitudinal Control": "端到端縱向控制",
  "Let the driving model control the gas and brakes.": "讓駕駛模型控制油門與煞車。",
  "openpilot will drive as it thinks a human would, including stopping for red lights and stop signs.":
    "openpilot 會依模型預測的人類駕駛方式行駛，包括遇到紅燈與停車標誌時停車。",
  "The set speed will only act as an upper bound.": "設定速度僅作為速度上限。",
  "This is an alpha quality feature; mistakes should be expected.": "此功能仍處於 Alpha 測試階段，可能發生錯誤。",
  "New Driving Visualization": "新的行車視覺化畫面",
  "The path will change colors to communicate acceleration intent.": "行駛路徑會變換顏色，顯示加減速意圖。",
  "Red for braking, green for acceleration, and gray for coasting.": "紅色表示煞車、綠色表示加速、灰色表示滑行。",
  "allow data uploading": "允許上傳資料",
  "no, don't upload": "不要上傳",
  "accept\nterms": "接受\n條款",
  "decline &\nuninstall": "拒絕並\n解除安裝",
  "terms of\nservice": "服務\n條款",
  "You must accept the Terms of Service to use sunnypilot.": "您必須接受服務條款才能使用 sunnypilot。",
  "driver monitoring\ncheck": "駕駛監控\n檢查",
  "Next, we'll check if comma four can detect the driver properly.": "接下來將檢查 comma four 是否能正確偵測駕駛。",
  "sunnypilot uses the cabin camera to check if the driver is distracted.": "sunnypilot 使用車內鏡頭偵測駕駛是否分心。",
  "If it does not have a clear view of the driver, unplug and remount before continuing.": "若鏡頭無法清楚看見駕駛，請先拔除電源並重新調整安裝位置，再繼續。",
  "looking for driver": "正在偵測駕駛",
  "make sure comma\nfour can see your face": "請確認 comma four\n能看見您的臉部",
  "Remount if your face is blocked, or driver monitoring has difficulty tracking your face.": "若臉部被遮擋，或駕駛監控無法穩定追蹤臉部，請重新調整安裝位置。",
  "driver camera data": "駕駛監控鏡頭資料",
  "do you want to share video data for training?": "是否分享影像資料供模型訓練使用？",
  "Sharing your data with comma helps improve openpilot and sunnypilot for everyone.": "與 comma 分享資料，有助於改善所有使用者的 openpilot 與 sunnypilot。",
  "what is sunnypilot?": "什麼是 sunnypilot？",
  "1. sunnypilot is a driver assistance system.": "1. sunnypilot 是駕駛輔助系統。",
  "2. You must pay attention at all times.": "2. 您必須隨時專心注意路況。",
  "3. You must be ready to take over at any time.": "3. 您必須隨時準備接手駕駛。",
  "4. You are fully responsible for driving the car.": "4. 您須對車輛駕駛負全部責任。",
  "swipe for QR code": "滑動以顯示 QR 碼",
  "or go to https://sunnypilot.ai/terms": "或前往\nhttps://sunnypilot.ai/terms",
  "Advanced Settings": "進階設定",
  "VW: Blind Spot Driving Side": "VW：盲點系統駕駛側",
  "Left-Hand Drive": "左駕",
  "Right-Hand Drive": "右駕",
  "Speed Limit Display & Warning": "速限顯示與警告",
  "Off": "關閉",
  "driving personality": "駕駛風格",
  "aggressive": "積極",
  "standard": "標準",
  "relaxed": "舒適",
  "experimental mode": "實驗模式",
  "use metric units": "使用公制單位",
  "lane departure warnings": "車道偏離警示",
  "always-on driver monitor": "持續駕駛監控",
  "record & upload driver camera": "錄製並上傳\n駕駛監控影像",
  "record & upload mic audio": "錄製並上傳\n麥克風音訊",
  "enable sunnypilot": "啟用 sunnypilot",
  "VW: Lateral Correction (Recommended)": "VW：\n橫向修正（建議）",
  "Enable Accel Bar": "顯示加速度條",
  "SSH keys": "SSH 金鑰",
  "joystick debug mode": "搖桿控制測試模式",
  "longitudinal maneuver mode": "縱向操控測試模式",
  "lateral maneuver mode": "橫向操控測試模式",
  "alpha longitudinal": "Alpha 縱向控制",
  "ui debug mode": "UI 除錯模式",
  "Loading...": "載入中…",
  "Not set": "尚未設定",
  "Please connect to Wi-Fi to fetch your key.": "請連接 Wi-Fi 以取得金鑰。",
  "device ID": "裝置 ID",
  "serial": "序號",
  "target branch": "目標分支",
  "update sunnypilot": "更新 sunnypilot",
  "force download": "強制下載",
  "loading...": "載入中…",
  "enable ADB": "啟用 ADB",
  "enable SSH": "啟用 SSH",
  "firehose mode": "Firehose 模式",
  "enable\nsunnylink": "啟用\nsunnylink",
  "disable\nsunnylink": "停用\nsunnylink",
  "sunnylink enables secured remote access to your comma device from anywhere.": "透過 sunnylink 安全地遠端存取裝置。",
  "try again later.": "請稍後再試。",
  "slide to restart": "滑動以\n重新啟動",
  "slide to\nuninstall": "滑動以\n解除安裝",
  "regulatory info": "法規資訊",
  "driver\ncamera preview": "駕駛監控鏡頭\n預覽",
  "review\ntraining guide": "檢視\n使用教學",
  "terms &\nconditions": "條款與\n細則",
  "subscribed": "已訂閱",
  "not subscribed": "未訂閱",
  "account": "帳號",
  "status": "狀態",
  "pair to connect": "與 comma connect 配對",
  "claim prime trial": "領取 Prime 試用",
  "try prime for\n30 days": "試用 Prime\n30 天",
  "scan to claim trial": "掃碼領取試用",
  "scan to manage\nprime status": "掃碼管理\nPrime 訂閱",
  "upgrade to prime": "升級至 Prime",
  "update now": "立即更新",
  "updater failed\nto respond": "更新程式沒有回應",
  "failed to update": "更新失敗",
  "download update": "下載更新",
  "up to date": "已是最新版本",
  "wi-fi": "Wi-Fi",
  "sim": "SIM 卡",
  "esim": "eSIM",
  "no sim": "未插入 SIM 卡",
  "starting": "啟動中",
  "starting...": "啟動中…",
  "connecting...": "連線中…",
  "obtaining IP...": "取得 IP 位址中…",
  "wrong password": "密碼錯誤",
  "connect": "連線",
  "connected": "已連線",
  "tethering": "網路共享中",
  "not connected": "未連線",
  "enable tethering": "啟用網路共享",
  "enable roaming": "啟用數據漫遊",
  "tethering password": "網路共享密碼",
  "network usage": "網路用量設定",
  "apn settings": "APN 設定",
  "cellular metered": "行動網路\n計量付費",
  "edit": "編輯",
  "slide to forget": "滑動以\n移除此網路",
  "searching for networks": "正在搜尋網路",
  "forgetting...": "正在移除…",
  "not in range": "不在範圍內",
  "unsupported": "不支援",
  "start the car to\nuse sunnypilot": "發動車輛以\n使用 sunnypilot",
  "start the car": "請發動車輛",
  "to use sunnypilot": "以使用 sunnypilot",
  "openpilot starting": "openpilot 啟動中",
  "openpilot can't start": "openpilot 無法啟動",
  "check alerts": "請查看警示",
  "system booting": "系統啟動中",
  "ready": "就緒",
  "openpilot can't start\ncheck alerts": "openpilot 無法啟動\n請查看警示",
  "pair with comma connect": "與 comma connect 配對",
  "cache size": "快取大小",
  "Vehicle in Left Blind Spot": "左側盲點有車輛",
  "Vehicle in Right Blind Spot": "右側盲點有車輛",
  "Vehicle in Blind Spot": "盲點有車輛",
  "longitudinal": "縱向",
  "lateral": "橫向",
  "This alert will be cleared when new maps are downloaded.": "下載新圖資後，此警示就會消失。",
  "reset calibration": "重設校正",
  "joystick debug\nmode": "搖桿控制\n測試模式",
  "enter GitHub username...": "輸入 GitHub 帳號…",
  "enter password...": "輸入密碼…",
  "enter APN...": "輸入 APN…",
  "slide to\nreset": "滑動以\n重設校正",
  "slide to\nreboot": "滑動以\n重新啟動",
  "slide to\npower off": "滑動以\n關機",
  "Disengage to reset": "請先解除控制，再重設校正",
  "Disengage to reboot": "請先解除控制，再重新啟動",
  "Disengage to power off": "請先解除控制，再關機",
  "Disengage to uninstall": "請先解除控制，再解除安裝",
  "start": "開始",
  "slide to install\nopenpilot": "滑動以安裝\nopenpilot",
  "slide to install\ncustom software": "滑動以安裝\n自訂軟體",
  "caution: installing\n3rd party software": "注意：即將安裝\n第三方軟體",
  "swipe down to go back": "向下滑動即可返回",
  "swipe down to go\nback and try again": "向下滑動返回\n再試一次",
  "• It has not been tested by comma.": "• 未經 comma 測試。",
  "• It may not comply with safety standards.": "• 可能不符合安全標準。",
  "• It may damage your device and/or vehicle.": "• 可能損壞裝置或車輛。",
  "how to restore to a\nfactory state later": "日後如何\n還原原廠狀態",
  "connect to\ninternet": "連上網路",
  "waiting for\ninternet...": "等待網路…",
  "connect to\ncontinue": "連線後繼續",
  "install openpilot": "安裝 openpilot",
  "choose software": "選擇軟體",
  "custom software URL...": "自訂軟體網址…",
  "download failed": "下載失敗",
  "update failed": "更新失敗",
  "download\n& install": "下載並安裝",
  "update required": "需要更新",
  "the download size\nis approximately 1 GB": "下載大小約 1 GB",
  "downloading...": "下載中…",
  "reboot\ndevice": "重新啟動\n裝置",
  "reset &\nerase": "重設並\n清除資料",
  "cancel": "取消",
  "factory reset": "恢復原廠設定",
  "resetting device": "正在重設裝置",
  "resetting erases\nall user content & data": "重設會清除\n所有使用者資料",
  "Resetting erases all user content & data.": "重設會清除所有使用者內容與資料。",
  "user data partition\ncould not be mounted": "無法掛載資料分割區",
  "reset triggered by\ntapping the screen": "因點按螢幕觸發重設",
  "For a deeper reset, go to\nhttps://flash.comma.ai": "如需更完整的重設，請前往\nhttps://flash.comma.ai",
}

# Plural form selectors for supported languages
PLURAL_SELECTORS = {
  'en': lambda n: 0 if n == 1 else 1,
  'de': lambda n: 0 if n == 1 else 1,
  'fr': lambda n: 0 if n <= 1 else 1,
  'pt-BR': lambda n: 0 if n <= 1 else 1,
  'es': lambda n: 0 if n == 1 else 1,
  'tr': lambda n: 0 if n == 1 else 1,
  'uk': lambda n: 0 if n % 10 == 1 and n % 100 != 11 else (1 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 2),
  'ro': lambda n: 0 if n == 1 else (1 if n == 0 or 0 < n % 100 < 20 else 2),
  'th': lambda n: 0,
  'zh-CHT': lambda n: 0,
  'zh-CHS': lambda n: 0,
  'ko': lambda n: 0,
  'ja': lambda n: 0,
}


def _parse_quoted(s: str) -> str:
  """Parse a PO-format quoted string."""
  s = s.strip()
  if not (s.startswith('"') and s.endswith('"')):
    raise ValueError(f"Expected quoted string: {s!r}")
  s = s[1:-1]
  result: list[str] = []
  i = 0
  while i < len(s):
    if s[i] == '\\' and i + 1 < len(s):
      c = s[i + 1]
      if c == 'n':
        result.append('\n')
      elif c == 't':
        result.append('\t')
      elif c == '"':
        result.append('"')
      elif c == '\\':
        result.append('\\')
      else:
        result.append(s[i:i + 2])
      i += 2
    else:
      result.append(s[i])
      i += 1
  return ''.join(result)


def load_translations(path) -> tuple[dict[str, str], dict[str, list[str]]]:
  """Parse a .po file and return (translations, plurals) dicts.

  translations: msgid -> msgstr
  plurals: msgid -> [msgstr[0], msgstr[1], ...]
  """
  with path.open(encoding='utf-8') as f:
    lines = f.readlines()

  translations: dict[str, str] = {}
  plurals: dict[str, list[str]] = {}

  # Parser state
  msgid = msgid_plural = msgstr = ""
  msgstr_plurals: dict[int, str] = {}
  field: str | None = None
  plural_idx = 0

  def finish():
    nonlocal msgid, msgid_plural, msgstr, msgstr_plurals, field
    if msgid:  # skip header (empty msgid)
      if msgid_plural:
        max_idx = max(msgstr_plurals.keys()) if msgstr_plurals else 0
        plurals[msgid] = [msgstr_plurals.get(i, '') for i in range(max_idx + 1)]
      else:
        if msgstr:
          translations[msgid] = msgstr
    msgid = msgid_plural = msgstr = ""
    msgstr_plurals = {}
    field = None

  for raw in lines:
    line = raw.strip()

    if not line:
      finish()
      continue

    if line.startswith('#'):
      continue

    if line.startswith('msgid_plural '):
      msgid_plural = _parse_quoted(line[len('msgid_plural '):])
      field = 'msgid_plural'
      continue

    if line.startswith('msgid '):
      msgid = _parse_quoted(line[len('msgid '):])
      field = 'msgid'
      continue

    m = re.match(r'msgstr\[(\d+)]\s+(.*)', line)
    if m:
      plural_idx = int(m.group(1))
      msgstr_plurals[plural_idx] = _parse_quoted(m.group(2))
      field = 'msgstr_plural'
      continue

    if line.startswith('msgstr '):
      msgstr = _parse_quoted(line[len('msgstr '):])
      field = 'msgstr'
      continue

    if line.startswith('"'):
      val = _parse_quoted(line)
      if field == 'msgid':
        msgid += val
      elif field == 'msgid_plural':
        msgid_plural += val
      elif field == 'msgstr':
        msgstr += val
      elif field == 'msgstr_plural':
        msgstr_plurals[plural_idx] += val

  finish()
  return translations, plurals


class Multilang:
  def __init__(self):
    self._params = Params() if Params is not None else None
    self._language: str = "zh-CHT"
    self.languages: dict[str, str] = {}
    self.codes: dict[str, str] = {}
    self._translations: dict[str, str] = {}
    self._plurals: dict[str, list[str]] = {}
    self._plural_selector = PLURAL_SELECTORS.get('en', lambda n: 0)
    self._load_languages()

  @property
  def language(self) -> str:
    return self._language

  def requires_font_fallback(self) -> bool:
    return self._language in FONT_FALLBACK_LANGUAGES

  def setup(self):
    try:
      po_path = TRANSLATIONS_DIR.joinpath(f'app_{self._language}.po')
      self._translations, self._plurals = load_translations(po_path)
      if self._language == "zh-CHT":
        # Keep the reviewed PO translations authoritative. The compatibility
        # table only supplies strings that are not present in the PO file.
        self._translations = {**C4_ZH_CHT_TRANSLATIONS, **self._translations}
      self._plural_selector = PLURAL_SELECTORS.get(self._language, lambda n: 0)
      cloudlog.debug(f"Loaded translations for language: {self._language}")
    except FileNotFoundError:
      cloudlog.error(f"No translation file found for language: {self._language}, using default.")
      self._translations = {}
      self._plurals = {}

  def change_language(self, language_code: str) -> None:
    self._params.put("LanguageSetting", language_code, block=True)
    self._language = language_code
    self.setup()

  def tr(self, text: str) -> str:
    return self._translations.get(text, text) or text

  def trn(self, singular: str, plural: str, n: int) -> str:
    if singular in self._plurals:
      idx = self._plural_selector(n)
      forms = self._plurals[singular]
      if idx < len(forms) and forms[idx]:
        return forms[idx]
    return singular if n == 1 else plural

  def _load_languages(self):
    with LANGUAGES_FILE.open(encoding='utf-8') as f:
      self.languages = json.load(f)
    self.codes = {v: k for k, v in self.languages.items()}

    if self._params is not None:
      lang = str(self._params.get("LanguageSetting")).removeprefix("main_")
      if lang in self.codes:
        self._language = lang


multilang = Multilang()
multilang.setup()

tr, trn = multilang.tr, multilang.trn


def translate_template(text: str, templates: tuple[str, ...]) -> str:
  """Translate text that another process already formatted, by matching it to a template with %1, %2, ..."""
  if (translated := tr(text)) != text:
    return translated
  for template in templates:
    pattern = re.sub(r"%\d", "(.+?)", re.escape(template))
    if match := re.fullmatch(pattern, text):
      if (translated := tr(template)) == template:
        break
      return re.sub(r"%(\d)", lambda m: tr(match[int(m[1])]), translated)
  return text


def translate_offroad_alert(text: str, extra: str = "") -> str:
  # Translate templates before inserting variable values (temperature, speed, etc.).
  return tr(text).replace("%1", translate_template(extra, OFFROAD_EXTRA_TEMPLATES))


# no-op marker for static strings translated later
def tr_noop(s: str) -> str:
  return s


OFFROAD_EXTRA_TEMPLATES = (tr_noop("%1 hour"), tr_noop("%1 hours"))
