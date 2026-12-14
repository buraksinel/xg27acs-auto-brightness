"""
XG27ACS Akıllı Parlaklık — Win32 COM IShellLinkW ve Masaüstü Kısayol Yönetim Modülü
Bu modül Windows Shell ve IShellLinkW / IPersistFile COM arayüzleri üzerinden
kısayol (.lnk) okuma, oluşturma ve dinamik ikon güncelleme işlemlerini yönetir.
"""

import os
import sys
import ctypes
import logging
from ctypes import wintypes


def kayit(anahtar, mesaj, **kwargs):
    """Test ve çalışma zamanında xg27acs_servis.kayit fonksiyonuna dinamik köprü sağlar."""
    for mod_ad in ("xg27acs_servis", "xg27acs_servis_test", "xg27acs_tek_ornek_test"):
        m = sys.modules.get(mod_ad)
        if m and hasattr(m, "kayit"):
            return m.kayit(anahtar, mesaj, **kwargs)
    logging.warning(f"[{anahtar}] {mesaj}")

ole32 = ctypes.WinDLL("ole32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

try:
    ole32.CoInitialize.argtypes = (ctypes.c_void_p,)
    ole32.CoInitialize.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = ()
    ole32.CoUninitialize.restype = None
    ole32.CoCreateInstance.argtypes = (ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p)
    ole32.CoCreateInstance.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
    ole32.CoTaskMemFree.restype = None

    shell32.SHGetKnownFolderPath.argtypes = (ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p))
    shell32.SHGetKnownFolderPath.restype = ctypes.c_long
    shell32.SHGetFolderPathW.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR)
    shell32.SHGetFolderPathW.restype = ctypes.c_long
    shell32.SHChangeNotify.argtypes = (ctypes.c_long, wintypes.UINT, wintypes.LPCWSTR, wintypes.LPCWSTR)
    shell32.SHChangeNotify.restype = None
    shell32.SHQueryUserNotificationState.argtypes = (ctypes.POINTER(ctypes.c_int),)
    shell32.SHQueryUserNotificationState.restype = ctypes.c_long
except Exception:
    pass

class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8),
    ]

    def __init__(self, d1, d2, d3, *d4):
        super().__init__(d1, d2, d3, (wintypes.BYTE * 8)(*d4))


FOLDERID_Desktop = GUID(0xB4BFCC3A, 0xDB2C, 0x424C, 0xB0, 0x29, 0x7F, 0xE9, 0x9A, 0x87, 0xC6, 0x41)
CLSID_ShellLink = GUID(0x00021401, 0x0000, 0x0000, 0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46)
IID_IShellLinkW = GUID(0x000214F9, 0x0000, 0x0000, 0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46)
IID_IPersistFile = GUID(0x0000010B, 0x0000, 0x0000, 0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46)
SHCNE_UPDATEITEM = 0x00002000
SHCNE_ASSOCCHANGED = 0x08000000
SHCNF_PATHW = 0x0005
SHCNF_FLUSHNOWAIT = 0x2000
SHCNF_IDLIST = 0x0000

CLSCTX_INPROC_SERVER = 1
RPC_E_CHANGED_MODE = -2147417850  # 0x80010106
STGM_READ = 0x00000000
STGM_READWRITE = 0x00000002
STGM_SHARE_DENY_NONE = 0x00000040

def _get_shell32():
    """Testlerde xg27acs_servis modülü üzerinde shell32 patch yapılmışsa öncelikle onu çözer."""
    for mod_ad in ("xg27acs_servis", "xg27acs_servis_test", "xg27acs_tek_ornek_test"):
        m = sys.modules.get(mod_ad)
        if m and hasattr(m, "shell32"):
            return m.shell32
    return shell32


def _get_ole32():
    """Testlerde xg27acs_servis modülü üzerinde ole32 patch yapılmışsa öncelikle onu çözer."""
    for mod_ad in ("xg27acs_servis", "xg27acs_servis_test", "xg27acs_tek_ornek_test"):
        m = sys.modules.get(mod_ad)
        if m and hasattr(m, "ole32"):
            return m.ole32
    return ole32

def _get_com_shell_link_ac():
    """Testlerde xg27acs_servis modülü üzerinde _com_shell_link_ac patch yapılmışsa öncelikle onu çözer."""
    for mod_ad in ("xg27acs_servis", "xg27acs_servis_test", "xg27acs_tek_ornek_test"):
        m = sys.modules.get(mod_ad)
        if m and hasattr(m, "_com_shell_link_ac"):
            return m._com_shell_link_ac
    return _com_shell_link_ac

