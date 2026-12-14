import sys
import os
import types

_otomasyon_dizini = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.path.join(os.path.expanduser("~"), "XG27ACS_Otomasyon")
if _otomasyon_dizini not in sys.path:
    sys.path.insert(0, _otomasyon_dizini)

# Modülün izole test ortamlarında alt modüller ve mock'lar tarafından şeffafça çözülebilmesi
class _ModuleProxy(types.ModuleType):
    def __getattr__(self, name):
        if name in globals():
            return globals()[name]
        raise AttributeError(name)

if __name__ not in sys.modules or not isinstance(sys.modules[__name__], _ModuleProxy):
    sys.modules[__name__] = _ModuleProxy(__name__)
if "xg27acs_servis" not in sys.modules or not isinstance(sys.modules["xg27acs_servis"], _ModuleProxy):
    sys.modules["xg27acs_servis"] = sys.modules[__name__]

import json
import time
import math
import ctypes
from ctypes import wintypes
import threading
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime, timedelta

import requests
from monitorcontrol import get_monitors
import pystray
from PIL import Image, ImageDraw

from ikon_cizici import IkonCiziciMixin, TEMEL_HAVA_IKONLARI, UYGULAMA_DURUM_ROZETLERI, ICO_BOYUTLARI
from onizleme_gui import OnizlemeGuiMixin
import kisayol_yonetici
from kisayol_yonetici import (
    GUID, _ComShellLinkContext, gercek_masaustu_klasoru_bul,
    _com_shell_link_ac, kisayol_bilgisi_oku, kisayol_ikonu_yaz,
    kisayol_olustur_veya_guncelle, ole32, shell32,
    FOLDERID_Desktop, CLSID_ShellLink, IID_IShellLinkW, IID_IPersistFile,
    SHCNE_UPDATEITEM, SHCNE_ASSOCCHANGED, SHCNF_PATHW, SHCNF_FLUSHNOWAIT, SHCNF_IDLIST
)

# ================= HATA KAYDI (LOG) =================
KLASOR = os.path.join(os.path.expanduser("~"), "XG27ACS_Otomasyon")
UYGULAMA_KLASORU = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else KLASOR
IKON_ANA_KLASOR = os.path.join(UYGULAMA_KLASORU, "ikonlar")
IKON_KAYNAK_SVG_KLASOR = os.path.join(IKON_ANA_KLASOR, "kaynak_svg")
IKON_PNG_KLASOR = os.path.join(IKON_ANA_KLASOR, "png_256")
IKON_ICO_KLASOR = os.path.join(IKON_ANA_KLASOR, "ico")

class GuvenliRotatingFileHandler(RotatingFileHandler):
    """
    Windows üzerinde log dosyası başka bir süreç tarafından açık tutulduğunda
    doRollover sırasında oluşan PermissionError / WinError 32 hatalarını yakalar.
    """
    def doRollover(self):
        try:
            super().doRollover()
        except (PermissionError, OSError):
            if self.stream is None:
                try:
                    self.stream = self._open()
                except Exception:
                    pass


LOG_YOLU = os.path.join(KLASOR, "hata_kaydi.log")
_log_isleyici = None


def log_altyapisi_kur():
    """Test ortamı dışındayken dönen log işleyicisini kurar."""
    global _log_isleyici
    if "unittest" in sys.modules or os.environ.get("XG27ACS_TEST_MODE") == "1":
        return
    try:
        os.makedirs(KLASOR, exist_ok=True)
        if _log_isleyici is None:
            _log_isleyici = GuvenliRotatingFileHandler(LOG_YOLU, maxBytes=256 * 1024, backupCount=2, encoding="utf-8")
            _log_isleyici.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
            logging.getLogger().addHandler(_log_isleyici)
            logging.getLogger().setLevel(logging.WARNING)
    except Exception:
        pass


log_altyapisi_kur()

_SON_KAYIT = {}


def kayit(anahtar, mesaj, hata=False, aralik=1800, seviye=None):
    """Aynı log anahtarını en fazla 'aralik' saniyede bir log'a yazar (log şişmesini önler)."""
    if _log_isleyici is None and not ("unittest" in sys.modules or os.environ.get("XG27ACS_TEST_MODE") == "1"):
        log_altyapisi_kur()
    simdi = time.monotonic()
    if simdi - _SON_KAYIT.get(anahtar, -1e9) < aralik:
        return
    _SON_KAYIT[anahtar] = simdi
    if seviye == "error":
        logging.error(mesaj, exc_info=hata)
    elif seviye == "info":
        logging.info(mesaj)
    else:
        logging.warning(mesaj, exc_info=hata)


def _thread_hatasi(args):
    logging.error("Thread hatası", exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


threading.excepthook = _thread_hatasi

# ================= DİL VE ÇEVİRİ ALTYAPISI (TR / EN) =================
from i18n import (
    CEVIRILER, DIL_DESTEGI, VARSAYILAN_DIL, AYARLAR_YOLU, ayarlar_dosya_yolu,
    ayar_oku, ayar_kaydet, ceviri, mod_metni_cevir, profil_adi_cevir, VARSAYILAN_AYARLAR
)

# ================= WINDOWS API =================
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)


def dpi_farkindaligi_ayarla():
    """
    Windows üzerinde yüksek DPI ölçeklemesini (Per-Monitor V2 -> Per-Monitor -> System DPI) ayarlar.
    Hata durumunda sessizce devam eder (çökme üretmez).
    """
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            user32.SetProcessDpiAwarenessContext.argtypes = [wintypes.HANDLE]
            user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
            if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                return True
    except Exception:
        pass

    try:
        # PROCESS_PER_MONITOR_DPI_AWARE = 2
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        if hasattr(shcore, "SetProcessDpiAwareness"):
            shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
            shcore.SetProcessDpiAwareness.restype = ctypes.c_long
            if shcore.SetProcessDpiAwareness(2) == 0:
                return True
    except Exception:
        pass

    try:
        if hasattr(user32, "SetProcessDPIAware"):
            user32.SetProcessDPIAware.restype = wintypes.BOOL
            return bool(user32.SetProcessDPIAware())
    except Exception:
        pass

    return False


dpi_farkindaligi_ayarla()

kernel32.CreateEventW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.SetEvent.argtypes = (wintypes.HANDLE,)
kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
kernel32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetDesktopWindow.restype = wintypes.HWND
user32.GetShellWindow.restype = wintypes.HWND
user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
user32.GetSystemMetrics.restype = ctypes.c_int
user32.MessageBoxW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
user32.MessageBoxW.restype = ctypes.c_int
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = (WNDENUMPROC, wintypes.LPARAM)
user32.EnumWindows.restype = wintypes.BOOL
user32.EnumDesktopWindows.argtypes = (wintypes.HANDLE, WNDENUMPROC, wintypes.LPARAM)
user32.EnumDesktopWindows.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetClassNameW.restype = ctypes.c_int
user32.IsWindow.argtypes = (wintypes.HWND,)
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.IsIconic.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.GetWindowLongW.restype = ctypes.c_long

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
DWMWA_CLOAKED = 14
_KABUK_PENCERE_SINIFLARI = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow", "Windows.UI.Core.CoreWindow",
}

try:
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    dwmapi.DwmGetWindowAttribute.argtypes = (
        wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
    )
    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
except Exception:
    dwmapi = None
user32.OpenWindowStationW.argtypes = (wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD)
user32.OpenWindowStationW.restype = wintypes.HANDLE
user32.CloseWindowStation.argtypes = (wintypes.HANDLE,)
user32.CloseWindowStation.restype = wintypes.BOOL
user32.OpenDesktopW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
user32.OpenDesktopW.restype = wintypes.HANDLE
user32.CloseDesktop.argtypes = (wintypes.HANDLE,)
user32.CloseDesktop.restype = wintypes.BOOL

class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]

try:
    user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    user32.GetMonitorInfoW.argtypes = (wintypes.HANDLE, ctypes.POINTER(MONITORINFO))
    user32.GetMonitorInfoW.restype = wintypes.BOOL
except Exception:
    pass

def _handle_guvenli_kapat(h):
    if h:
        try:
            kernel32.CloseHandle(h)
        except Exception:
            pass
    return None

def aktif_tepsi_penceresi_var_mi():
    """
    Sistem tepsisinde XG27ACS servisine ait aktif ve geçerli bir pencerenin
    bulunup bulunmadığını doğrular. pystray pencere sınıfı adı
    'XG27ACS...SystemTrayIcon' kalıbındadır.
    """
    bulunan = []

    def _pencere_filtrele(hwnd, _lparam):
        buf = ctypes.create_unicode_buffer(256)
        if user32.GetClassNameW(hwnd, buf, 256) > 0:
            cls_adi = buf.value
            if cls_adi.startswith("XG27ACS") and cls_adi.endswith("SystemTrayIcon") and user32.IsWindow(hwnd):
                bulunan.append(hwnd)
                return False  # Pencere bulundu, aramayı durdur
        return True

    cb_func = WNDENUMPROC(_pencere_filtrele)

    # 1. Mevcut masaüstünde ara (normal kullanıcı ortamı: WinSta0\Default)
    try:
        user32.EnumWindows(cb_func, 0)
    except Exception:
        pass

    if bulunan:
        return True

    # 2. Eğer mevcut masaüstü izole/farklı ise (ör. sandbox/oturum geçişi), WinSta0\Default üzerinde kontrol et
    h_winsta = None
    h_desk = None
    try:
        h_winsta = user32.OpenWindowStationW("WinSta0", False, 0x037F)
        if h_winsta:
            h_desk = user32.OpenDesktopW("Default", 0, False, 0x01FF)
            if h_desk:
                user32.EnumDesktopWindows(h_desk, cb_func, 0)
    except Exception:
        pass
    finally:
        if h_desk:
            try:
                user32.CloseDesktop(h_desk)
            except Exception:
                pass
        if h_winsta:
            try:
                user32.CloseWindowStation(h_winsta)
            except Exception:
                pass

    return len(bulunan) > 0

MUTEX_ADI_GLOBAL = r"Global\XG27ACS_Akilli_Parlaklik_Mutex"
EVENT_ADI_GLOBAL = r"Global\XG27ACS_Akilli_Parlaklik_RefreshEvent"
MUTEX_ADI_LOCAL = r"Local\XG27ACS_Akilli_Parlaklik_Mutex"
EVENT_ADI_LOCAL = r"Local\XG27ACS_Akilli_Parlaklik_RefreshEvent"

MUTEX_ADI = MUTEX_ADI_GLOBAL
EVENT_ADI = EVENT_ADI_GLOBAL

mutex_handle = None
refresh_event_handle = None


def tek_ornek_denetimi():
    """
    Sisteme ait Global Mutex ve Event nesnelerini denetler.
    Global alanda ERROR_ACCESS_DENIED (5) alınırsa Local ad alanına geri döner (fallback).
    İkinci kopya veya hata durumunda sys.exit() ile sonlanır.
    """
    global mutex_handle, refresh_event_handle, MUTEX_ADI, EVENT_ADI

    refresh_event_handle = kernel32.CreateEventW(None, False, False, EVENT_ADI)
    event_hata = 0 if refresh_event_handle else ctypes.get_last_error()
    ctypes.set_last_error(0)
    mutex_handle = kernel32.CreateMutexW(None, False, MUTEX_ADI)
    mutex_hata = ctypes.get_last_error()

    # Global ad alanında yetki hatası (ERROR_ACCESS_DENIED = 5) durumunda Local ad alanına geç
    if (not mutex_handle and mutex_hata == 5) or (not refresh_event_handle and event_hata == 5):
        if mutex_handle:
            mutex_handle = _handle_guvenli_kapat(mutex_handle)
        if refresh_event_handle:
            refresh_event_handle = _handle_guvenli_kapat(refresh_event_handle)

        MUTEX_ADI = MUTEX_ADI_LOCAL
        EVENT_ADI = EVENT_ADI_LOCAL

        refresh_event_handle = kernel32.CreateEventW(None, False, False, EVENT_ADI)
        event_hata = 0 if refresh_event_handle else ctypes.get_last_error()
        ctypes.set_last_error(0)
        mutex_handle = kernel32.CreateMutexW(None, False, MUTEX_ADI)
        mutex_hata = ctypes.get_last_error()

    _baslangic_dil = ayar_oku(ayarlar_dosya_yolu()).get("dil", VARSAYILAN_DIL)

    if not mutex_handle:
        kayit("mutex", f"Tek örnek mutex'i oluşturulamadı (Windows hata kodu: {mutex_hata}); uygulama kapatılıyor.", aralik=0)
        refresh_event_handle = _handle_guvenli_kapat(refresh_event_handle)
        mesaj = ceviri("msg_tek_ornek_hata", dil=_baslangic_dil, hata=mutex_hata)
        user32.MessageBoxW(None, mesaj, ceviri("msg_baslik_ana", dil=_baslangic_dil), 0x00000010 | 0x00010000)
        sys.exit(1)

    if mutex_hata == 183:  # ERROR_ALREADY_EXISTS
        tepsi_aktif = aktif_tepsi_penceresi_var_mi()
        if tepsi_aktif:
            yenilendi = bool(refresh_event_handle) and bool(kernel32.SetEvent(refresh_event_handle))
            mutex_handle = _handle_guvenli_kapat(mutex_handle)
            refresh_event_handle = _handle_guvenli_kapat(refresh_event_handle)
            if yenilendi:
                mesaj = ceviri("msg_zaten_calisiyor_yenilendi", dil=_baslangic_dil)
            else:
                mesaj = ceviri("msg_zaten_calisiyor_iletilemedi", dil=_baslangic_dil)
            user32.MessageBoxW(None, mesaj, ceviri("msg_baslik_ana", dil=_baslangic_dil), 0x00000040 | 0x00010000)
            sys.exit(0)
        else:
            kayit("tek_ornek", "Tek örnek mutex mevcut fakat masaüstünde aktif tepsi arayüz penceresi bulunamadı.", hata=True, aralik=0)
            mutex_handle = _handle_guvenli_kapat(mutex_handle)
            refresh_event_handle = _handle_guvenli_kapat(refresh_event_handle)
            mesaj = ceviri("msg_zombi_mutex", dil=_baslangic_dil)
            user32.MessageBoxW(None, mesaj, ceviri("msg_baslik_uyari", dil=_baslangic_dil), 0x00000030 | 0x00010000)
            sys.exit(1)

    if not refresh_event_handle:
        kayit("event", f"Yenileme olayı oluşturulamadı (Windows hata kodu: {event_hata}); dış yenileme devre dışı.", aralik=0)

# ================= AYARLAR (DONANIM VE SERVİS) =================
MONITOR_INDEX = 0
MANUEL_KORUMA_DAKIKA = 45
OSD_KONTROL_SN = 60            # Fiziksel OSD müdahalesi kontrol aralığı (saniye)
GECIS_SURESI = 2.0             # Otomatik geçişlerin en uzun süresi (saniye)
API_ONBELLEK_SN = 600          # Hava verisi 10 dk boyunca yeniden çekilmez
ESKI_VERI_SINIRI_SN = 3 * 3600 # İnternet kopunca eski veri en fazla 3 saat kullanılır

try:
    from hesap import (
        LATITUDE, LONGITUDE, _VARSAYILAN_ACIK_ISINIM,
        VARSAYILAN_DOGUM, VARSAYILAN_BATIM, OFFLINE_PARLAKLIK,
        KISA_DALGA_ALT_ESIK, KISA_DALGA_TAM_ESIK, DIREKT_ISINIM_ALT_ESIK, DIREKT_ISINIM_TAM_ESIK,
        OYUN_BONUSU_GUNDUZ, OYUN_BONUSU_GECE, DERS_BONUSU_GUNDUZ, DERS_BONUSU_GECE,
        PROFILLER, PROFIL_DEGERLERI, HavaVerisi, sinirla, dogrusal, gunluk_egri,
        parlaklik_hesapla, noaa_gunes_saatleri, hava_durumu_anahtari, zaman_profili_ayikla
    )