def gercek_masaustu_klasoru_bul():
    """Windows Known Folder / Shell API üzerinden gerçek (veya yönlendirilmiş) masaüstü dizinini döndürür."""
    try:
        ptr = ctypes.c_void_p()
        s32 = _get_shell32()
        hr = s32.SHGetKnownFolderPath(ctypes.byref(FOLDERID_Desktop), 0, None, ctypes.byref(ptr))
        if hr == 0 and ptr.value:
            try:
                yol = ctypes.wstring_at(ptr.value)
                if yol:
                    return os.path.normpath(yol)
            finally:
                _get_ole32().CoTaskMemFree(ptr)
    except Exception:
        pass
    try:
        buf = ctypes.create_unicode_buffer(520)
        if _get_shell32().SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value:
            return os.path.normpath(buf.value)
    except Exception:
        pass
    return os.path.normpath(os.path.join(os.path.expanduser("~"), "Desktop"))


class _ComShellLinkContext:
    """
    IShellLinkW ve IPersistFile COM arayüzleri ve iş parçacığı apartman yaşam döngüsü yöneticisi.
    Geriye dönük tam uyumluluk için (psl, ppf, vtable_sl, vtable_pf) 4'lü demeti gibi davranır,
    ayrıca bağlam yöneticisi (with) ve release() metodu sunar.
    """
    def __init__(self, psl, ppf, vtable_sl, vtable_pf, co_init_success=True):
        self.psl = psl
        self.ppf = ppf
        self.vtable_sl = vtable_sl
        self.vtable_pf = vtable_pf
        self.co_init_success = co_init_success
        self._released = False

    def release(self):
        """COM arayüzlerini serbest bırakır ve başlatılmış apartmanı dengeli biçimde kapatır."""
        if self._released:
            return
        self._released = True

        # 1. IPersistFile arayüzünü serbest bırak
        if self.ppf is not None and self.vtable_pf is not None:
            try:
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(self.vtable_pf[2])(self.ppf)
            except Exception:
                pass
            self.ppf = None
            self.vtable_pf = None

        # 2. IShellLinkW arayüzünü serbest bırak
        if self.psl is not None and self.vtable_sl is not None:
            try:
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(self.vtable_sl[2])(self.psl)
            except Exception:
                pass
            self.psl = None
            self.vtable_sl = None

        # 3. COM apartmanını kapat (arayüzler serbest bırakıldıktan SONRA)
        if self.co_init_success:
            try:
                _get_ole32().CoUninitialize()
            except Exception:
                pass
            self.co_init_success = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()

    def __iter__(self):
        return iter((self.psl, self.ppf, self.vtable_sl, self.vtable_pf))

    def __getitem__(self, index):
        return (self.psl, self.ppf, self.vtable_sl, self.vtable_pf)[index]

    def __len__(self):
        return 4


def _com_shell_link_ac():
    """
    IShellLinkW ve IPersistFile COM arayüzlerini oluşturur;
    (psl, ppf, vtable_sl, vtable_pf) demeti gibi davranan ve release() destekleyen
    _ComShellLinkContext nesnesi döndürür.
    """
    hr_init = _get_ole32().CoInitialize(None)
    # hr_init: S_OK (0) veya S_FALSE (1, bu iş parçacığında COM zaten başlatılmış) başarılı
    # kabul edilir ve CoUninitialize ile dengelenmelidir. hr_init < 0 ise başlatma başarısızdır.
    if hr_init < 0:
        raise OSError(f"CoInitialize başarısız (HRESULT={hr_init:#x})")

    co_init_success = True
    psl = ctypes.c_void_p()
    ppf = ctypes.c_void_p()
    vtable_sl = None
    vtable_pf = None

    try:
        hr = _get_ole32().CoCreateInstance(
            ctypes.byref(CLSID_ShellLink), None, 1, ctypes.byref(IID_IShellLinkW), ctypes.byref(psl)
        )
        if hr < 0 or not psl.value:
            raise OSError(f"IShellLinkW oluşturulamadı (HRESULT={hr:#x})")

        vtable_sl = ctypes.cast(ctypes.cast(psl, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        query_interface = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)
        )(vtable_sl[0])

        hr_pf = query_interface(psl, ctypes.byref(IID_IPersistFile), ctypes.byref(ppf))
        if hr_pf < 0 or not ppf.value:
            raise OSError(f"IPersistFile alınamadı (HRESULT={hr_pf:#x})")

        vtable_pf = ctypes.cast(ctypes.cast(ppf, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        return _ComShellLinkContext(psl, ppf, vtable_sl, vtable_pf, co_init_success)
    except Exception:
        # Hata durumunda açılmış arayüzleri ve gerekliyse CoUninitialize'ı temizle
        if ppf.value and vtable_pf is not None:
            try:
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable_pf[2])(ppf)
            except Exception:
                pass
        if psl.value and vtable_sl is not None:
            try:
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable_sl[2])(psl)
            except Exception:
                pass
        if co_init_success:
            try:
                _get_ole32().CoUninitialize()
            except Exception:
                pass
        raise


def kisayol_bilgisi_oku(lnk_yolu):
    """
    Verilen .lnk kısayol dosyasının (hedef_yol, argumanlar, calisma_dizini, ikon_yolu, ikon_indeksi)
    bilgilerini COM IShellLinkW üzerinden okur. Hata durumunda None döndürür.
    """
    if not lnk_yolu or not os.path.isfile(lnk_yolu):
        return None
    link = None
    try:
        link = _get_com_shell_link_ac()()
        psl, ppf, vtable_sl, vtable_pf = link
        load_fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR, wintypes.DWORD)(vtable_pf[5])
        if load_fn(ppf, os.path.abspath(lnk_yolu), 0) < 0:
            return None

        get_path = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD
        )(vtable_sl[3])
        get_work_dir = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int)(vtable_sl[8])
        get_args = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int)(vtable_sl[10])
        get_icon = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int, ctypes.POINTER(ctypes.c_int)
        )(vtable_sl[16])

        buf = ctypes.create_unicode_buffer(1024)
        idx = ctypes.c_int(0)

        hedef = buf.value if get_path(psl, buf, 1024, None, 0) >= 0 else ""
        buf.value = ""
        calisma = buf.value if get_work_dir(psl, buf, 1024) >= 0 else ""
        buf.value = ""
        argumanlar = buf.value if get_args(psl, buf, 1024) >= 0 else ""
        buf.value = ""
        ikon_yolu = buf.value if get_icon(psl, buf, 1024, ctypes.byref(idx)) >= 0 else ""
        return (hedef, argumanlar, calisma, ikon_yolu, int(idx.value))
    except Exception:
        return None
    finally:
        if link is not None:
            link.release()


def kisayol_ikonu_yaz(lnk_yolu, ico_yolu, ikon_indeksi=0, shell_bildir=True):
    """
    Mevcut .lnk kısayolunun yalnızca IconLocation bilgisini günceller ve Windows Shell'e bildirir.
    Başarılıysa True, hata durumunda False döndürür.
    """
    if not lnk_yolu or not ico_yolu or not os.path.isfile(lnk_yolu) or not os.path.isfile(ico_yolu):
        return False
    tam_lnk = os.path.abspath(lnk_yolu)
    tam_ico = os.path.abspath(ico_yolu)
    link = None
    yazildi = False
    try:
        link = _get_com_shell_link_ac()()
        psl, ppf, vtable_sl, vtable_pf = link
        load_fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR, wintypes.DWORD)(vtable_pf[5])
        save_fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR, wintypes.BOOL)(vtable_pf[6])
        set_icon = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_int)(vtable_sl[17])

        if load_fn(ppf, tam_lnk, 2) < 0:  # STGM_READWRITE = 2
            if load_fn(ppf, tam_lnk, 0) < 0:
                return False
        if set_icon(psl, tam_ico, int(ikon_indeksi)) < 0:
            return False
        if save_fn(ppf, tam_lnk, True) < 0:
            return False
        yazildi = True
    except Exception:
        kayit("kisayol_yaz", "Masaüstü kısayolu ikonu güncellenemedi", hata=True)
        return False
    finally:
        if link is not None:
            link.release()

    if not yazildi:
        return False

    try:
        os.utime(tam_lnk, None)
    except Exception:
        pass
    if shell_bildir:
        try:
            _get_shell32().SHChangeNotify(SHCNE_UPDATEITEM, SHCNF_PATHW | SHCNF_FLUSHNOWAIT, tam_lnk, None)
        except Exception:
            pass
    return True


def kisayol_olustur_veya_guncelle(lnk_yolu, hedef_yol, argumanlar="", calisma_dizini="", ikon_yolu="", ikon_indeksi=0, aciklama=""):
    """Yeni bir .lnk kısayol dosyası oluşturur veya mevcut olanı günceller (test ve kurulum yardımcısı)."""
    if isinstance(ikon_indeksi, str) and not aciklama:
        aciklama = ikon_indeksi
        ikon_indeksi = 0
    link = None
    try:
        link = _get_com_shell_link_ac()()
        psl, ppf, vtable_sl, vtable_pf = link
        set_desc = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR)(vtable_sl[7])
        set_work = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR)(vtable_sl[9])
        set_args = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR)(vtable_sl[11])
        set_icon = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_int)(vtable_sl[17])
        set_path = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR)(vtable_sl[20])
        save_fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR, wintypes.BOOL)(vtable_pf[6])

        if hedef_yol:
            set_path(psl, os.path.abspath(hedef_yol))
        if argumanlar is not None:
            set_args(psl, argumanlar)
        if calisma_dizini:
            set_work(psl, os.path.abspath(calisma_dizini))
        if aciklama:
            set_desc(psl, aciklama)
        if ikon_yolu:
            set_icon(psl, os.path.abspath(ikon_yolu), int(ikon_indeksi))
        return save_fn(ppf, os.path.abspath(lnk_yolu), True) >= 0
    except Exception:
        return False
    finally:
        if link is not None:
            link.release()