except ImportError:
    # Güvenli geri dönüş: hesap.py eski sürüm veya eksikse program çökmez
    LATITUDE = 41.0082
    LONGITUDE = 28.9784
    _VARSAYILAN_ACIK_ISINIM = (600.0, 400.0)
    VARSAYILAN_DOGUM = 7.0
    VARSAYILAN_BATIM = 19.5
    OFFLINE_PARLAKLIK = 68
    KISA_DALGA_ALT_ESIK = 280.0
    KISA_DALGA_TAM_ESIK = 520.0
    DIREKT_ISINIM_ALT_ESIK = 160.0
    DIREKT_ISINIM_TAM_ESIK = 360.0
    OYUN_BONUSU_GUNDUZ = 12
    OYUN_BONUSU_GECE = 8
    DERS_BONUSU_GUNDUZ = 5
    DERS_BONUSU_GECE = 3
    from hesap import (
        PROFILLER, PROFIL_DEGERLERI, HavaVerisi, sinirla, dogrusal, gunluk_egri,
        parlaklik_hesapla, noaa_gunes_saatleri
    )
    def hava_durumu_anahtari(w_code=0, bulut=0, yagis=0.0, sicaklik=None):
        kod, bulut_d, yagis_d = int(w_code or 0), float(bulut or 0), float(yagis or 0.0)
        if (kod in (96, 99)) or (kod == 95 and yagis_d >= 0.5):
            return 'hava_firtinali'
        yagmur_kodlari = (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82)
        if kod in (71, 73, 75, 77, 85, 86):
            return 'hava_kar_yagisli'
        if yagis_d > 0 and kod not in yagmur_kodlari and kod != 95 and sicaklik is not None and float(sicaklik) <= 0.0:
            return 'hava_kar_yagisli'
        if kod in yagmur_kodlari or (kod == 95 and yagis_d < 0.5) or yagis_d > 0:
            return 'hava_yagmurlu'
        if kod in (45, 48):
            return 'hava_sisli'
        if bulut_d >= 60:
            return 'hava_bulutlu'
        if kod == 3:
            return 'hava_parcali_bulutlu' if bulut_d < 20 else 'hava_bulutlu'
        if bulut_d >= 20 or kod == 2:
            return 'hava_parcali_bulutlu'
        return 'hava_acik'
    _YEDEK_PROFIL_HARITASI = {
        'Sabah': 'mod_sabah', 'Gündüz': 'mod_gunduz', 'Öğleden Sonra': 'mod_ogleden_sonra',
        'Akşamüstü': 'mod_aksamustu', 'Gece Modu': 'mod_gece_modu', 'Gece Geçişi': 'mod_gece_gecisi',
        'Derin Gece': 'mod_derin_gece', 'Odaya Güneş Vuruyor': 'mod_gunes_vuruyor',
    }
    def zaman_profili_ayikla(mod_str, online=True):
        metin = str(mod_str or '')
        dev_onek = 'DEV:' if metin.startswith('DEV:') else ''
        saf = metin[4:] if dev_onek else metin
        if not online or saf == 'İnternet Yok (Sınırlı Mod)':
            return dev_onek, 'profil_sinirli_mod'
        for ek in (' (Fırtınalı)', ' (Kar Yağışlı)', ' (Yağışlı)', ' (Sisli)', ' (Bulutlu)'):
            if saf.endswith(ek):
                saf = saf[:-len(ek)]
                break
        return dev_onek, _YEDEK_PROFIL_HARITASI.get(saf, saf)

try:
    from oyun_adi import OyunAdiCozucu, oyun_adi_coz, BILINEN_OYUN_ADLARI
except ImportError:
    BILINEN_OYUN_ADLARI = {}
    def oyun_adi_coz(*_args, **_kwargs):
        return None
    class OyunAdiCozucu:
        def oturum_coz(self, *_args, **_kwargs):
            return None
        def oturum_temizle(self):
            pass
# ===============================================================

VK_XBUTTON1 = 0x05  # Mouse4 (Geri)
VK_XBUTTON2 = 0x06  # Mouse5 (İleri)
VK_CONTROL = 0x11   # Ctrl
VK_MENU = 0x12      # Alt
VK_UP = 0x26        # Yukarı Ok
VK_DOWN = 0x28      # Aşağı Ok

OYUN_DISI = {
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe",
    "vlc.exe", "potplayermini64.exe", "potplayermini.exe", "mpc-hc64.exe", "mpc-hc.exe",
    "explorer.exe", "applicationframehost.exe",
    "powerpnt.exe", "teams.exe", "ms-teams.exe", "zoom.exe", "discord.exe", "wmplayer.exe",
    "epicpen.exe",
    # Ekran görüntüsü araçları ve Windows kabuk bileşenleri tam ekran bindirme açabilir; oyun değildir
    "snippingtool.exe", "screenclippinghost.exe", "screensketch.exe",
    "shellexperiencehost.exe", "searchhost.exe", "startmenuexperiencehost.exe",
    "textinputhost.exe", "lockapp.exe", "taskmgr.exe",
    # Tam ekran / kenarlıksız büyütülmüş açılabilen masaüstü uygulamaları (yapay zekâ, geliştirme, iletişim, ofis)
    "claude.exe", "chatgpt.exe", "code.exe", "cursor.exe", "windsurf.exe",
    "slack.exe", "spotify.exe", "notion.exe", "obsidian.exe",
    "whatsapp.exe", "telegram.exe", "signal.exe",
    "winword.exe", "excel.exe", "onenote.exe", "outlook.exe", "olk.exe",
}

# Chromium/Electron tabanlı uygulama pencere sınıfları (Claude, VS Code, Slack, Spotify vb.).
# Bu sınıftaki pencereler tam ekran olsa bile oyun sayılmaz (beyaz listedeki oyunlar hariç).
_OYUN_DISI_PENCERE_SINIF_ONEKLERI = ("Chrome_WidgetWin_",)

OYUN_ONAY_TARAMA = 2  # Yeni oyun adayı bu kadar ardışık taramada görülmeden oyun sayılmaz


user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int

user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int


def pencere_basligi(hwnd):
    """Pencerenin başlığını (title) Unicode olarak döndürür."""
    if not hwnd:
        return ""
    try:
        uzunluk = user32.GetWindowTextLengthW(hwnd)
        if uzunluk <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(uzunluk + 2)
        if user32.GetWindowTextW(hwnd, buf, uzunluk + 2) > 0:
            return buf.value
    except Exception:
        pass
    return ""


_PENCERE_EXE_ONBELLEK = {}


def pencere_exe_adi(hwnd, pid=None):
    """Pencerenin ait olduğu exe adı. pid önceden biliniyorsa doğrudan kullanılır ve önbelleklenir."""
    if pid is None:
        dw_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(dw_pid))
        pid_val = dw_pid.value
    else:
        try:
            pid_val = int(pid)
        except (ValueError, TypeError):
            return ""

    if not pid_val or pid_val <= 0:
        return ""

    op_fn = kernel32.OpenProcess
    q_fn = kernel32.QueryFullProcessImageNameW
    mock_mu = (
        hasattr(op_fn, "mock_calls")
        or hasattr(q_fn, "mock_calls")
        or type(op_fn).__name__ in ("Mock", "MagicMock")
        or type(q_fn).__name__ in ("Mock", "MagicMock")
    )
    anahtar = (int(hwnd or 0), pid_val)
    if not mock_mu and anahtar in _PENCERE_EXE_ONBELLEK:
        return _PENCERE_EXE_ONBELLEK[anahtar]

    h = op_fn(0x1000, False, pid_val)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        boyut = wintypes.DWORD(520)
        if q_fn(h, 0, buf, ctypes.byref(boyut)):
            exe_ad = os.path.basename(buf.value).lower()
            if not mock_mu and exe_ad:
                if len(_PENCERE_EXE_ONBELLEK) >= 64:
                    _PENCERE_EXE_ONBELLEK.clear()
                _PENCERE_EXE_ONBELLEK[anahtar] = exe_ad
            return exe_ad
    finally:
        kernel32.CloseHandle(h)
    return ""


def pencere_sinifi(hwnd):
    """Pencerenin Win32 sınıf adını döndürür; okunamazsa boş string döner."""
    if not hwnd:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(256)
        if user32.GetClassNameW(hwnd, buf, 256) > 0:
            return buf.value
    except Exception:
        pass
    return ""


def oyun_disi_pencere_sinifi_mi(sinif):
    """Pencere sınıfı Chromium/Electron gibi oyun olmayan bir uygulama çerçevesine mi ait?"""
    if not sinif:
        return False
    s = str(sinif)
    return any(s.startswith(onek) for onek in _OYUN_DISI_PENCERE_SINIF_ONEKLERI)


def surec_oyun_disi_pencereye_sahip_mi(pid, beklenen_exe):
    """
    Verilen PID'ye ait görünür bir üst düzey pencere Chromium/Electron sınıfındaysa True döner.
    PID yeniden kullanımına karşı pencerenin süreç adı beklenen_exe ile eşleşmelidir.
    """
    hedef_exe = os.path.basename(str(beklenen_exe or "").strip()).lower()
    if not pid or not isinstance(pid, int) or pid <= 0 or not hedef_exe:
        return False
    bulundu = [False]

    def _tara(hwnd, _lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            p = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
            if p.value != pid:
                return True
            if not oyun_disi_pencere_sinifi_mi(pencere_sinifi(hwnd)):
                return True
            if pencere_exe_adi(hwnd, pid=pid) != hedef_exe:
                return True
            bulundu[0] = True
            return False
        except Exception:
            return True

    try:
        user32.EnumWindows(WNDENUMPROC(_tara), 0)
    except Exception:
        pass
    return bulundu[0]


def surec_calisiyor_mu(pid, beklenen_exe=None):
    """
    Verilen PID'ye sahip sürecin Windows üzerinde hâlâ çalışıp çalışmadığını doğrular.
    SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION ile süreç tanıtıcısını açar,
    WaitForSingleObject ile sinyallenip sinyallenmediğini (WAIT_TIMEOUT == 0x102) ve
    PID yeniden tahsisine karşı beklenen_exe adını kesin olarak kontrol eder.
    """
    if not pid or not isinstance(pid, int) or pid <= 0:
        return False
    h = kernel32.OpenProcess(0x00101000, False, pid)  # SYNCHRONIZE (0x100000) | PROCESS_QUERY_LIMITED_INFORMATION (0x1000)
    if not h:
        return False
    try:
        res = kernel32.WaitForSingleObject(h, 0)
        # Yalnızca WAIT_TIMEOUT (0x102 = 258) sürecin hala aktif çalıştığını belirtir.
        # WAIT_OBJECT_0 (0), WAIT_FAILED (0xFFFFFFFF) veya diğer durumlar sürecin aktif olmadığını gösterir.
        if res != 0x102:
            return False

        if beklenen_exe:
            buf = ctypes.create_unicode_buffer(520)
            boyut = wintypes.DWORD(520)
            if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(boyut)):
                return False
            mevcut_exe = os.path.basename(buf.value).strip().lower()
            if mevcut_exe != str(beklenen_exe).strip().lower():
                return False
        return True
    except Exception:
        return False
    finally:
        kernel32.CloseHandle(h)

INVALID_HANDLE_VALUE = -1

kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE

kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
kernel32.Process32FirstW.restype = wintypes.BOOL

kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
kernel32.Process32NextW.restype = wintypes.BOOL

class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ('dwSize', wintypes.DWORD),
        ('cntUsage', wintypes.DWORD),
        ('th32ProcessID', wintypes.DWORD),
        ('th32DefaultHeapID', ctypes.c_void_p),
        ('th32ModuleID', wintypes.DWORD),
        ('cntThreads', wintypes.DWORD),
        ('th32ParentProcessID', wintypes.DWORD),
        ('pcPriClassBase', ctypes.c_long),
        ('dwFlags', wintypes.DWORD),
        ('szExeFile', wintypes.WCHAR * 260)
    ]

def surec_bul(hedef_exe):
    """
    Sistemde hedef_exe adında çalışan bir süreç olup olmadığını kontrol eder.
    Bulursa ilk eşleşen sürecin PID değerini döndürür; aksi halde None döner.
    64-bit HANDLE uyumlu ve Unicode Win32 API ile güvenli tarama yapar.
    """
    if not hedef_exe:
        return None
    hedef = str(hedef_exe).strip().lower()
    try:
        h_snap = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
        # 64-bit'te INVALID_HANDLE_VALUE -1 veya 0xFFFFFFFFFFFFFFFF olabilir
        if not h_snap or h_snap == INVALID_HANDLE_VALUE or h_snap == 0xFFFFFFFFFFFFFFFF:
            return None
        try:
            pe = PROCESSENTRY32W()
            pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            if kernel32.Process32FirstW(h_snap, ctypes.byref(pe)):
                while True:
                    exe = str(pe.szExeFile).strip().lower()
                    if exe == hedef:
                        return int(pe.th32ProcessID)
                    if not kernel32.Process32NextW(h_snap, ctypes.byref(pe)):
                        break
        finally:
            kernel32.CloseHandle(h_snap)
    except Exception:
        pass
    return None



class ParlaklikOtomasyonu(IkonCiziciMixin, OnizlemeGuiMixin):
    """
    XG27ACS Akıllı Parlaklık Ana Otomasyon Servisi.
    Görsel çizimler IkonCiziciMixin, Tkinter önizleme paneli OnizlemeGuiMixin
    üzerinden sağlanır.
    """

    def _dt_now(self):
        """Mevcut modülün datetime nesnesini çözer (test mock'ları ile tam uyumlu)."""
        dt = globals().get("datetime", datetime)
        return dt.now()

    def __init__(self):
        self.calisiyor = True
        self.son_ayarlanan = None
        self.aktif_monitor = None
        self._aktif_monitor_zamani = 0.0
        self._aktif_monitor_func_id = None
        self.manuel_bitis_zamani = None
        self.secili_profil_adi = None
        self.secili_profil_degeri = None
        self.hemen_kontrol_et = threading.Event()
        self.gecis_iptal = threading.Event()
        self.monitor_kilit = threading.RLock()
        self.gecis_kilit = threading.RLock()
        self.gecis_id = 0
        self.osd_baz_degeri = None

        self.son_api_zamani = None
        self.son_api_basarisiz = None
        self.api_verisi = None
        self.api_isinim = None
        self.yenile_iste = False

        # Geliştirici (Dev) Simülasyon Değişkenleri
        self.dev_zorla_ikon = None     # Örn: "gece_firtina"
        self.dev_sim_saat = None       # Örn: 15.5 (15:30)
        self.dev_sim_hava = None       # Örn: (online, bulut, yagis, sicaklik, w_code, etiket)

        self.oyun_acik_mi = False
        self.aktif_oyun_pid = None
        self.aktif_oyun_exe = None
        self._oyun_kilit = threading.RLock()
        self.aktif_oyun_adi = None
        self._oyun_adi_anahtari = None
        self.aktif_oyun_on_planda = False

        self.ders_acik_mi = False
        self.aktif_ders_pid = None
        self.aktif_ders_exe = None
        self.aktif_ders_on_planda = False
        self.aktif_ders_detay = None
        self.aktif_ders_hwnd = None

        self.son_baz_hedef = None         # Oyun bonusu öncesi temel otomatik hedef
        self.son_bonus_miktari = None     # Hesaplanmış oyun/ders bonusu
        self.son_bonuslu_hedef = None     # Bonus eklendikten sonraki hedef
        self.son_okunan_parlaklik = None  # Monitörden en son okunan fiziksel parlaklık
        self.kritik_hata = False
        self.mevcut_ikon_tipi = None
        self.mevcut_durum_rozeti = None
        self.mevcut_ikon_anahtari = None
        self.ikon_klasoru = IKON_ANA_KLASOR
        self.masaustu_klasoru = None
        self.masaustu_kisayol_etkin = True
        self.son_kisayol_ikon_yolu = None
        self.ikon = None
        self.ayarlar_yolu = ayarlar_dosya_yolu()
        if self.ayarlar_yolu and not os.path.isfile(self.ayarlar_yolu):
            ayar_kaydet(VARSAYILAN_AYARLAR, dosya_yolu=self.ayarlar_yolu)
        self.ayarlar = ayar_oku(self.ayarlar_yolu)
        self.dil = self.ayarlar.get("dil", VARSAYILAN_DIL)
        self.oyun_beyaz_liste = self.ayarlar.get("oyun_beyaz_liste", [])
        self.oyun_adlari_kullanici = (
            self.ayarlar.get("oyun_adlari") if isinstance(self.ayarlar.get("oyun_adlari"), dict) else {}
        )
        self._oyun_adi_cozucu = OyunAdiCozucu()
        self._son_hesaplanan_hava_imzasi = None
        self.oyun_disi_ek = {str(x).strip().lower() for x in self.ayarlar.get("oyun_disi_ek", [])}
        self.son_algilama = None          # (tur, ad, zaman) son oyun/ders algılaması
        self._oyun_aday = None
        self._oyun_aday_sayac = 0
        self.parlaklik_ofseti = int(self.ayarlar.get("parlaklik_ofseti", 0))
        self.oyun_bonusu_gunduz = int(self.ayarlar.get("oyun_bonusu_gunduz", OYUN_BONUSU_GUNDUZ))
        self.oyun_bonusu_gece = int(self.ayarlar.get("oyun_bonusu_gece", OYUN_BONUSU_GECE))
        self.ders_bonusu_gunduz = int(self.ayarlar.get("ders_bonusu_gunduz", DERS_BONUSU_GUNDUZ))
        self.ders_bonusu_gece = int(self.ayarlar.get("ders_bonusu_gece", DERS_BONUSU_GECE))
        self.ders_beyaz_liste = [str(b).strip().lower() for b in self.ayarlar.get("ders_beyaz_liste", ["epicpen.exe", "acrobat.exe", "acrord32.exe", "sumatrapdf.exe", "foxitpdfreader.exe", "pdfxedit.exe"])]
        self.ders_tarayici_listesi = [str(t).strip().lower() for t in self.ayarlar.get("ders_tarayici_listesi", ["msedge.exe", "chrome.exe", "brave.exe", "firefox.exe"])]
        self.ders_overlay_listesi = [str(o).strip().lower() for o in self.ayarlar.get("ders_overlay_listesi", ["epicpen.exe"])]
        self._son_overlay_taramasi = 0.0
        self.gecis_suresi = float(self.ayarlar.get("gecis_suresi", 2.0))
        self.kisayol_etkin = bool(self.ayarlar.get("kisayol_etkin", False))
        self._bosta_uyku = 0.120
        koordinatlar = self.ayarlar.get("koordinatlar", {})
        self.enlem = float(koordinatlar.get("enlem", LATITUDE))
        self.boylam = float(koordinatlar.get("boylam", LONGITUDE))
        self._baslangic_oyun_durumunu_yukle()
        self._gecici_onizleme_aktif = False
        self._gecici_onizleme_anahtari = None
        self._onizleme_penceresi = None
        self._onizleme_kilit = threading.Lock()
        self._onizleme_kapat_event = threading.Event()
        self._tepsi_hazir = None
        self._ilk_tepsi_cizildi = True

    def aktif_saat_ondalik(self):
        if self.dev_sim_saat is not None:
            return self.dev_sim_saat
        simdi = datetime.now()
        return simdi.hour + simdi.minute / 60.0 + simdi.second / 3600.0

    # ---------------- OYUN ALGILAMA VE SÜREKLİLİK ----------------
    @staticmethod
    def _pencere_cloaked_mi(hwnd):
        """DWM tarafından gizlenmiş (cloaked) arka plan UWP/sistem penceresi olup olmadığını döner."""
        if not hwnd or dwmapi is None:
            return False
        try:
            cloaked = ctypes.c_int(0)
            if dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0:
                return cloaked.value != 0
        except Exception:
            pass
        return False

    @staticmethod
    def _pencere_dikdortgeni(hwnd):
        """Pencerenin ekran dikdörtgenini (left, top, right, bottom) döndürür; geçersizse None döner."""
        if not hwnd:
            return None
        try:
            rect = wintypes.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                if (rect.right - rect.left) > 0 and (rect.bottom - rect.top) > 0:
                    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        except Exception:
            pass
        return None

    @staticmethod
    def _dikdortgen_gorunur_orani_yeterli_mi(hedef_rect, ust_dikdortgenler, en_az_acik_nokta=4):
        """
        Hedef pencerenin iç 4x4 (16) örnek noktasından en az `en_az_acik_nokta` tanesinin
        Z-sırasında üstündeki opak pencereler tarafından kapatılmadığını (ekranda görünür olduğunu) doğrular.
        Ekran ikiye bölündüğünde (solda PDF, sağda başka pencere) PDF penceresi görünür kabul edilir;
        tam ekran/büyütülmüş bir pencere PDF'nin üstünü kapattığında ise False döner.
        """
        if not hedef_rect:
            return False
        sol, ust, sag, alt = hedef_rect
        genislik = sag - sol
        yukseklik = alt - ust
        if genislik < 80 or yukseklik < 80:
            return False
        if not ust_dikdortgenler:
            return True
        acik_nokta = 0
        for fx in (0.2, 0.4, 0.6, 0.8):
            px = sol + int(genislik * fx)
            for fy in (0.2, 0.4, 0.6, 0.8):
                py = ust + int(yukseklik * fy)
                kapali = False
                for u_sol, u_ust, u_sag, u_alt in ust_dikdortgenler:
                    if u_sol <= px < u_sag and u_ust <= py < u_alt:
                        kapali = True
                        break
                if not kapali:
                    acik_nokta += 1
                    if acik_nokta >= en_az_acik_nokta:
                        return True
        return False

    def _pencere_ders_bilgisi(self, hwnd):
        """Verilen pencerenin (hwnd) ders/okuma uygulaması veya açık PDF olup olmadığını kontrol eder."""
        if not hwnd or hwnd == user32.GetDesktopWindow() or hwnd == user32.GetShellWindow():
            return None

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return None

        exe = pencere_exe_adi(hwnd, pid=pid.value)
        if not exe:
            return None

        # 1. Doğrudan beyaz listedeki ders uygulamaları
        beyaz = getattr(self, "ders_beyaz_liste", [])
        if any(str(b).strip().lower() == exe for b in beyaz):
            detay = "Epic Pen" if "epicpen" in exe else exe
            return pid.value, exe, detay

        # 2. Tarayıcı penceresinde açık PDF dokümanı kontrolü
        tarayicilar = getattr(self, "ders_tarayici_listesi", [])
        if any(str(t).strip().lower() == exe for t in tarayicilar):
            baslik = pencere_basligi(hwnd)
            if baslik and ".pdf" in baslik.lower():
                return pid.value, exe, f"{exe} (.pdf)"
        return None

    def on_plandaki_ders(self):
        """
        Ön plandaki pencerenin ders/okuma uygulaması olup olmadığını kontrol eder.
        Ders ise (pid, exe, detay) döner; değilse None döner.
        Senaryolar:
        1. Doğrudan ders/okuma beyaz listesi: epicpen.exe, acrobat.exe, sumatrapdf.exe vb.
        2. Tarayıcı penceresinde açık PDF dokümanı: msedge.exe, chrome.exe vb. başlığında '.pdf' geçmesi.
        """
        try:
            hwnd = user32.GetForegroundWindow()
            bilgi = self._pencere_ders_bilgisi(hwnd)
            if bilgi is not None:
                self.aktif_ders_hwnd = hwnd
                return bilgi
        except Exception:
            kayit("ders_kontrol", "Ön plan ders/okuma algılama hatası", hata=True)
        return None

    def _pencere_opak_engel_mi(self, hwnd):
        """Z-sırasında alttaki pencereleri örten görünür, küçültülmemiş normal uygulama penceresi mi?"""
        try:
            if not hwnd or hwnd == user32.GetDesktopWindow() or hwnd == user32.GetShellWindow():
                return False
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return False
            if self._pencere_cloaked_mi(hwnd):
                return False
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if ex & (WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE):
                return False
            buf = ctypes.create_unicode_buffer(128)
            if user32.GetClassNameW(hwnd, buf, 128) > 0 and buf.value in _KABUK_PENCERE_SINIFLARI:
                return False
            return True
        except Exception:
            return False

    def ekranda_gorunen_ders_penceresi(self, sadece_mevcut=False):
        """
        Ekran ikiye bölündüğünde (örn. solda PDF, sağda başka bir uygulama) kullanıcı sağ pencereye
        tıklasa bile ekranda görünür kalmaya devam eden PDF/ders penceresini tespit eder.
        Pencere kapatıldığında, simge durumuna küçültüldüğünde, PDF sekmesinden çıkıldığında veya
        büyütülmüş/tam ekran başka bir pencerenin altında kaldığında None döner.
        """
        try:
            hedef_hwnd = getattr(self, "aktif_ders_hwnd", None)
            if hedef_hwnd:
                if (user32.IsWindow(hedef_hwnd)
                        and user32.IsWindowVisible(hedef_hwnd)
                        and not user32.IsIconic(hedef_hwnd)
                        and not self._pencere_cloaked_mi(hedef_hwnd)):
                    bilgi = self._pencere_ders_bilgisi(hedef_hwnd)
                    hedef_rect = self._pencere_dikdortgeni(hedef_hwnd) if bilgi is not None else None
                    if bilgi is not None and hedef_rect is not None:
                        ust_dikdortgenler = []
                        hedef_bulundu = [False]

                        def _ust_topla(hwnd, _lparam):
                            if hwnd == hedef_hwnd:
                                hedef_bulundu[0] = True
                                return False
                            if self._pencere_opak_engel_mi(hwnd):
                                r = self._pencere_dikdortgeni(hwnd)
                                if r is not None and (r[2] - r[0]) >= 80 and (r[3] - r[1]) >= 80:
                                    ust_dikdortgenler.append(r)
                            return True

                        try:
                            user32.EnumWindows(WNDENUMPROC(_ust_topla), 0)
                        except Exception:
                            pass

                        if not hedef_bulundu[0]:
                            ust_dikdortgenler = []
                            fg_hwnd = user32.GetForegroundWindow()
                            if fg_hwnd and fg_hwnd != hedef_hwnd:
                                fg_rect = self._pencere_dikdortgeni(fg_hwnd)
                                if fg_rect is not None and (fg_rect[2] - fg_rect[0]) >= 80 and (fg_rect[3] - fg_rect[1]) >= 80:
                                    ust_dikdortgenler.append(fg_rect)

                        if self._dikdortgen_gorunur_orani_yeterli_mi(hedef_rect, ust_dikdortgenler):
                            return bilgi
                self.aktif_ders_hwnd = None
                if sadece_mevcut:
                    return None

            if sadece_mevcut:
                return None

            ust_dikdortgenler = []
            bulunan = [None]

            def _z_sirasi_tara(hwnd, _lparam):
                if not self._pencere_opak_engel_mi(hwnd):
                    return True
                r = self._pencere_dikdortgeni(hwnd)
                if r is None or (r[2] - r[0]) < 80 or (r[3] - r[1]) < 80:
                    return True
                if self._dikdortgen_gorunur_orani_yeterli_mi(r, ust_dikdortgenler):
                    bilgi = self._pencere_ders_bilgisi(hwnd)
                    if bilgi is not None:
                        self.aktif_ders_hwnd = hwnd
                        bulunan[0] = bilgi
                        return False
                ust_dikdortgenler.append(r)
                return True

            user32.EnumWindows(WNDENUMPROC(_z_sirasi_tara), 0)
            return bulunan[0]
        except Exception:
            kayit("ders_gorunur", "Görünür ders penceresi kontrol hatası", hata=True)
            return None

    def calisan_overlay_ders_araci(self):
        """
        Ekranda yüzen ve kullanıcı başka pencerede çalışsa dahi varlığını koruyan
        ekran üstü çizim/not araçlarını (örn. Epic Pen) veya ekran bölündüğünde (split-screen)
        ekranda görünür kalmaya devam eden PDF/ders penceresini tespit eder.
        Önce mevcut PID/pencere canlılığını doğrular; yoksa 12s TTL ile süreci tarar.
        Bulunursa (pid, exe, detay) döner; aksi halde None döner.
        """
        overlay_listesi = getattr(self, "ders_overlay_listesi", ["epicpen.exe"])
        # 1. Mevcut aktif overlay aracı halen canlı mı? (0.01 ms çok hızlı kontrol)
        if self.aktif_ders_pid and self.aktif_ders_exe in overlay_listesi:
            if surec_calisiyor_mu(self.aktif_ders_pid, self.aktif_ders_exe):
                detay = "Epic Pen" if "epicpen" in self.aktif_ders_exe else self.aktif_ders_exe
                return self.aktif_ders_pid, self.aktif_ders_exe, self.aktif_ders_detay or detay
            else:
                self.aktif_ders_pid = None
                self.aktif_ders_exe = None
                self.aktif_ders_detay = None
                self.aktif_ders_hwnd = None

        # 2. Mevcut aktif PDF/ders penceresi veya Z-sırasında görünür PDF/ders penceresi kontrolü (tek geçiş)
        test_modu = (os.environ.get("XG27ACS_TEST_MODE") == "1")
        if getattr(self, "aktif_ders_hwnd", None) or not test_modu:
            gorunen = self.ekranda_gorunen_ders_penceresi(sadece_mevcut=test_modu)
            if gorunen is not None:
                return gorunen

        # 3. Aktif overlay yoksa her 3 saniyede tüm sistem süreçlerini taramak yerine 12 sn TTL uygula
        simdi = time.monotonic()
        if (simdi - getattr(self, "_son_overlay_taramasi", 0.0)) < 12.0:
            return None

        self._son_overlay_taramasi = simdi
        # Sistemde açık olan overlay aracını tara
        for exe in overlay_listesi:
            pid = surec_bul(exe)
            if pid:
                detay = "Epic Pen" if "epicpen" in exe else exe
                return pid, exe, detay
        return None

    def ders_bonusu_hesapla(self, baz_parlaklik, online=True):
        """Ders/okuma modu için gündüz +%5, gece +%3 bonus hesaplar; çevrimdışı gündüz OFFLINE_PARLAKLIK tavanını aşmaz."""
        saat = self.aktif_saat_ondalik()
        dogum, batim = VARSAYILAN_DOGUM, VARSAYILAN_BATIM
        yas = (datetime.now() - self.son_api_zamani).total_seconds() if self.son_api_zamani else None
        if self.api_verisi and yas is not None and yas < ESKI_VERI_SINIRI_SN:
            _, _, _, _, dogum, batim, _ = self.api_verisi
        gece = saat >= batim or saat < dogum
        bonus = getattr(self, "ders_bonusu_gece", 3) if gece else getattr(self, "ders_bonusu_gunduz", 5)
        tavan = OFFLINE_PARLAKLIK if (not online and not gece) else 100
        return min(tavan, baz_parlaklik + bonus), bonus

    def on_plandaki_oyun(self):
        """
        Ön plandaki pencerenin oyun olup olmadığını kontrol eder.
        Oyun ise (pid, exe_adi) döner; değilse None döner.
        ayarlar.json içindeki oyun_beyaz_liste listesindeki oyunlar pencereli modda olsa bile tanınır.
        """
        try:
            hwnd = user32.GetForegroundWindow()
            if not hwnd or hwnd == user32.GetDesktopWindow() or hwnd == user32.GetShellWindow():
                return None

            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if not pid.value:
                return None

            exe = pencere_exe_adi(hwnd, pid=pid.value)
            if not exe or exe in OYUN_DISI or exe in getattr(self, "oyun_disi_ek", ()):
                return None

            # 1. Beyaz liste kontrolü (pencereli / çerçevesiz moddaki oyunlar tam ekran şartı aramadan tanınır)
            beyaz_liste = getattr(self, "oyun_beyaz_liste", [])
            if beyaz_liste and any(str(b).strip().lower() == exe for b in beyaz_liste):
                return pid.value, exe

            # 2. Chromium/Electron tabanlı masaüstü uygulamaları (Claude, VS Code, Slack vb.)
            #    tam ekran / kenarlıksız büyütülmüş olsa bile oyun sayılmaz
            if oyun_disi_pencere_sinifi_mi(pencere_sinifi(hwnd)):
                return None

            # 3. Tam ekran oyun kontrolü
            state = ctypes.c_int()
            if shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
                return None
            if state.value not in (2, 3):
                return None

            if state.value == 2:
                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                pencere_w = rect.right - rect.left
                pencere_h = rect.bottom - rect.top

                ekran_w, ekran_h = None, None
                try:
                    hmon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST = 2
                    if hmon:
                        mi = MONITORINFO()
                        mi.cbSize = ctypes.sizeof(MONITORINFO)
                        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                            ekran_w = mi.rcMonitor.right - mi.rcMonitor.left
                            ekran_h = mi.rcMonitor.bottom - mi.rcMonitor.top
                except Exception:
                    pass

                if ekran_w is None or ekran_h is None:
                    ekran_w = user32.GetSystemMetrics(0)
                    ekran_h = user32.GetSystemMetrics(1)

                if not (pencere_w >= ekran_w and pencere_h >= ekran_h):
                    return None

            return pid.value, exe
        except Exception:
            kayit("oyun_kontrol", "Ön plan oyun algılama hatası", hata=True)
        return None
    def _oyun_adayi_dogrula(self, aday):
        """Yeni oyun adayını OYUN_ONAY_TARAMA ardışık taramada görülmeden onaylamaz (kısa bindirmeleri eler).
        Zaten aktif oyun varsa veya aday yoksa değeri olduğu gibi/None döndürür."""
        if aday is None:
            self._oyun_aday = None
            self._oyun_aday_sayac = 0
            return None
        if self.oyun_acik_mi:
            return aday
        if aday == self._oyun_aday:
            self._oyun_aday_sayac += 1
        else:
            self._oyun_aday = aday
            self._oyun_aday_sayac = 1
        return aday if self._oyun_aday_sayac >= OYUN_ONAY_TARAMA else None

    def _oyun_oturum_adi_guncelle(self, pid, exe, zorla_yeni=False):
        """Aktif oyun oturumu için resmi/bilinen oyun adını önbellekli ve kilitli olarak çözer."""
        with self._oyun_kilit:
            exe_norm = os.path.basename(str(exe or "").strip()).lower()
            if not exe_norm:
                self._oyun_oturum_adi_temizle()
                return None
            anahtar = (pid, exe_norm)
            if zorla_yeni or self._oyun_adi_anahtari != anahtar:
                self.aktif_oyun_adi = None
                if zorla_yeni:
                    self._oyun_adi_cozucu.oturum_temizle()
            ad = self._oyun_adi_cozucu.oturum_coz(
                pid, exe_norm, kullanici_eslestirmeleri=getattr(self, "oyun_adlari_kullanici", None)
            )
            self.aktif_oyun_adi = ad
            self._oyun_adi_anahtari = anahtar
            return ad

    def _oyun_oturum_adi_temizle(self):
        """Oyun kapandığında aktif oturuma ait oyun adı önbelleğini temizler."""
        with self._oyun_kilit:
            self.aktif_oyun_adi = None
            self._oyun_adi_anahtari = None
            if hasattr(self, "_oyun_adi_cozucu") and self._oyun_adi_cozucu is not None:
                self._oyun_adi_cozucu.oturum_temizle()

    def aktif_oyun_gorunen_adi(self):
        """Kullanıcıya gösterilecek çözümlenmiş oyun adını döndürür; bilinmiyorsa None döner."""
        with self._oyun_kilit:
            if not self.oyun_acik_mi:
                return None
            exe_norm = os.path.basename(str(self.aktif_oyun_exe or "").strip()).lower()
            if not exe_norm:
                return None
            anahtar = (self.aktif_oyun_pid, exe_norm)
            if self._oyun_adi_anahtari != anahtar:
                return self._oyun_oturum_adi_guncelle(self.aktif_oyun_pid, exe_norm)
            return self.aktif_oyun_adi

    def _son_algilama_kaydet(self, tur, ad):
        """Tepside gösterilecek son oyun/ders algılamasını (tür, ad, zaman) saklar."""
        self.son_algilama = (tur, ad, self._dt_now())

    def _menu_son_algilama_metni(self):
        veri = self.son_algilama
        if not veri:
            return self.t("menu_son_algilama_yok")
        tur, ad, zaman = veri
        saat_str = zaman.strftime("%H:%M")
        if not ad:
            return self.t("menu_son_algilama_adsiz", tur=self.t("tur_" + tur), saat=saat_str)
        return self.t("menu_son_algilama", tur=self.t("tur_" + tur), ad=ad, saat=saat_str)

    def gercek_oyun_kontrol(self):
        """Geriye dönük uyumluluk: Ön plandaki pencerenin oyun olup olmadığını döner."""
        return bool(self.on_plandaki_oyun())

    def oyun_bonusu_hesapla(self, baz_parlaklik, online=True):
        """Gece +%8, gündüz +%12; toplam parlaklık %100'ü (çevrimdışı gündüz ise OFFLINE_PARLAKLIK'ı) aşmaz."""
        saat = self.aktif_saat_ondalik()
        dogum, batim = VARSAYILAN_DOGUM, VARSAYILAN_BATIM
        yas = (datetime.now() - self.son_api_zamani).total_seconds() if self.son_api_zamani else None
        if self.api_verisi and yas is not None and yas < ESKI_VERI_SINIRI_SN:
            _, _, _, _, dogum, batim, _ = self.api_verisi
        gece = saat >= batim or saat < dogum
        bonus = getattr(self, "oyun_bonusu_gece", 8) if gece else getattr(self, "oyun_bonusu_gunduz", 12)
        tavan = OFFLINE_PARLAKLIK if (not online and not gece) else 100
        return min(tavan, baz_parlaklik + bonus), bonus


    def _baslangic_oyun_durumunu_yukle(self):
        """
        Yeniden başlatma sonrasında, ayarlar dosyasında kayıtlı bir aktif oyun varsa
        sürecin hâlâ aynı PID ve executable ile çalışıp çalışmadığını doğrular.
        Çalışıyorsa arka plandaki oyun durumunu geri yükler; sonlanmışsa kaydı temizler.
        """
        kayitli = self.ayarlar.get("aktif_oyun")
        if not isinstance(kayitli, dict):
            return

        pid = kayitli.get("pid")
        exe = kayitli.get("exe")

        if not pid or not exe or not isinstance(pid, int) or not isinstance(exe, str) or pid <= 0:
            self._oyun_durumu_temizle()
            return

        if exe.strip().lower() in OYUN_DISI or exe.strip().lower() in self.oyun_disi_ek:
            kayit("oyun_baslangic", f"Oyun dışı olarak tanımlı süreç geri yüklenmedi: {exe}", aralik=0)
            self._oyun_durumu_temizle()
            return

        exe_norm = exe.strip().lower()
        beyaz = getattr(self, "oyun_beyaz_liste", []) or []
        beyazda = any(str(b).strip().lower() == exe_norm for b in beyaz)
        if not beyazda:
            try:
                if surec_oyun_disi_pencereye_sahip_mi(pid, exe_norm):
                    kayit("oyun_baslangic", f"Chromium/Electron uygulaması oyun olarak geri yüklenmedi: {exe}", aralik=0)
                    self._oyun_durumu_temizle()
                    return
            except Exception:
                pass

        try:
            if surec_calisiyor_mu(pid, exe):
                self.aktif_oyun_pid = pid
                self.aktif_oyun_exe = exe
                self.oyun_acik_mi = True
                self.aktif_oyun_on_planda = False
                saat = self.aktif_saat_ondalik()
                dogum, batim = VARSAYILAN_DOGUM, VARSAYILAN_BATIM
                if self.api_verisi and len(self.api_verisi) > 5:
                    dogum, batim = self.api_verisi[4], self.api_verisi[5]
                gece = saat >= batim or saat < dogum
                self.son_bonus_miktari = self.oyun_bonusu_gece if gece else self.oyun_bonusu_gunduz
                cozulen_ad = self._oyun_oturum_adi_guncelle(pid, exe, zorla_yeni=True)
                self._son_algilama_kaydet("oyun", cozulen_ad)
                kayit("oyun_oturum", f"Arka plandaki oyun geri yüklendi: {exe} (PID: {pid}). Bonus aktif.", aralik=0)
            else:
                self._oyun_durumu_temizle()
        except Exception:
            kayit("oyun_baslangic", "Başlangıç oyun süreci doğrulama hatası", hata=True)
            self._oyun_durumu_temizle()

    def _oyun_durumu_kaydet(self, pid, exe):
        """Aktif oyun sürecini ayarlar dosyasına kalıcı ve atomik olarak kaydeder."""
        try:
            self.ayarlar["aktif_oyun"] = {"pid": pid, "exe": exe}
            kaydedildi = ayar_kaydet({"dil": self.dil, "aktif_oyun": {"pid": pid, "exe": exe}}, dosya_yolu=self.ayarlar_yolu)
            if not kaydedildi:
                kayit("oyun_kaydet", "Aktif oyun durumu dosyaya kaydedilemedi", hata=True, aralik=60)
        except Exception:
            kayit("oyun_kaydet", "Aktif oyun durumu kaydedilemedi", hata=True)

    def _oyun_durumu_temizle(self):
        """Kapanan oyun sürecini ayarlar dosyasından güvenli ve atomik olarak temizler."""
        try:
            self.ayarlar["aktif_oyun"] = None
            kaydedildi = ayar_kaydet({"dil": self.dil, "aktif_oyun": None}, dosya_yolu=self.ayarlar_yolu)
            if not kaydedildi:
                kayit("oyun_temizle", "Aktif oyun durumu dosyadan temizlenemedi", hata=True, aralik=60)
        except Exception:
            kayit("oyun_temizle", "Aktif oyun durumu temizlenemedi", hata=True)

    # ---------------- MONİTÖR ERİŞİMİ ----------------
    def _monitor(self):
        """DDC/CI monitörünü algılar ve kısa süreli (TTL 8s) önbellekleme yapar."""
        guncel_gm = get_monitors
        is_mock = hasattr(guncel_gm, "mock_calls") or type(guncel_gm).__name__ in ("Mock", "MagicMock")
        if is_mock or id(guncel_gm) != getattr(self, "_aktif_monitor_func_id", None):
            self.aktif_monitor = None
            self._aktif_monitor_zamani = 0.0

        simdi = time.monotonic()
        if (not is_mock
                and self.aktif_monitor is not None
                and (simdi - getattr(self, "_aktif_monitor_zamani", 0.0)) < 8.0):
            return self.aktif_monitor

        try:
            monitors = get_monitors()
            if not monitors:
                self.aktif_monitor = None
                self._aktif_monitor_zamani = 0.0
                return None

            secilen = None
            for m in monitors:
                try:
                    desc = getattr(getattr(m, "vcp", None), "description", "")
                    if "xg27acs" in str(desc).lower():
                        secilen = m
                        break
                except Exception:
                    pass

            if secilen is None:
                if len(monitors) > 1:
                    kayit("monitor_belirsiz", f"{len(monitors)} monitör bulundu ancak hiçbiri XG27ACS ile eşleşmedi; yanlış ekrana müdahale önlendi.", seviye="warning")
                    self.aktif_monitor = None
                    self._aktif_monitor_zamani = 0.0
                    return None
                secilen = monitors[0]

            self.aktif_monitor = secilen
            self._aktif_monitor_zamani = simdi
            self._aktif_monitor_func_id = id(guncel_gm)
            return secilen
        except Exception as e:
            kayit("monitor_algilama", f"Monitör algılama hatası: {e}", seviye="warning")
            self.aktif_monitor = None
            self._aktif_monitor_zamani = 0.0
            return None
    def mevcut_parlaklik_oku(self):
        with self.monitor_kilit:
            try:
                mon = self._monitor()
                if mon is not None:
                    with mon as m:
                        return m.get_luminance()
            except Exception:
                self.aktif_monitor = None
                self._aktif_monitor_zamani = 0.0
                kayit("ddc_oku", "Parlaklık okunamadı (monitör uykuda olabilir)", hata=True)
        return None

    def _parlaklik_yaz(self, deger, beklenen_id=None):
        if beklenen_id is None:
            with self.gecis_kilit:
                beklenen_id = self.gecis_id
        with self.monitor_kilit:
            with self.gecis_kilit:
                if self.gecis_id != beklenen_id:
                    return False
            try:
                mon = self._monitor()
                if mon is not None:
                    with mon as m:
                        with self.gecis_kilit:
                            if self.gecis_id != beklenen_id:
                                return False
                            onceki_son = self.son_ayarlanan
                        m.set_luminance(deger)
                        with self.gecis_kilit:
                            if self.son_ayarlanan == onceki_son:
                                self.son_ayarlanan = deger
                            return self.gecis_id == beklenen_id
            except Exception:
                self.aktif_monitor = None
                self._aktif_monitor_zamani = 0.0
                raise
            return False
    def sinematik_gecis_yap(self, hedef, gecis_id=None, mevcut=None, mevcut_okundu=False):
        """Kilidi uyku sırasında tutmaz; kısayol gelirse anında kesilir."""
        try:
            with self.gecis_kilit:
                if gecis_id is None:
                    self.gecis_id += 1
                    gecis_id = self.gecis_id
                elif self.gecis_id != gecis_id:
                    return
                self.gecis_iptal.clear()

            if not mevcut_okundu and mevcut is None:
                mevcut = self.mevcut_parlaklik_oku()

            donanimdan_okundu = (mevcut is not None)

            with self.gecis_kilit:
                if not self.calisiyor or self.gecis_iptal.is_set() or self.gecis_id != gecis_id:
                    return
                if mevcut is None:
                    mevcut = self.son_ayarlanan
                if donanimdan_okundu and (mevcut == hedef or (self.son_ayarlanan == hedef and abs(mevcut - hedef) <= 1)):
                    self.son_ayarlanan = hedef
                    self.osd_baz_degeri = hedef
                    return
                self.osd_baz_degeri = None

            if mevcut is None or (not donanimdan_okundu and mevcut == hedef):
                if self._parlaklik_yaz(hedef, beklenen_id=gecis_id):
                    with self.gecis_kilit:
                        if self.gecis_id == gecis_id and not self.gecis_iptal.is_set():
                            self.son_ayarlanan = hedef
                            self.osd_baz_degeri = hedef
                return

            fark = hedef - mevcut
            sure_sinir = GECIS_SURESI if GECIS_SURESI != 2.0 else getattr(self, "gecis_suresi", GECIS_SURESI)
            sure = min(sure_sinir, max(0.15, abs(fark) * 0.12))
            baslangic = time.monotonic()
            son_yazilan = mevcut
            while self.calisiyor and not self.gecis_iptal.is_set():
                with self.gecis_kilit:
                    if self.gecis_id != gecis_id:
                        return
                t = (time.monotonic() - baslangic) / sure
                if t >= 1.0:
                    break
                t = t * t * (3.0 - 2.0 * t)
                deger = mevcut + int(round(fark * t))
                if deger != son_yazilan:
                    if not self._parlaklik_yaz(deger, beklenen_id=gecis_id):
                        return
                    son_yazilan = deger
                time.sleep(0.03)

            if self.calisiyor and not self.gecis_iptal.is_set():
                with self.gecis_kilit:
                    if self.gecis_id != gecis_id:
                        return
                if son_yazilan != hedef:
                    if not self._parlaklik_yaz(hedef, beklenen_id=gecis_id):
                        return
                with self.gecis_kilit:
                    if self.gecis_id == gecis_id and not self.gecis_iptal.is_set():
                        self.son_ayarlanan = hedef
                        self.osd_baz_degeri = hedef
        except Exception:
            kayit("ddc_gecis", "Parlaklık geçişi yapılamadı (monitör uykuda olabilir)", hata=True)

    # ---------------- CTRL + MOUSE4 / MOUSE5 KISAYOLU ----------------
    def kisayol_parlaklik_degistir(self, delta):
        with self.gecis_kilit:
            self.gecis_id += 1
            baslangic_id = self.gecis_id
            self.gecis_iptal.set()
            if (self.secili_profil_adi or "").startswith("Kısayol") and self.secili_profil_degeri is not None:
                baz = self.secili_profil_degeri
            else:
                baz = self.son_ayarlanan

            if baz is not None:
                yeni = max(0, min(100, baz + delta))
                self.secili_profil_adi = f"Kısayol (%{yeni})"
                self.secili_profil_degeri = yeni
                self.osd_baz_degeri = None
                self.manuel_bitis_zamani = datetime.now() + timedelta(minutes=MANUEL_KORUMA_DAKIKA)
            else:
                yeni = None

        with self.monitor_kilit:
            if yeni is None:
                okunan = self.mevcut_parlaklik_oku()
                with self.gecis_kilit:
                    if self.gecis_id != baslangic_id:
                        return
                    baz = okunan if okunan is not None else 70
                    yeni = max(0, min(100, baz + delta))
                    self.gecis_id += 1
                    baslangic_id = self.gecis_id
                    self.secili_profil_adi = f"Kısayol (%{yeni})"
                    self.secili_profil_degeri = yeni
                    self.osd_baz_degeri = None
                    self.manuel_bitis_zamani = datetime.now() + timedelta(minutes=MANUEL_KORUMA_DAKIKA)
            try:
                if self._parlaklik_yaz(yeni, beklenen_id=baslangic_id):
                    with self.gecis_kilit:
                        if self.gecis_id == baslangic_id:
                            self.osd_baz_degeri = yeni
            except Exception:
                kayit("ddc_kisayol", "Kısayolla parlaklık ayarlanamadı", hata=True)
        self.menu_guncelle()
        self.ikon_durumu_yenile()
        self.hemen_kontrol_et.set()

    def guvenli_mouse_dinleyici(self):
        if not getattr(self, "kisayol_etkin", True):
            return
        m4_idi = False
        m5_idi = False
        up_idi = False
        down_idi = False
        while self.calisiyor:
            try:
                ctrl = (user32.GetAsyncKeyState(VK_CONTROL) & 0x8000) != 0
                if ctrl:
                    alt = (user32.GetAsyncKeyState(VK_MENU) & 0x8000) != 0
                    if alt:
                        up = (user32.GetAsyncKeyState(VK_UP) & 0x8000) != 0
                        down = (user32.GetAsyncKeyState(VK_DOWN) & 0x8000) != 0
                        if up and not up_idi:
                            threading.Thread(target=self.kisayol_parlaklik_degistir, args=(5,), daemon=True).start()
                        if down and not down_idi:
                            threading.Thread(target=self.kisayol_parlaklik_degistir, args=(-5,), daemon=True).start()
                        up_idi, down_idi = up, down
                    else:
                        up_idi = down_idi = False

                    m4 = (user32.GetAsyncKeyState(VK_XBUTTON1) & 0x8000) != 0
                    m5 = (user32.GetAsyncKeyState(VK_XBUTTON2) & 0x8000) != 0
                    if m5 and not m5_idi:
                        threading.Thread(target=self.kisayol_parlaklik_degistir, args=(5,), daemon=True).start()
                    if m4 and not m4_idi:
                        threading.Thread(target=self.kisayol_parlaklik_degistir, args=(-5,), daemon=True).start()
                    m4_idi, m5_idi = m4, m5
                    time.sleep(0.025)
                else:
                    m4_idi = m5_idi = up_idi = down_idi = False
                    time.sleep(getattr(self, "_bosta_uyku", 0.060))
            except Exception:
                kayit("mouse", "Kısayol dinleyici hatası", hata=True)
                time.sleep(0.100)
    def otomatige_don(self):
        with self.gecis_kilit:
            self.gecis_id += 1
            self.gecis_iptal.set()
            self.manuel_bitis_zamani = None
            self.secili_profil_adi = None
            self.secili_profil_degeri = None
            self.osd_baz_degeri = None
            self.yenile_iste = True
        self.menu_guncelle()
        self.ikon_durumu_yenile()
        self.hemen_kontrol_et.set()

    def dis_yenileme_dinleyici(self):
        if not refresh_event_handle:
            return  # Olay oluşturulamadı (başlangıçta loglandı); NULL handle üzerinde beklenmez
        while self.calisiyor:
            try:
                sonuc = kernel32.WaitForSingleObject(refresh_event_handle, 1000)
                if sonuc == 0:
                    try:
                        guncel_ayarlar = ayar_oku(self.ayarlar_yolu)
                        yeni_dil = guncel_ayarlar.get("dil")
                        if yeni_dil in DIL_DESTEGI and yeni_dil != self.dil:
                            self.dil_degistir(yeni_dil)
                    except Exception:
                        kayit("dis_yenileme_dil", "Dış yenileme sırasında dil senkronizasyonu hatası", hata=True)
                    self.otomatige_don()
                elif sonuc != 0x102:  # WAIT_TIMEOUT dışı (WAIT_FAILED vb.): anında dönüp CPU'yu meşgul etmesin
                    kayit("dis_yenileme", f"WaitForSingleObject beklenmeyen sonuç döndürdü: {sonuc:#x}")
                    time.sleep(1)
            except Exception:
                kayit("dis_yenileme", "Dış yenileme dinleyici hatası", hata=True)
                time.sleep(1)

    def _kisayol_bu_uygulamaya_ait_mi(self, lnk_yolu, hedef_yol, argumanlar, calisma_dizini):
        """Bir .lnk dosyasının gerçekten XG27ACS uygulamasına ait olup olmadığını doğrular."""
        dosya_adi = os.path.basename(lnk_yolu or "").lower()
        if not dosya_adi.endswith(".lnk") or "xg27acs" not in dosya_adi:
            return False

        birlestirilmis = f"{hedef_yol or ''} {argumanlar or ''}".lower()
        if "xg27acs_servis" in birlestirilmis:
            return True

        uygulama_dizin_norm = os.path.normcase(os.path.normpath(UYGULAMA_KLASORU))
        for aday in (calisma_dizini, hedef_yol, argumanlar):
            if not aday:
                continue
            temiz = str(aday).strip().strip('"')
            if not temiz:
                continue
            try:
                aday_norm = os.path.normcase(os.path.normpath(temiz))
                if aday_norm == uygulama_dizin_norm or aday_norm.startswith(uygulama_dizin_norm + os.sep):
                    return True
            except Exception:
                continue
        return False

    def xg27acs_kisayollarini_bul(self, masaustu_dizini=None):
        """Masaüstünde yalnızca bu uygulamaya ait olduğu doğrulanan XG27ACS .lnk kısayollarını döndürür."""
        if masaustu_dizini is not None:
            dizin = masaustu_dizini
        else:
            if not self.masaustu_klasoru:
                self.masaustu_klasoru = gercek_masaustu_klasoru_bul()
            dizin = self.masaustu_klasoru
        if not dizin or not os.path.isdir(dizin):
            return []
        bulunanlar = []
        try:
            isimler = sorted(os.listdir(dizin))
        except Exception:
            return []
        for isim in isimler:
            if not isim.lower().endswith(".lnk") or "xg27acs" not in isim.lower():
                continue
            tam_yol = os.path.join(dizin, isim)
            bilgi = kisayol_bilgisi_oku(tam_yol)
            if bilgi is None:
                continue
            hedef, argumanlar, calisma, ikon_yolu, ikon_indeksi = bilgi
            if self._kisayol_bu_uygulamaya_ait_mi(tam_yol, hedef, argumanlar, calisma):
                bulunanlar.append((tam_yol, ikon_yolu, ikon_indeksi))
        return bulunanlar

    def masaustu_kisayol_guncelle(self, ico_yolu):
        """Doğrulanan XG27ACS masaüstü kısayolunun ikonunu (değişmişse) günceller."""
        if not self.masaustu_kisayol_etkin or not ico_yolu or not os.path.isfile(ico_yolu):
            return False
        tam_ico = os.path.abspath(ico_yolu)
        tam_ico_norm = os.path.normcase(os.path.normpath(tam_ico))
        kisayollar = self.xg27acs_kisayollarini_bul()
        if not kisayollar:
            return False

        guncellendi = False
        for lnk_yolu, mevcut_ikon, mevcut_indeks in kisayollar:
            try:
                mevcut_norm = os.path.normcase(os.path.normpath(mevcut_ikon)) if mevcut_ikon else ""
                if mevcut_norm == tam_ico_norm and mevcut_indeks == 0:
                    continue
                if kisayol_ikonu_yaz(lnk_yolu, tam_ico, 0, shell_bildir=True):
                    self.son_kisayol_ikon_yolu = tam_ico
                    guncellendi = True
            except Exception:
                kayit("kisayol_guncelle", f"{lnk_yolu} kısayolu güncellenemedi", hata=True)
        return guncellendi

    def ikon_guncelle(self, yeni_tip=None, durum_kodu=None, online=None, hata=None, zorla=False):
        """
        Kanonik ikon durumu (hava_kodu__durum_kodu) değiştiğinde sistem tepsisi ikonunu
        ve masaüstü kısayolunu günceller. Durum değişmediyse hiçbir yeniden çizim veya dosya işlemi yapmaz.
        """
        anahtar, hava_kodu, rozet_kodu = self.ikon_durum_anahtari_olustur(
            hava_kodu=yeni_tip, durum_kodu=durum_kodu, online=online, hata=hata
        )
        tray_eksik = (self.ikon is not None and getattr(self.ikon, "icon", None) is None)
        tepsi_hazir = getattr(self, "_tepsi_hazir", None)
        tepsi_bekliyor = (tepsi_hazir is not None and not tepsi_hazir.is_set())

        if not zorla and anahtar == self.mevcut_ikon_anahtari and not tray_eksik and getattr(self, "_ilk_tepsi_cizildi", False) and not tepsi_bekliyor:
            return False

        self.mevcut_ikon_tipi = hava_kodu
        self.mevcut_durum_rozeti = rozet_kodu
        self.mevcut_ikon_anahtari = anahtar

        if self.ikon is not None and not self._gecici_onizleme_aktif:
            self.ikon.icon = self.ikon_olustur(hava_kodu, rozet_kodu=rozet_kodu, boyut=64)
            if not tepsi_bekliyor:
                self._ilk_tepsi_cizildi = True

        if self.masaustu_kisayol_etkin and not self._gecici_onizleme_aktif:
            try:
                ico_yolu = self.ikon_dosyasi_hazirla(hava_kodu, rozet_kodu=rozet_kodu)
                if ico_yolu:
                    self.masaustu_kisayol_guncelle(ico_yolu)
            except Exception:
                kayit("ikon_guncelle", "Masaüstü kısayol ikonu güncellenirken hata oluştu", hata=True)
        return True

    def ikon_durumu_yenile(self, zorla=False):
        """Mevcut önbellekteki hava verisini kullanarak (HTTP çağrısı yapmadan) ikon durumunu senkronize eder."""
        if not zorla and self.mevcut_ikon_anahtari is None and self.ikon is None and self.dev_zorla_ikon is None:
            return False
        hava_kodu = self.dev_zorla_ikon if self.dev_zorla_ikon else self.mevcut_ikon_tipi
        return self.ikon_guncelle(yeni_tip=hava_kodu, zorla=zorla)

    def gecici_tepsi_ikonu_ayarla(self, hava_kodu, rozet_kodu="otomatik"):
        """Seçilen ikon kombinasyonunu yalnızca sistem tepsisinde geçici olarak gösterir; gerçek durumu değiştirmez."""
        with self._onizleme_kilit:
            self._gecici_onizleme_aktif = True
            self._gecici_onizleme_anahtari = f"{hava_kodu}__{rozet_kodu}"
            if self.ikon is not None:
                try:
                    resim = self.ikon_olustur(hava_kodu, rozet_kodu=rozet_kodu, boyut=64)
                    self.ikon.icon = resim
                    return resim
                except Exception:
                    kayit("gecici_ikon", f"Geçici ikon gösterilemedi: {hava_kodu}__{rozet_kodu}", hata=True)
                    return None
            return True

    def gecici_onizlemeden_don(self):
        """Geçici tepsi ikonu önizlemesini sonlandırır ve güncel gerçek servis durumuna döner."""
        with self._onizleme_kilit:
            self._gecici_onizleme_aktif = False
            self._gecici_onizleme_anahtari = None
            if self.ikon is not None:
                try:
                    gercek_hava = self.mevcut_ikon_tipi or "gece_acik"
                    gercek_rozet = self.mevcut_durum_rozeti or "otomatik"
                    resim = self.ikon_olustur(gercek_hava, rozet_kodu=gercek_rozet, boyut=64)
                    self.ikon.icon = resim
                    return resim
                except Exception:
                    kayit("gecici_ikon_don", "Gerçek ikona dönülemedi", hata=True)
                    return None
            return True

    # ---------------- HAVA DURUMU ----------------
    def _saatlik_isinim_ayikla(self, data):
        """
        Open-Meteo hourly verisini {yerel_saat_damgasi (datetime): (kisa_dalga, direkt)} sözlüğüne çevirir.
        timezone=auto ile hourly.time yerel ve ofsetsizdir. Değerler damgadan ÖNCEKİ 1 saatin ORTALAMASIDIR
        (örn. 15:00 damgası = 14:00-15:00 ortalaması); anlık ölçüm değil, model tahminidir.
        """
        hourly = data.get("hourly") if isinstance(data, dict) else None
        if not isinstance(hourly, dict):
            return None
        zamanlar = hourly.get("time")
        kisa_liste = hourly.get("shortwave_radiation")
        direkt_liste = hourly.get("direct_radiation")
        if not (isinstance(zamanlar, list) and isinstance(kisa_liste, list) and isinstance(direkt_liste, list)):
            return None
        harita = {}
        for t_str, kisa, direkt in zip(zamanlar, kisa_liste, direkt_liste):
            if kisa is None or direkt is None:
                continue
            try:
                dt = datetime.fromisoformat(str(t_str)).replace(tzinfo=None)
                deger = (float(kisa), float(direkt))
            except (ValueError, TypeError):
                continue
            if not (math.isfinite(deger[0]) and math.isfinite(deger[1])):
                continue
            harita[dt] = deger
        return harita or None

    def _aktif_isinim_getir(self, saat):
        if self.dev_sim_hava is not None:
            online, bulut, yagis, _, w_code, _ = self.dev_sim_hava[:6]
            if online and yagis == 0 and bulut < 50 and w_code in (0, 1, 2):
                return _VARSAYILAN_ACIK_ISINIM
            return (100.0, 20.0)
        yas = (datetime.now() - self.son_api_zamani).total_seconds() if self.son_api_zamani else None
        if not self.api_isinim or yas is None or yas >= ESKI_VERI_SINIRI_SN:
            return None
        # Yerel TARİH + saat başı ile tam eşleşme; eşleşme yoksa başka saat/gün ikame edilmez
        simdi = datetime.now()
        if self.dev_sim_saat is None:
            anahtar = simdi.replace(minute=0, second=0, microsecond=0)
        else:
            anahtar = simdi.replace(hour=int(saat) % 24, minute=0, second=0, microsecond=0)
        return self.api_isinim.get(anahtar)

    def hava_durumu_getir(self, salt_okunur=False):
        simdi = datetime.now()
        yas = (simdi - self.son_api_zamani).total_seconds() if self.son_api_zamani else None

        # Geliştirici hava simülasyonu aktifse onu döndür
        if self.dev_sim_hava is not None:
            online, bulut, yagis, sicaklik, w_code = self.dev_sim_hava[:5]
            dogum, batim = VARSAYILAN_DOGUM, VARSAYILAN_BATIM
            if self.api_verisi and yas is not None and yas < ESKI_VERI_SINIRI_SN:
                dogum, batim = self.api_verisi[4], self.api_verisi[5]
            return HavaVerisi(online, bulut, yagis, sicaklik, dogum, batim, w_code)

        if self.api_verisi and yas is not None and yas < API_ONBELLEK_SN and not self.yenile_iste and self.son_api_basarisiz is None:
            return self.api_verisi

        basarisiz_yas = (simdi - self.son_api_basarisiz).total_seconds() if self.son_api_basarisiz else None
        if not salt_okunur and (basarisiz_yas is None or basarisiz_yas >= 60 or self.yenile_iste):
            enlem = getattr(self, "enlem", LATITUDE)
            boylam = getattr(self, "boylam", LONGITUDE)
            url = (
                f"https://api.open-meteo.com/v1/forecast?"
                f"latitude={enlem}&longitude={boylam}"
                f"&current=temperature_2m,precipitation,cloud_cover,weather_code"
                f"&hourly=shortwave_radiation,direct_radiation"
                f"&daily=sunrise,sunset"
                f"&timezone=auto"
                f"&forecast_days=2"
            )
            try:
                r = requests.get(url, timeout=8)
                r.raise_for_status()
                data = r.json()
                bulut = int(data["current"]["cloud_cover"])
                yagis = float(data["current"]["precipitation"])
                sicaklik = round(float(data["current"]["temperature_2m"]), 1)
                w_code = int(data["current"].get("weather_code", 0))

                sunrise_dt = datetime.fromisoformat(data["daily"]["sunrise"][0])
                sunset_dt = datetime.fromisoformat(data["daily"]["sunset"][0])
                gun_dogumu = sunrise_dt.hour + (sunrise_dt.minute / 60.0)
                gun_batimi = sunset_dt.hour + (sunset_dt.minute / 60.0)

                self.api_verisi = HavaVerisi(True, bulut, yagis, sicaklik, gun_dogumu, gun_batimi, w_code)
                self.api_isinim = self._saatlik_isinim_ayikla(data)
                self.son_api_zamani = simdi
                self.son_api_basarisiz = None
                self.yenile_iste = False
                return self.api_verisi
            except Exception:
                self.son_api_basarisiz = simdi
                self.yenile_iste = False
                kayit("hava", "Hava durumu alınamadı", hata=True)

        if self.api_verisi and yas is not None and yas < ESKI_VERI_SINIRI_SN:
            if self.son_api_basarisiz is not None:
                return HavaVerisi(False, self.api_verisi[1], self.api_verisi[2], self.api_verisi[3], self.api_verisi[4], self.api_verisi[5], self.api_verisi[6])
            return self.api_verisi

        if salt_okunur:
            return HavaVerisi(False, 0, 0.0, 0.0, VARSAYILAN_DOGUM, VARSAYILAN_BATIM, 0)
        try:
            dogum_h, batim_h = noaa_gunes_saatleri(simdi.date(), enlem=getattr(self, "enlem", LATITUDE), boylam=getattr(self, "boylam", LONGITUDE))
        except Exception:
            dogum_h, batim_h = VARSAYILAN_DOGUM, VARSAYILAN_BATIM
        return HavaVerisi(False, 0, 0.0, 0.0, dogum_h, batim_h, 0)

    def hedef_parlaklik_hesapla(self, salt_okunur=False):
        saat = self.aktif_saat_ondalik()
        online, bulut, yagis, sicaklik, gun_dogumu, gun_batimi, w_code = self.hava_durumu_getir(salt_okunur=salt_okunur)
        self._son_hesaplanan_hava_imzasi = (bool(online), bulut, yagis, sicaklik, int(w_code or 0))
        ikon_tipi = self.ikon_tipi_belirle(saat, gun_dogumu, gun_batimi, bulut, yagis, w_code, online)

        ofset = getattr(self, "parlaklik_ofseti", 0)
        if not online:
            egri = gunluk_egri(saat, gun_dogumu, gun_batimi)
            if gun_dogumu <= saat < gun_batimi:
                egri = min(egri, OFFLINE_PARLAKLIK)
            mod = "İnternet Yok (Sınırlı Mod)"
            if self.dev_sim_hava is not None:
                mod = f"DEV:{mod}"
            nihai = sinirla(int(round(egri)) + ofset, 0, 100)
            return nihai, bulut, yagis, sicaklik, mod, False, ikon_tipi

        isinim = self._aktif_isinim_getir(saat)
        hedef, mod = parlaklik_hesapla(
            saat, bulut, yagis, sicaklik, gun_dogumu, gun_batimi,
            w_code=w_code, isinim=isinim,
        )
        if ofset:
            hedef = sinirla(hedef + ofset, 0, 100)
        if self.dev_sim_saat is not None or self.dev_sim_hava is not None:
            mod = f"DEV:{mod}"
        return hedef, bulut, yagis, sicaklik, mod, True, ikon_tipi

    @staticmethod
    def _utf16_uzunluk(metin):
        return len(metin.encode('utf-16-le')) // 2

    @classmethod
    def _tooltip_sinira_uygun_mu(cls, metin, sinir=127):
        return len(metin) <= sinir and cls._utf16_uzunluk(metin) <= sinir

    @classmethod
    def _utf16_kes(cls, metin, maks_birim):
        if maks_birim <= 0:
            return ''
        out = []
        kullanilan = 0
        for ch in metin:
            birim = 2 if ord(ch) > 0xFFFF else 1
            if kullanilan + birim > maks_birim:
                break
            out.append(ch)
            kullanilan += birim
        return ''.join(out)

    def _aktif_w_code_bul(self, online, bulut, yagis, sicaklik):
        imza = getattr(self, '_son_hesaplanan_hava_imzasi', None)
        if imza is not None and imza[:4] == (bool(online), bulut, yagis, sicaklik):
            return imza[4]
        if self.dev_sim_hava is not None and len(self.dev_sim_hava) >= 5:
            if (bool(self.dev_sim_hava[0]), self.dev_sim_hava[1], self.dev_sim_hava[2], self.dev_sim_hava[3]) == (
                bool(online), bulut, yagis, sicaklik
            ):
                return int(self.dev_sim_hava[4] or 0)
        if self.api_verisi is not None and len(self.api_verisi) >= 7:
            if (bool(self.api_verisi[0]), self.api_verisi[1], self.api_verisi[2], self.api_verisi[3]) == (
                bool(online), bulut, yagis, sicaklik
            ):
                return int(self.api_verisi[6] or 0)
        return 0

    def _cevrimdisi_son_hava_etiketi(self):
        """Çevrimdışı durumda geçerli ve süresi dolmamış son API verisi varsa hava etiketini döndürür."""
        if self.dev_sim_hava is not None and not bool(self.dev_sim_hava[0]):
            return None
        veri = self.api_verisi
        son_zaman = self.son_api_zamani
        if not veri or len(veri) < 7 or not bool(veri[0]) or son_zaman is None:
            return None
        yas = (self._dt_now() - son_zaman).total_seconds()
        if yas < 0 or yas >= ESKI_VERI_SINIRI_SN:
            return None
        anahtar = hava_durumu_anahtari(w_code=veri[6], bulut=veri[1], yagis=veri[2], sicaklik=veri[3])
        return self.t(anahtar)

    def _profil_metni_olustur(self, mod, online=True):
        dev_onek, anahtar = zaman_profili_ayikla(mod, online=online)
        if anahtar in CEVIRILER.get(self.dil, {}) or anahtar in CEVIRILER.get('tr', {}):
            profil = self.t(anahtar)
        else:
            profil = mod_metni_cevir(anahtar, dil=self.dil)
        return f'{dev_onek}{profil}'

    def _oyunlu_tooltip_sigdir(self, oyun_adi, bonus, alt_adaylar, sinir=127):
        """
        Oyun satırı + hava/parlaklık satırını 127 karakter sınırına sığdırır.
        Önemli bilgiler (bonus, sıcaklık, hava durumu, parlaklık, profil) asla kesilmez;
        yalnızca çok uzun oyun adları '…' ile kısaltılır.
        """
        if not oyun_adi:
            ust = self.t('tooltip_oyun_bilinmeyen', bonus=bonus)
            for alt in alt_adaylar:
                aday = f'{ust}\n{alt}'
                if self._tooltip_sinira_uygun_mu(aday, sinir):
                    return aday
            return self._utf16_kes(f'{ust}\n{alt_adaylar[-1]}', sinir)

        ust_tam = self.t('tooltip_oyun_bilinen', oyun=oyun_adi, bonus=bonus)
        for alt in alt_adaylar:
            aday = f'{ust_tam}\n{alt}'
            if self._tooltip_sinira_uygun_mu(aday, sinir):
                return aday

        cerceve_bos = self.t('tooltip_oyun_bilinen', oyun='', bonus=bonus)
        for idx in (1, len(alt_adaylar) - 1):
            if idx >= len(alt_adaylar):
                continue
            alt = alt_adaylar[idx]
            butce = sinir - self._utf16_uzunluk(cerceve_bos) - 1 - self._utf16_uzunluk(alt)
            if idx == 1 and butce < 16 and len(alt_adaylar) > 2:
                continue
            if butce >= 4:
                kisa_ad = self._utf16_kes(oyun_adi, butce - 1).rstrip() + '…'
                ust_kisa = self.t('tooltip_oyun_bilinen', oyun=kisa_ad, bonus=bonus)
                aday = f'{ust_kisa}\n{alt}'
                if self._tooltip_sinira_uygun_mu(aday, sinir):
                    return aday

        ust_genel = self.t('tooltip_oyun_bilinmeyen', bonus=bonus)
        return self._utf16_kes(f'{ust_genel}\n{alt_adaylar[-1]}', sinir)

    def _otomatik_hedef_ve_tooltip_olustur(self, baz_hedef, bulut, yagis, sicaklik, mod, online):
        """Otomatik modda aktif bonusu, nihai hedefi ve 127 karaktere uyumlu tepsi ipucunu üretir."""
        if self.oyun_acik_mi and self.aktif_oyun_on_planda:
            hedef, bonus = self.oyun_bonusu_hesapla(baz_hedef, online=online)
            kaynak = 'oyun'
        elif self.ders_acik_mi:
            hedef, bonus = self.ders_bonusu_hesapla(baz_hedef, online=online)
            kaynak = 'ders'
        elif self.oyun_acik_mi:
            hedef, bonus = self.oyun_bonusu_hesapla(baz_hedef, online=online)
            kaynak = 'oyun'
        else:
            hedef, bonus = baz_hedef, 0
            kaynak = None

        profil_metni = self._profil_metni_olustur(mod, online=online)
        if kaynak == 'ders':
            profil_metni = self.t('mod_ders_ekle', mod=profil_metni, bonus=bonus)

        parlaklik_satiri = self.t('tooltip_parlaklik_profil', hedef=hedef, profil=profil_metni)

        if online:
            w_code = self._aktif_w_code_bul(online, bulut, yagis, sicaklik)
            hava_etiket = self.t(hava_durumu_anahtari(w_code=w_code, bulut=bulut, yagis=yagis, sicaklik=sicaklik))
            tam_oto = self.t(
                'tooltip_online_oto',
                sicaklik=sicaklik,
                hava=hava_etiket,
                bulut=bulut,
                yagis=yagis,
                hedef=hedef,
                mod=profil_metni,
            )
            if kaynak != 'oyun':
                return hedef, bonus, self._utf16_kes(tam_oto, 127)
            hava_ozet = self.t('tooltip_hava_ozet', sicaklik=sicaklik, hava=hava_etiket)
            hava_kompakt = self.t('tooltip_hava_kompakt', sicaklik=sicaklik, hava=hava_etiket)
            alt_adaylar = [
                tam_oto,
                f'{hava_ozet} | {parlaklik_satiri}',
                f'{hava_kompakt} | {parlaklik_satiri}',
            ]
            bilgi = self._oyunlu_tooltip_sigdir(self.aktif_oyun_gorunen_adi(), bonus, alt_adaylar, sinir=127)
            return hedef, bonus, bilgi

        son_hava = self._cevrimdisi_son_hava_etiketi()
        hava_bilgisi = (
            self.t('tooltip_cevrimdisi_son_hava', hava=son_hava)
            if son_hava
            else self.t('tooltip_cevrimdisi_hava_yok')
        )
        tam_offline = self.t('tooltip_offline_oto', hava_bilgisi=hava_bilgisi, hedef=hedef, mod=profil_metni)
        if kaynak != 'oyun':
            return hedef, bonus, self._utf16_kes(tam_offline, 127)

        kisa_hava = (
            self.t('tooltip_cevrimdisi_kisa_son_hava', hava=son_hava)
            if son_hava
            else self.t('tooltip_cevrimdisi_kisa_yok')
        )
        alt_adaylar = [
            tam_offline,
            f'{hava_bilgisi} | {parlaklik_satiri}',
            f'{kisa_hava} | {parlaklik_satiri}',
        ]
        bilgi = self._oyunlu_tooltip_sigdir(self.aktif_oyun_gorunen_adi(), bonus, alt_adaylar, sinir=127)
        return hedef, bonus, bilgi

    def tooltip_guncelle(self, baslik):
        if self.ikon:
            self.ikon.title = self._utf16_kes(baslik, 127)

    def menu_guncelle(self):
        if self.ikon and hasattr(self.ikon, "update_menu"):
            try:
                self.ikon.update_menu()
            except Exception:
                kayit("menu", "Menü güncellenemedi", hata=True)

    def oyun_takip_thread(self):
        while self.calisiyor:
            try:
                on_plan_ders = self.on_plandaki_ders()
                overlay_ders = self.calisan_overlay_ders_araci()
                aktif_ders = on_plan_ders or overlay_ders
                on_plan_oyun = self.on_plandaki_oyun()
                durum_degisti = False

                # 1. Ders/Okuma Durumu Takibi (Epic Pen gibi ekran üstü araçlar veya açık PDF)
                if aktif_ders is not None:
                    pid, exe, detay = aktif_ders
                    on_plan_ders_degisti = (not self.aktif_ders_on_planda) if on_plan_ders else False
                    self.aktif_ders_on_planda = bool(on_plan_ders)
                    if self.aktif_ders_pid != pid or self.aktif_ders_exe != exe or self.aktif_ders_detay != detay:
                        self.aktif_ders_pid = pid
                        self.aktif_ders_exe = exe
                        self.aktif_ders_detay = detay
                        durum_degisti = True
                        kayit("ders_oturum", f"Ders penceresi/aracı algılandı: {detay} (PID: {pid}). Bonus aktif.", aralik=0)
                        self._son_algilama_kaydet("ders", detay)

                    if not self.ders_acik_mi:
                        self.ders_acik_mi = True
                        durum_degisti = True

                    if on_plan_ders_degisti and not durum_degisti:
                        self.menu_guncelle()
                else:
                    on_plan_ders_degisti = self.aktif_ders_on_planda
                    self.aktif_ders_on_planda = False
                    if on_plan_ders_degisti:
                        self.menu_guncelle()

                    if self.ders_acik_mi:
                        kayit("ders_oturum", f"Ders aracı/penceresi kapandı: {self.aktif_ders_detay or 'Ders'}. Normal/Oyun moduna dönülüyor.", aralik=0)
                        self.ders_acik_mi = False
                        self.aktif_ders_pid = None
                        self.aktif_ders_exe = None
                        self.aktif_ders_detay = None
                        self.aktif_ders_hwnd = None
                        durum_degisti = True

                # 2. Oyun Durumu Takibi
                on_plan_oyun = self._oyun_adayi_dogrula(on_plan_oyun)
                if on_plan_oyun is not None:
                    pid, exe = on_plan_oyun
                    on_plan_degisti = not self.aktif_oyun_on_planda
                    self.aktif_oyun_on_planda = True
                    with self._oyun_kilit:
                        yeni_oturum = (self.aktif_oyun_pid != pid or self.aktif_oyun_exe != exe)
                        if yeni_oturum:
                            self.aktif_oyun_pid = pid
                            self.aktif_oyun_exe = exe
                            self.oyun_acik_mi = True
                            cozulen_ad = self._oyun_oturum_adi_guncelle(pid, exe, zorla_yeni=True)
                            durum_degisti = True
                        elif not self.oyun_acik_mi:
                            self.oyun_acik_mi = True
                            durum_degisti = True
                            cozulen_ad = self.aktif_oyun_adi
                        else:
                            cozulen_ad = self.aktif_oyun_adi
                    if yeni_oturum:
                        kayit("oyun_oturum", f"Oyun algılandı: {exe} (PID: {pid}). Bonus aktif.", aralik=0)
                        self._son_algilama_kaydet("oyun", cozulen_ad)
                        self._oyun_durumu_kaydet(pid, exe)
                    elif cozulen_ad is None:
                        yeni_ad = self._oyun_oturum_adi_guncelle(pid, exe)
                        if yeni_ad is not None:
                            if self.son_algilama and self.son_algilama[0] == 'oyun':
                                self.son_algilama = ('oyun', yeni_ad, self.son_algilama[2])
                            durum_degisti = True

                    if on_plan_degisti and not durum_degisti:
                        self.menu_guncelle()
                else:
                    on_plan_degisti = self.aktif_oyun_on_planda
                    self.aktif_oyun_on_planda = False
                    if on_plan_degisti:
                        self.menu_guncelle()

                    if self.aktif_oyun_pid and surec_calisiyor_mu(self.aktif_oyun_pid, self.aktif_oyun_exe):
                        # Oyun arka planda veya küçültülmüş çalışmaya devam ediyor; oyun adı ve bonusu korunur
                        if self.aktif_oyun_adi is None:
                            yeni_ad = self._oyun_oturum_adi_guncelle(self.aktif_oyun_pid, self.aktif_oyun_exe)
                            if yeni_ad is not None:
                                if self.son_algilama and self.son_algilama[0] == 'oyun':
                                    self.son_algilama = ('oyun', yeni_ad, self.son_algilama[2])
                                durum_degisti = True
                    else:
                        if self.oyun_acik_mi or self.aktif_oyun_pid is not None:
                            kayit("oyun_oturum", f"Oyun kapandı: {self.aktif_oyun_exe or 'Bilinmeyen'}. Normal moda dönülüyor.", aralik=0)
                            with self._oyun_kilit:
                                self.oyun_acik_mi = False
                                self.aktif_oyun_pid = None
                                self.aktif_oyun_exe = None
                                self._oyun_oturum_adi_temizle()
                            durum_degisti = True
                            self._oyun_durumu_temizle()

                if durum_degisti:
                    self.menu_guncelle()
                    self.hemen_kontrol_et.set()
            except Exception:
                kayit("oyun_thread", "Oyun/Ders takip hatası", hata=True)
            time.sleep(3)

    # ---------------- ANA DÖNGÜ ----------------
    def dongu(self):
        while self.calisiyor:
            try:
                self.hemen_kontrol_et.clear()
                with self.gecis_kilit:
                    tur_id = self.gecis_id

                mevcut = self.mevcut_parlaklik_oku()
                if mevcut is not None:
                    self.son_okunan_parlaklik = mevcut
                menu_degisti = False

                with self.gecis_kilit:
                    if self.gecis_id != tur_id:
                        continue
                    # OSD joystick'iyle elle müdahale algılama
                    if (self.osd_baz_degeri is not None and mevcut is not None
                            and abs(mevcut - self.osd_baz_degeri) > 1):
                        self.manuel_bitis_zamani = datetime.now() + timedelta(minutes=MANUEL_KORUMA_DAKIKA)
                        self.secili_profil_adi = "Manuel Ayar"
                        self.secili_profil_degeri = mevcut
                        self.son_ayarlanan = mevcut
                        self.osd_baz_degeri = mevcut
                        menu_degisti = True

                baz_hedef, bulut, yagis, sicaklik, mod, online, ikon_tipi = self.hedef_parlaklik_hesapla()
                self.son_baz_hedef = baz_hedef

                with self.gecis_kilit:
                    if self.gecis_id != tur_id:
                        continue
                    simdi = datetime.now()
                    kalan_sn = (self.manuel_bitis_zamani - simdi).total_seconds() if self.manuel_bitis_zamani else 0.0
                    manuel_aktif = kalan_sn > 0
                    if not manuel_aktif:
                        if self.manuel_bitis_zamani is not None or self.secili_profil_adi is not None:
                            menu_degisti = True
                        self.manuel_bitis_zamani = None
                        self.secili_profil_adi = None
                        self.secili_profil_degeri = None
                    secili_ad = self.secili_profil_adi
                    secili_deger = self.secili_profil_degeri
                    kalan_dk = max(1, math.ceil(kalan_sn / 60.0)) if manuel_aktif else 0

                if menu_degisti:
                    self.menu_guncelle()

                self.kritik_hata = False
                self.ikon_guncelle(ikon_tipi, online=online)

                if manuel_aktif:
                    if secili_ad == "Oyun Modu":
                        hedef_profil, bonus = self.oyun_bonusu_hesapla(baz_hedef, online=online)
                        self.son_bonus_miktari = bonus
                        self.son_bonuslu_hedef = hedef_profil
                        etiket = self.t("etiket_oyun", bonus=bonus)
                    elif secili_deger is not None:
                        hedef_profil = secili_deger
                        self.son_bonus_miktari = 0
                        self.son_bonuslu_hedef = hedef_profil
                        etiket = profil_adi_cevir(secili_ad, dil=self.dil) if secili_ad else self.t("etiket_manuel")
                    else:
                        hedef_profil = mevcut if mevcut is not None else baz_hedef
                        self.son_bonus_miktari = 0
                        self.son_bonuslu_hedef = hedef_profil
                        etiket = self.t("etiket_manuel")

                    if online:
                        bilgi = self.t("tooltip_online_manuel", sicaklik=sicaklik, bulut=bulut, yagis=yagis, etiket=etiket, hedef=hedef_profil, kalan_dk=kalan_dk)
                    else:
                        bilgi = self.t("tooltip_offline_manuel", etiket=etiket, hedef=hedef_profil, kalan_dk=kalan_dk)

                    self.tooltip_guncelle(bilgi)
                    self.sinematik_gecis_yap(hedef_profil, gecis_id=tur_id, mevcut=mevcut, mevcut_okundu=True)
                else:
                    hedef, bonus, bilgi = self._otomatik_hedef_ve_tooltip_olustur(
                        baz_hedef, bulut, yagis, sicaklik, mod, online
                    )
                    self.son_bonus_miktari = bonus
                    self.son_bonuslu_hedef = hedef
                    self.tooltip_guncelle(bilgi)
                    self.sinematik_gecis_yap(hedef, gecis_id=tur_id, mevcut=mevcut, mevcut_okundu=True)

                self.menu_guncelle()

                with self.gecis_kilit:
                    bekle = (self.gecis_id == tur_id)
                    if bekle:
                        saat_ondalik = self.aktif_saat_ondalik()
                        bekleme_suresi = 180 if (23.4 <= saat_ondalik <= 24.0 or not self.api_verisi) else 240
                        if self.son_api_basarisiz is not None and self.dev_sim_hava is None:
                            kalan_api = 60 - (datetime.now() - self.son_api_basarisiz).total_seconds()
                            bekleme_suresi = min(bekleme_suresi, max(0.05, kalan_api))
                        if self.manuel_bitis_zamani is not None:
                            kalan_uyku = (self.manuel_bitis_zamani - datetime.now()).total_seconds()
                            bekleme_suresi = min(bekleme_suresi, max(0.05, kalan_uyku))
                        if self.osd_baz_degeri is None:
                            bekleme_suresi = min(bekleme_suresi, 15)
                        else:
                            bekleme_suresi = min(bekleme_suresi, OSD_KONTROL_SN)

                        dogum_v, batim_v = VARSAYILAN_DOGUM, VARSAYILAN_BATIM
                        if self.api_verisi and len(self.api_verisi) > 5:
                            dogum_v, batim_v = self.api_verisi[4], self.api_verisi[5]
                        b_bas = batim_v - 0.75
                        b_bit = batim_v + 0.5
                        for sinir in (dogum_v, b_bas, b_bit):
                            if saat_ondalik < sinir:
                                kalan_sn = (sinir - saat_ondalik) * 3600.0
                                if 0 < kalan_sn <= bekleme_suresi:
                                    bekleme_suresi = min(bekleme_suresi, max(1.0, kalan_sn))
                if bekle:
                    self.hemen_kontrol_et.wait(timeout=bekleme_suresi)

            except Exception:
                self.kritik_hata = True
                try:
                    self.ikon_durumu_yenile()
                except Exception:
                    pass
                kayit("dongu", "Ana döngü hatası, servis devam ediyor", hata=True, aralik=60)
                time.sleep(5)

    # ---------------- PROFİL VE GELİŞTİRİCİ AKSİYONLARI ----------------
    def profil_sec(self, ad, deger):
        def _handler(icon, item):
            with self.gecis_kilit:
                self.gecis_id += 1
                self.gecis_iptal.set()
                self.secili_profil_adi = ad
                self.secili_profil_degeri = deger
                self.osd_baz_degeri = None
                self.manuel_bitis_zamani = datetime.now() + timedelta(minutes=60)
            self.menu_guncelle()
            self.ikon_durumu_yenile()
            self.hemen_kontrol_et.set()
        return _handler

    def dev_ikon_sec(self, kod):
        def _handler(icon, item):
            self.dev_zorla_ikon = kod
            self.menu_guncelle()
            if kod:
                self.ikon_guncelle(kod)
            else:
                self.ikon_durumu_yenile()
                self.hemen_kontrol_et.set()
        return _handler

    def dev_saat_sec(self, saat_degeri):
        def _handler(icon, item):
            with self.gecis_kilit:
                self.gecis_id += 1
                self.gecis_iptal.set()
                self.dev_sim_saat = saat_degeri
                self.manuel_bitis_zamani = None
                self.secili_profil_adi = None
                self.secili_profil_degeri = None
                self.osd_baz_degeri = None
            self.menu_guncelle()
            self.ikon_durumu_yenile()
            self.hemen_kontrol_et.set()
        return _handler

    def dev_hava_sec(self, veri):
        def _handler(icon, item):
            with self.gecis_kilit:
                self.gecis_id += 1
                self.gecis_iptal.set()
                self.dev_sim_hava = veri
                self.manuel_bitis_zamani = None
                self.secili_profil_adi = None
                self.secili_profil_degeri = None
                self.osd_baz_degeri = None
            self.menu_guncelle()
            self.ikon_durumu_yenile()
            self.hemen_kontrol_et.set()
        return _handler

    def dev_gecis_testi(self, icon, item):
        def _test():
            okunan = self.mevcut_parlaklik_oku()
            baslangic = 65 if okunan is None else okunan
            hedef = 85 if baslangic < 75 else 60
            with self.gecis_kilit:
                self.gecis_id += 1
                test_id = self.gecis_id
            self.sinematik_gecis_yap(hedef, gecis_id=test_id)
            if self.hemen_kontrol_et.wait(timeout=0.6):
                return
            with self.gecis_kilit:
                if self.gecis_id != test_id:
                    return
            self.sinematik_gecis_yap(baslangic, gecis_id=test_id)
        threading.Thread(target=_test, daemon=True).start()

    def dev_durum_raporu(self, icon=None, item=None):
        def _goster():
            mevcut = self.mevcut_parlaklik_oku()
            hedef, bulut, yagis, sicaklik, mod, online, ikon_tipi = self.hedef_parlaklik_hesapla(salt_okunur=True)
            _, _, _, _, dogum, batim, _ = self.hava_durumu_getir(salt_okunur=True)
            d_saat = f"{int(dogum):02d}:{int((dogum%1)*60):02d}"
            b_saat = f"{int(batim):02d}:{int((batim%1)*60):02d}"
            saat_sim = f"{self.dev_sim_saat:.2f}" if self.dev_sim_saat is not None else self.t("durum_gercek_zaman")
            hava_sim = self.dev_sim_hava[5] if self.dev_sim_hava else self.t("durum_canli_api")

            durum_str = self.t("durum_aktif") if self.oyun_acik_mi else self.t("durum_aktif_degil")
            konum_str = self.t("durum_on_plan") if self.aktif_oyun_on_planda else (self.t("durum_arka_plan") if self.oyun_acik_mi else "-")
            gorunen_oyun = self.aktif_oyun_gorunen_adi()
            exe_str = f" - {gorunen_oyun}" if gorunen_oyun else ""
            bonus_str = f"+%{self.son_bonus_miktari}" if self.oyun_acik_mi else self.t("durum_uygulanmiyor")
            baglanti_str = self.t("durum_cevrimici") if online else self.t("durum_cevrimdisi")
            profil_str = profil_adi_cevir(self.secili_profil_adi, dil=self.dil) if self.secili_profil_adi else self.t("profil_adi_yok")
            mod_yerel = mod_metni_cevir(mod, dil=self.dil)
            simge_str = self.dev_zorla_ikon or self.t("profil_otomatik")

            rapor = (
                f"{self.t('rapor_bolum_donanim')}\n"
                f"{self.t('rapor_mevcut_donanim', mevcut=mevcut)}\n"
                f"{self.t('rapor_baz_hedef', hedef=hedef, mod=mod_yerel)}\n"
                f"{self.t('rapor_aktif_profil', profil=profil_str)}\n"
                f"{self.t('rapor_oyun_durumu', durum=durum_str, konum=konum_str, exe=exe_str)}\n"
                f"{self.t('rapor_oyun_bonusu', bonus=bonus_str)}\n\n"
                f"{self.t('rapor_bolum_meteoroloji')}\n"
                f"{self.t('rapor_baglanti', baglanti=baglanti_str)}\n"
                f"{self.t('rapor_hava_detay', sicaklik=sicaklik, bulut=bulut, yagis=yagis)}\n"
                f"{self.t('rapor_gun_saatleri', dogum=d_saat, batim=b_saat)}\n"
                f"{self.t('rapor_aktif_simge', ikon=self.mevcut_ikon_tipi, rozet=self.mevcut_durum_rozeti or 'otomatik')}\n\n"
                f"{self.t('rapor_bolum_dev')}\n"
                f"{self.t('rapor_saat_modu', saat_sim=saat_sim)}\n"
                f"{self.t('rapor_hava_modu', hava_sim=hava_sim)}\n"
                f"{self.t('rapor_zorlanan_simge', simge=simge_str)}"
            )
            user32.MessageBoxW(None, rapor, self.t("msg_baslik_rapor"), 0x00000040)
        threading.Thread(target=_goster, daemon=True).start()

    def dev_log_ac(self, icon, item):
        try:
            if not os.path.exists(LOG_YOLU):
                with open(LOG_YOLU, "w", encoding="utf-8") as f:
                    f.write("Henüz kaydedilmiş bir hata yok.\n")
            os.startfile(LOG_YOLU)
        except Exception:
            pass

    def dev_sifirla(self, icon=None, item=None):
        with self.gecis_kilit:
            self.dev_zorla_ikon = None
            self.dev_sim_saat = None
            self.dev_sim_hava = None
            self.secili_profil_adi = None
            self.secili_profil_degeri = None
            self.manuel_bitis_zamani = None
            self.osd_baz_degeri = None
        if self._gecici_onizleme_aktif:
            self.gecici_onizlemeden_don()
        self.otomatige_don()

    def verileri_guncelle(self):
        with self.gecis_kilit:
            self.yenile_iste = True
        self.hemen_kontrol_et.set()

    def menu_verileri_guncelle(self, icon=None, item=None):
        self.verileri_guncelle()

    simdi_verileri_guncelle = menu_verileri_guncelle

    def simdi_otomatige_don(self, icon, item):
        self.otomatige_don()

    def bir_saat_duraklat(self, icon, item):
        with self.gecis_kilit:
            self.gecis_id += 1
            baslangic_id = self.gecis_id
            self.gecis_iptal.set()
            self.secili_profil_adi = "Duraklatıldı"
            self.manuel_bitis_zamani = datetime.now() + timedelta(minutes=60)
            self.osd_baz_degeri = None

        with self.monitor_kilit:
            mevcut = self.mevcut_parlaklik_oku()
            with self.gecis_kilit:
                if self.gecis_id == baslangic_id:
                    self.gecis_id += 1
                    hedef = mevcut if mevcut is not None else self.son_ayarlanan
                    self.secili_profil_adi = "Duraklatıldı"
                    self.secili_profil_degeri = hedef
                    if hedef is not None:
                        self.son_ayarlanan = hedef
                        self.osd_baz_degeri = hedef
                    self.manuel_bitis_zamani = datetime.now() + timedelta(minutes=60)

        self.menu_guncelle()
        self.ikon_durumu_yenile()
        self.hemen_kontrol_et.set()

    def kapat(self, icon, item):
        with self.gecis_kilit:
            self.calisiyor = False
            self.gecis_id += 1
            self.gecis_iptal.set()
        self.hemen_kontrol_et.set()
        self._onizleme_kapat_event.set()
        icon.stop()

    # ---------------- ÇEVİRİ VE DİL DESTEĞİ ----------------
    def t(self, _anahtar_, varsayilan=None, **kwargs):
        """Uygulamanın aktif diline göre merkezi çeviri döndürür."""
        return ceviri(_anahtar_, dil=self.dil, varsayilan=varsayilan, **kwargs)

    def ceviri(self, _anahtar_, varsayilan=None, **kwargs):
        """t() metoduna eşanlamlı yardımcı fonksiyon."""
        return self.t(_anahtar_, varsayilan=varsayilan, **kwargs)

    def dil_degistir(self, yeni_dil):
        """Aktif uygulama dilini değiştirir, ayarları kaydeder ve menüyü anında yeniler."""
        if yeni_dil not in DIL_DESTEGI:
            return
        with self.gecis_kilit:
            self.dil = yeni_dil
            self.ayarlar["dil"] = yeni_dil
        kaydedildi = ayar_kaydet({"dil": yeni_dil}, dosya_yolu=self.ayarlar_yolu)
        if not kaydedildi:
            kayit("dil_kaydet", f"Ayar dosyasına dil ({yeni_dil}) kaydedilemedi: {self.ayarlar_yolu}", hata=True, aralik=0)
        if self.ikon:
            try:
                self.ikon.menu = self.menu_olustur()
                self.menu_guncelle()
            except Exception:
                kayit("dil", "Dil menüsü güncellenemedi", hata=True)
        self._tooltip_dil_yenile()

    def _tooltip_dil_yenile(self):
        """Dil değiştiğinde tepsi ipucu metnini mevcut verilerle anında yeniler."""
        if not self.ikon:
            return
        try:
            hedef, bulut, yagis, sicaklik, mod, online, ikon_tipi = self.hedef_parlaklik_hesapla(salt_okunur=True)
            with self.gecis_kilit:
                manuel_aktif = (self.manuel_bitis_zamani is not None and datetime.now() < self.manuel_bitis_zamani)
                secili_ad = self.secili_profil_adi
                secili_deger = self.secili_profil_degeri
                kalan_dk = max(1, math.ceil((self.manuel_bitis_zamani - datetime.now()).total_seconds() / 60.0)) if manuel_aktif else 0

            if manuel_aktif:
                if secili_ad == "Oyun Modu":
                    hedef_profil, bonus = self.oyun_bonusu_hesapla(hedef, online=online)
                    etiket = self.t("etiket_oyun", bonus=bonus)
                elif secili_deger is not None:
                    hedef_profil = secili_deger
                    etiket = profil_adi_cevir(secili_ad, dil=self.dil) or self.t("etiket_manuel")
                else:
                    hedef_profil = hedef
                    etiket = self.t("etiket_manuel")

                if online:
                    bilgi = self.t("tooltip_online_manuel", sicaklik=sicaklik, bulut=bulut, yagis=yagis, etiket=etiket, hedef=hedef_profil, kalan_dk=kalan_dk)
                else:
                    bilgi = self.t("tooltip_offline_manuel", etiket=etiket, hedef=hedef_profil, kalan_dk=kalan_dk)
            else:
                _, _, bilgi = self._otomatik_hedef_ve_tooltip_olustur(
                    hedef, bulut, yagis, sicaklik, mod, online
                )

            self.tooltip_guncelle(bilgi)
        except Exception:
            pass

    # ---------------- TEPSİ MENÜSÜ DURUM METİNLERİ ----------------
    def _menu_oyun_durum_metni(self):
        if self.oyun_acik_mi and self.aktif_oyun_on_planda:
            gorunen = self.aktif_oyun_gorunen_adi()
            ad = f" ({gorunen})" if gorunen else ""
            return self.t("menu_oyun_aktif_on_plan", exe=ad)
        if self.ders_acik_mi:
            detay = f" ({self.aktif_ders_detay})" if self.aktif_ders_detay else ""
            return self.t("menu_ders_durum_aktif_on_plan", exe=detay)
        if self.oyun_acik_mi:
            gorunen = self.aktif_oyun_gorunen_adi()
            ad = f" ({gorunen})" if gorunen else ""
            return self.t("menu_oyun_aktif_arka_plan", exe=ad)
        return self.t("menu_oyun_pasif")

    def _menu_oyun_bonusu_metni(self):
        if self.oyun_acik_mi and self.aktif_oyun_on_planda:
            b = self.son_bonus_miktari
            if not b:
                baz = self.son_baz_hedef if self.son_baz_hedef is not None else 70
                b = self.oyun_bonusu_hesapla(baz)[1]
            return self.t("menu_oyun_bonusu_aktif", bonus=b)
        if self.ders_acik_mi:
            b = self.son_bonus_miktari
            if not b:
                baz = self.son_baz_hedef if self.son_baz_hedef is not None else 70
                b = self.ders_bonusu_hesapla(baz)[1]
            return self.t("menu_ders_bonusu_aktif", bonus=b)
        if self.oyun_acik_mi:
            b = self.son_bonus_miktari
            if not b:
                baz = self.son_baz_hedef if self.son_baz_hedef is not None else 70
                b = self.oyun_bonusu_hesapla(baz)[1]
            return self.t("menu_oyun_bonusu_aktif", bonus=b)
        return self.t("menu_oyun_bonusu_pasif")

    def _menu_temel_hedef_metni(self):
        baz = self.son_baz_hedef if self.son_baz_hedef is not None else 70
        return self.t("menu_temel_hedef", hedef=baz)

    def _menu_bonuslu_hedef_metni(self):
        if self.oyun_acik_mi and self.aktif_oyun_on_planda:
            b_hedef = self.son_bonuslu_hedef
            if b_hedef is not None:
                return self.t("menu_bonuslu_hedef", hedef=b_hedef)
            baz = self.son_baz_hedef if self.son_baz_hedef is not None else 70
            online = self.cevrimici_mi() if (self.api_verisi is not None or self.son_api_basarisiz is not None) else True
            calc, _ = self.oyun_bonusu_hesapla(baz, online=online)
            return self.t("menu_bonuslu_hedef", hedef=calc)
        if self.ders_acik_mi:
            b_hedef = self.son_bonuslu_hedef
            if b_hedef is not None:
                return self.t("menu_ders_bonuslu_hedef", hedef=b_hedef)
            baz = self.son_baz_hedef if self.son_baz_hedef is not None else 70
            online = self.cevrimici_mi() if (self.api_verisi is not None or self.son_api_basarisiz is not None) else True
            calc, _ = self.ders_bonusu_hesapla(baz, online=online)
            return self.t("menu_ders_bonuslu_hedef", hedef=calc)
        if self.oyun_acik_mi:
            b_hedef = self.son_bonuslu_hedef
            if b_hedef is not None:
                return self.t("menu_bonuslu_hedef", hedef=b_hedef)
            baz = self.son_baz_hedef if self.son_baz_hedef is not None else 70
            online = self.cevrimici_mi() if (self.api_verisi is not None or self.son_api_basarisiz is not None) else True
            calc, _ = self.oyun_bonusu_hesapla(baz, online=online)
            return self.t("menu_bonuslu_hedef", hedef=calc)
        baz = self.son_baz_hedef if self.son_baz_hedef is not None else 70
        return self.t("menu_hedef_parlaklik", hedef=baz)


    def _menu_monitor_parlaklik_metni(self):
        okunan = self.son_okunan_parlaklik
        if okunan is not None:
            return self.t("menu_monitor_parlaklik", parlaklik=okunan)
        return self.t("menu_monitor_parlaklik_okunamadi")

    def menu_olustur(self):
        """Aktif dile göre sistem tepsisi menüsünü eksiksiz olarak oluşturur."""
        profiller_menusu = pystray.Menu(
            pystray.MenuItem(self.t("profil_otomatik"), self.simdi_otomatige_don, checked=lambda item: self.manuel_bitis_zamani is None and self.secili_profil_adi is None),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self.t("profil_gunes"), self.profil_sec("Güneş", 85), checked=lambda item: self.secili_profil_adi == "Güneş"),
            pystray.MenuItem(self.t("profil_gunduz"), self.profil_sec("Gündüz", 75), checked=lambda item: self.secili_profil_adi == "Gündüz"),
            pystray.MenuItem(self.t("profil_bulutlu"), self.profil_sec("Bulutlu", 71), checked=lambda item: self.secili_profil_adi == "Bulutlu"),
            pystray.MenuItem(self.t("profil_sabah"), self.profil_sec("Sabah", 65), checked=lambda item: self.secili_profil_adi == "Sabah"),
            pystray.MenuItem(self.t("profil_gece"), self.profil_sec("Gece", 65), checked=lambda item: self.secili_profil_adi == "Gece"),
            pystray.MenuItem(self.t("profil_derin_gece"), self.profil_sec("Derin Gece", 60), checked=lambda item: self.secili_profil_adi == "Derin Gece"),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self.t("profil_oyun"), self.profil_sec("Oyun Modu", None), checked=lambda item: self.secili_profil_adi == "Oyun Modu")
        )

        dil_menusu = pystray.Menu(
            pystray.MenuItem(self.t("menu_dil_tr"), lambda icon, item: self.dil_degistir("tr"), checked=lambda item: self.dil == "tr"),
            pystray.MenuItem(self.t("menu_dil_en"), lambda icon, item: self.dil_degistir("en"), checked=lambda item: self.dil == "en"),
        )

        dev_ikon_menusu = pystray.Menu(
            pystray.MenuItem(self.t("dev_ikon_otomatik"), self.dev_ikon_sec(None), checked=lambda item: self.dev_zorla_ikon is None),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self.t("dev_ikon_gun_dogumu"), self.dev_ikon_sec("gun_dogumu"), checked=lambda item: self.dev_zorla_ikon == "gun_dogumu"),
            pystray.MenuItem(self.t("dev_ikon_gunduz_acik"), self.dev_ikon_sec("gunduz_acik"), checked=lambda item: self.dev_zorla_ikon == "gunduz_acik"),
            pystray.MenuItem(self.t("dev_ikon_peak_gunes"), self.dev_ikon_sec("peak_gunes"), checked=lambda item: self.dev_zorla_ikon == "peak_gunes"),
            pystray.MenuItem(self.t("dev_ikon_gun_batimi"), self.dev_ikon_sec("gun_batimi"), checked=lambda item: self.dev_zorla_ikon == "gun_batimi"),
            pystray.MenuItem(self.t("dev_ikon_gece_acik"), self.dev_ikon_sec("gece_acik"), checked=lambda item: self.dev_zorla_ikon == "gece_acik"),
            pystray.MenuItem(self.t("dev_ikon_derin_gece"), self.dev_ikon_sec("derin_gece"), checked=lambda item: self.dev_zorla_ikon == "derin_gece"),
            pystray.MenuItem(self.t("dev_ikon_sabah"), self.dev_ikon_sec("sabah"), checked=lambda item: self.dev_zorla_ikon == "sabah"),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self.t("dev_ikon_parcali_bulutlu_gunduz"), self.dev_ikon_sec("parcali_bulutlu_gunduz"), checked=lambda item: self.dev_zorla_ikon == "parcali_bulutlu_gunduz"),
            pystray.MenuItem(self.t("dev_ikon_gun_batimi_parcali_bulutlu"), self.dev_ikon_sec("gun_batimi_parcali_bulutlu"), checked=lambda item: self.dev_zorla_ikon == "gun_batimi_parcali_bulutlu"),
            pystray.MenuItem(self.t("dev_ikon_parcali_bulutlu_gece"), self.dev_ikon_sec("parcali_bulutlu_gece"), checked=lambda item: self.dev_zorla_ikon == "parcali_bulutlu_gece"),
            pystray.MenuItem(self.t("dev_ikon_bulutlu"), self.dev_ikon_sec("bulutlu"), checked=lambda item: self.dev_zorla_ikon == "bulutlu"),
            pystray.MenuItem(self.t("dev_ikon_sisli"), self.dev_ikon_sec("sisli"), checked=lambda item: self.dev_zorla_ikon == "sisli"),
            pystray.MenuItem(self.t("dev_ikon_yagmurlu"), self.dev_ikon_sec("yagmurlu"), checked=lambda item: self.dev_zorla_ikon == "yagmurlu"),
            pystray.MenuItem(self.t("dev_ikon_gun_batimi_yagmurlu"), self.dev_ikon_sec("gun_batimi_yagmurlu"), checked=lambda item: self.dev_zorla_ikon == "gun_batimi_yagmurlu"),
            pystray.MenuItem(self.t("dev_ikon_gece_yagmurlu"), self.dev_ikon_sec("gece_yagmurlu"), checked=lambda item: self.dev_zorla_ikon == "gece_yagmurlu"),
            pystray.MenuItem(self.t("dev_ikon_karli"), self.dev_ikon_sec("karli"), checked=lambda item: self.dev_zorla_ikon == "karli"),
            pystray.MenuItem(self.t("dev_ikon_gun_batimi_karli"), self.dev_ikon_sec("gun_batimi_karli"), checked=lambda item: self.dev_zorla_ikon == "gun_batimi_karli"),
            pystray.MenuItem(self.t("dev_ikon_gece_karli"), self.dev_ikon_sec("gece_karli"), checked=lambda item: self.dev_zorla_ikon == "gece_karli"),
            pystray.MenuItem(self.t("dev_ikon_firtina"), self.dev_ikon_sec("firtina"), checked=lambda item: self.dev_zorla_ikon == "firtina"),
            pystray.MenuItem(self.t("dev_ikon_gun_batimi_firtina"), self.dev_ikon_sec("gun_batimi_firtina"), checked=lambda item: self.dev_zorla_ikon == "gun_batimi_firtina"),
            pystray.MenuItem(self.t("dev_ikon_gece_firtina"), self.dev_ikon_sec("gece_firtina"), checked=lambda item: self.dev_zorla_ikon == "gece_firtina"),
            pystray.MenuItem(self.t("dev_ikon_cevrimdisi"), self.dev_ikon_sec("cevrimdisi"), checked=lambda item: self.dev_zorla_ikon == "cevrimdisi")
        )

        dev_saat_menusu = pystray.Menu(
            pystray.MenuItem(self.t("dev_saat_gercek"), self.dev_saat_sec(None), checked=lambda item: self.dev_sim_saat is None),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self.t("dev_saat_0300"), self.dev_saat_sec(3.0), checked=lambda item: self.dev_sim_saat == 3.0),
            pystray.MenuItem(self.t("dev_saat_0830"), self.dev_saat_sec(8.5), checked=lambda item: self.dev_sim_saat == 8.5),
            pystray.MenuItem(self.t("dev_saat_1245"), self.dev_saat_sec(12.75), checked=lambda item: self.dev_sim_saat == 12.75),
            pystray.MenuItem(self.t("dev_saat_1530"), self.dev_saat_sec(15.5), checked=lambda item: self.dev_sim_saat == 15.5),
            pystray.MenuItem(self.t("dev_saat_1815"), self.dev_saat_sec(18.25), checked=lambda item: self.dev_sim_saat == 18.25),
            pystray.MenuItem(self.t("dev_saat_2130"), self.dev_saat_sec(21.5), checked=lambda item: self.dev_sim_saat == 21.5),
            pystray.MenuItem(self.t("dev_saat_2345"), self.dev_saat_sec(23.75), checked=lambda item: self.dev_sim_saat == 23.75)
        )

        dev_hava_menusu = pystray.Menu(
            pystray.MenuItem(self.t("dev_hava_canli"), self.dev_hava_sec(None), checked=lambda item: self.dev_sim_hava is None),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self.t("dev_hava_acik_ilik"), self.dev_hava_sec((True, 0, 0.0, 20.0, 0, "Açık 20°C")), checked=lambda item: bool(self.dev_sim_hava and self.dev_sim_hava[5] == "Açık 20°C")),
            pystray.MenuItem(self.t("dev_hava_kavurucu_gunes"), self.dev_hava_sec((True, 0, 0.0, 30.0, 0, "Sıcak 30°C")), checked=lambda item: bool(self.dev_sim_hava and self.dev_sim_hava[5] == "Sıcak 30°C")),
            pystray.MenuItem(self.t("dev_hava_kapali_bulutlu"), self.dev_hava_sec((True, 85, 0.0, 15.0, 3, "Bulutlu")), checked=lambda item: bool(self.dev_sim_hava and self.dev_sim_hava[5] == "Bulutlu")),
            pystray.MenuItem(self.t("dev_hava_yagmurlu"), self.dev_hava_sec((True, 95, 3.5, 13.0, 63, "Yağmurlu")), checked=lambda item: bool(self.dev_sim_hava and self.dev_sim_hava[5] == "Yağmurlu")),
            pystray.MenuItem(self.t("dev_hava_kar_yagisi"), self.dev_hava_sec((True, 95, 2.5, 0.0, 73, "Kar Yağışlı")), checked=lambda item: bool(self.dev_sim_hava and self.dev_sim_hava[5] == "Kar Yağışlı")),
            pystray.MenuItem(self.t("dev_hava_kar_saganagi"), self.dev_hava_sec((True, 100, 4.0, -2.0, 85, "Kar Sağanağı")), checked=lambda item: bool(self.dev_sim_hava and self.dev_sim_hava[5] == "Kar Sağanağı")),
            pystray.MenuItem(self.t("dev_hava_firtina"), self.dev_hava_sec((True, 100, 5.0, 14.0, 95, "Fırtına")), checked=lambda item: bool(self.dev_sim_hava and self.dev_sim_hava[5] == "Fırtına")),
            pystray.MenuItem(self.t("dev_hava_offline"), self.dev_hava_sec((False, 0, 0.0, 0.0, 0, "Offline")), checked=lambda item: bool(self.dev_sim_hava and self.dev_sim_hava[5] == "Offline"))
        )

        gelistirici_menusu = pystray.Menu(
            pystray.MenuItem(self.t("dev_menu_ikon_onizleme"), self.menu_ikon_onizleme_ac),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self.t("dev_menu_simge_testi"), dev_ikon_menusu),
            pystray.MenuItem(self.t("dev_menu_saat_sim"), dev_saat_menusu),
            pystray.MenuItem(self.t("dev_menu_hava_sim"), dev_hava_menusu),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self.t("dev_menu_gecis_testi"), self.dev_gecis_testi),
            pystray.MenuItem(self.t("dev_menu_durum_raporu"), self.dev_durum_raporu),
            pystray.MenuItem(self.t("dev_menu_log_ac"), self.dev_log_ac),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self.t("dev_menu_sifirla"), self.dev_sifirla)
        )

        return pystray.Menu(
            pystray.MenuItem(self.t("menu_verileri_guncelle"), self.menu_verileri_guncelle),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(lambda it: self._menu_oyun_durum_metni(), None, enabled=False),
            pystray.MenuItem(lambda it: self._menu_son_algilama_metni(), None, enabled=False),
            pystray.MenuItem(lambda it: self._menu_oyun_bonusu_metni(), None, enabled=False),
            pystray.MenuItem(lambda it: self._menu_temel_hedef_metni(), None, enabled=False),
            pystray.MenuItem(lambda it: self._menu_bonuslu_hedef_metni(), None, enabled=False),
            pystray.MenuItem(lambda it: self._menu_monitor_parlaklik_metni(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self.t("menu_profiller"), profiller_menusu),
            pystray.MenuItem(self.t("menu_dil"), dil_menusu),
            pystray.MenuItem(self.t("menu_duraklat"), self.bir_saat_duraklat),
            pystray.MenuItem(self.t("menu_gelistirici"), gelistirici_menusu),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(self.t("menu_cikis"), self.kapat)
        )

    def baslat(self):
        menu = self.menu_olustur()
        anahtar, baslangic_hava, baslangic_rozet = self.ikon_durum_anahtari_olustur()
        self.mevcut_ikon_tipi = baslangic_hava
        self.mevcut_durum_rozeti = baslangic_rozet
        self.mevcut_ikon_anahtari = anahtar
        self._tepsi_hazir = threading.Event()
        self._ilk_tepsi_cizildi = False
        baslangic_resim = self.ikon_olustur(baslangic_hava, rozet_kodu=baslangic_rozet, boyut=64)
        self.ikon = pystray.Icon("XG27ACS", baslangic_resim, self.t("tooltip_baslatiliyor"), menu)

        def _tepsi_setup(icon):
            try:
                icon.visible = True
            except Exception as e:
                kayit("tepsi_setup", f"Tepsi görünür yapılırken hata: {e}", hata=True)
            self._tepsi_hazir.set()
            if hasattr(icon, "_message_handlers") and isinstance(icon._message_handlers, dict):
                try:
                    from pystray._util import win32 as pystray_win32
                    eski_handler = icon._message_handlers.get(pystray_win32.WM_TASKBARCREATED)
                    def _taskbar_yenilendi(wparam, lparam):
                        if eski_handler:
                            eski_handler(wparam, lparam)
                        try:
                            if self.ikon is not None and not self._gecici_onizleme_aktif:
                                self.ikon.icon = self.ikon_olustur(self.mevcut_ikon_tipi, rozet_kodu=self.mevcut_durum_rozeti, boyut=64)
                        except Exception:
                            pass
                    icon._message_handlers[pystray_win32.WM_TASKBARCREATED] = _taskbar_yenilendi
                except Exception:
                    pass
            for _ in range(3):
                try:
                    if self.ikon is not None and not self._gecici_onizleme_aktif:
                        self.ikon.icon = self.ikon_olustur(self.mevcut_ikon_tipi, rozet_kodu=self.mevcut_durum_rozeti, boyut=64)
                    self._ilk_tepsi_cizildi = True
                    break
                except Exception:
                    time.sleep(0.05)

        threading.Thread(target=self.dongu, daemon=True).start()
        threading.Thread(target=self.dis_yenileme_dinleyici, daemon=True).start()
        threading.Thread(target=self.oyun_takip_thread, daemon=True).start()
        if self.kisayol_etkin:
            threading.Thread(target=self.guvenli_mouse_dinleyici, daemon=True).start()

        try:
            try:
                self.ikon.run(setup=_tepsi_setup)
            except TypeError:
                _tepsi_setup(self.ikon)
                self.ikon.run()
        except Exception as e:
            kayit("tepsi_calisma", f"Sistem tepsisi beklenmeyen bir hatayla sonlandı: {e}", hata=True, aralik=0)
            try:
                mesaj = self.t("msg_baslatma_hatasi", hata=e)
                user32.MessageBoxW(None, mesaj, self.t("msg_baslik_hata"), 0x00000010 | 0x00010000)
            except Exception:
                pass
        finally:
            global mutex_handle, refresh_event_handle
            mutex_handle = _handle_guvenli_kapat(mutex_handle)
            refresh_event_handle = _handle_guvenli_kapat(refresh_event_handle)


if __name__ == "__main__":
    tek_ornek_denetimi()
    app = ParlaklikOtomasyonu()
    try:
        app.baslat()
    finally:
        sys.exit(0)
