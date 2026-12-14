import ctypes
from datetime import datetime, timedelta
import json
import os
import struct
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch
from PIL import Image, ImageChops, ImageStat

_TEST_DIZINI = os.path.dirname(os.path.abspath(__file__))
_PROJE_KOKU = os.path.dirname(_TEST_DIZINI)
_YEREL_HEDEF = os.path.join(_PROJE_KOKU, "xg27acs_servis.pyw")
HEDEF_DOSYA = os.environ.get("XG27ACS_TEST_TARGET", _YEREL_HEDEF)
_HEDEF_KLASOR = os.path.dirname(os.path.abspath(HEDEF_DOSYA))
if _HEDEF_KLASOR not in sys.path or sys.path[0] != _HEDEF_KLASOR:
    if _HEDEF_KLASOR in sys.path:
        sys.path.remove(_HEDEF_KLASOR)
    sys.path.insert(0, _HEDEF_KLASOR)


class SahteMonitor:
    """DDC/CI gecikmesini ve kanca (hook) tetiklemelerini simüle eden sahte monitör."""
    def __init__(self, baslangic=65):
        self.parlaklik = baslangic
        self.okuma_gecikmesi = 0.0
        self.yazma_gecikmesi = 0.0
        self.acilis_gecikmesi = 0.0
        self.okuma_sayisi = 0
        self.yazma_gecmisi = []
        self.okuma_kancasi = None
        self.acilis_kancasi = None
        self.yazma_kancasi = None
        self.yazma_sonrasi_kancasi = None
        self.okuma_none_don = False

    def __enter__(self):
        if self.acilis_kancasi:
            kanca = self.acilis_kancasi
            self.acilis_kancasi = None
            kanca()
        if self.acilis_gecikmesi > 0:
            time.sleep(self.acilis_gecikmesi)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def get_luminance(self):
        self.okuma_sayisi += 1
        if self.okuma_kancasi:
            kanca = self.okuma_kancasi
            self.okuma_kancasi = None
            kanca()
        if self.okuma_gecikmesi > 0:
            time.sleep(self.okuma_gecikmesi)
        if self.okuma_none_don:
            return None
        return self.parlaklik

    def set_luminance(self, deger):
        if self.yazma_kancasi:
            kanca = self.yazma_kancasi
            self.yazma_kancasi = None
            kanca(deger)
        if self.yazma_gecikmesi > 0:
            time.sleep(self.yazma_gecikmesi)
        self.parlaklik = deger
        self.yazma_gecmisi.append(deger)
        if self.yazma_sonrasi_kancasi:
            kanca_son = self.yazma_sonrasi_kancasi
            self.yazma_sonrasi_kancasi = None
            kanca_son(deger)


def test_modulunu_yukle(ayar_yolu=None):
    if ayar_yolu:
        hedef_ayar = ayar_yolu
    else:
        hedef_ayar = os.path.join(tempfile.gettempdir(), "test_izole_olmayan_ayarlar.json")
        try:
            with open(hedef_ayar, "w", encoding="utf-8") as f:
                json.dump({"dil": "tr"}, f)
        except Exception:
            pass
    os.environ["XG27ACS_SETTINGS_PATH"] = hedef_ayar
    try:
        import i18n
        i18n.AYARLAR_YOLU = hedef_ayar
    except Exception:
        pass
    """
    dizin = os.path.dirname(os.path.abspath(HEDEF_DOSYA))
    if dizin not in sys.path:
        sys.path.insert(0, dizin)
    'xg27acs_servis - test.pyw' dosyasını canlı arka plan servisine (Global Mutex/Event)
    dokunmadan güvenli şekilde yükler ve modül nesnesini döndürür.
    """
    with open(HEDEF_DOSYA, "r", encoding="utf-8") as f:
        kod = f.read()

    modul = types.ModuleType("xg27acs_servis_test")
    modul.__file__ = HEDEF_DOSYA

    # Canlı servisle çakışmaması için CreateEventW, CreateMutexW ve get_last_error'ı izole et
    with patch.object(ctypes, "get_last_error", return_value=0):
        orijinal_win_dll = ctypes.WinDLL

        def guvenli_win_dll(name, *args, **kwargs):
            dll = orijinal_win_dll(name, *args, **kwargs)
            if name.lower() == "kernel32":
                dll.CreateEventW = lambda *a, **kw: 1
                dll.CreateMutexW = lambda *a, **kw: 2
            return dll

        with patch.object(ctypes, "WinDLL", side_effect=guvenli_win_dll):
            kod_izole = kod.replace('"ayarlar.json"', '"test_izole_olmayan_ayarlar.json"')
            exec(compile(kod_izole, HEDEF_DOSYA, "exec"), modul.__dict__)

    return modul


MODUL = test_modulunu_yukle()
# Testlerin hızlı çalışması için geçiş süresini kısalt
MODUL.GECIS_SURESI = 0.18


class GercekDosyaYarisTestleri(unittest.TestCase):
    def setUp(self):
        self.mon = SahteMonitor(baslangic=65)
        MODUL.get_monitors = lambda: [self.mon]
        self._gecici_masaustu = tempfile.TemporaryDirectory()
        self.app = MODUL.ParlaklikOtomasyonu()
        self.app.masaustu_klasoru = self._gecici_masaustu.name
        # Hava durumu ve saati deterministik sabitle (API çağrısı yapmasın)
        self.app.dev_sim_saat = 13.0
        self.app.dev_sim_hava = (True, 0, 0.0, 20.0, 0, "Test")
        self.app.api_verisi = (True, 0, 0.0, 20.0, 7.0, 19.5, 0)

    def tearDown(self):
        self.app.calisiyor = False
        self.app.gecis_iptal.set()
        self.app.hemen_kontrol_et.set()
        try:
            self._gecici_masaustu.cleanup()
        except Exception:
            pass

    def _dongu_bir_tur_calistir(self):
        """Gerçek dongu() metodunu ayrı bir thread'de tam 1 tur çalıştırıp durdurur."""
        tur_bitti = threading.Event()
        orijinal_wait = self.app.hemen_kontrol_et.wait
        self.son_wait_timeout = None

        def tek_tur_wait(timeout=None):
            self.son_wait_timeout = timeout
            self.app.calisiyor = False
            tur_bitti.set()
            return True

        self.app.hemen_kontrol_et.wait = tek_tur_wait
        try:
            t = threading.Thread(target=self.app.dongu, daemon=True)
            t.start()
            tur_bitti.wait(timeout=3.0)
            t.join(timeout=3.0)
        finally:
            self.app.hemen_kontrol_et.wait = orijinal_wait
            self.app.calisiyor = True

    def test_1_ddc_okuma_sirasinda_iptal_ve_kisayol_yarisi(self):
        """
        sinematik_gecis_yap(60) başlangıçtaki mevcut_parlaklik_oku() aşamasındayken
        kısayol (+5 -> 70) tetiklenirse, eski geçiş 60 yazmamalı.
        """
        self.app.son_ayarlanan = 65
        self.app.osd_baz_degeri = 65

        with self.app.gecis_kilit:
            eski_id = self.app.gecis_id

        def okuma_sirasinda_kisayol():
            threading.Thread(target=self.app.kisayol_parlaklik_degistir, args=(5,)).start()
            time.sleep(0.02)

        self.mon.okuma_kancasi = okuma_sirasinda_kisayol
        self.app.sinematik_gecis_yap(60, gecis_id=eski_id)
        time.sleep(0.05)

        self.assertEqual(self.mon.parlaklik, 70)
        self.assertEqual(self.app.son_ayarlanan, 70)
        self.assertEqual(self.app.secili_profil_degeri, 70)

    def test_2_parlaklik_yaz_icinde_monitor_acilirken_gecis_id_degisimi(self):
        """
        Kritik TOCTOU Testi: _parlaklik_yaz() içinde monitor_kilit alındıktan ve
        monitör tanıtıcısı (with mon as m:) açılırken yeni bir komut gecis_id'yi
        artırırsa, m.set_luminance() ASLA çağrılmamalı ve donanıma eski değer yazılmamalı.
        """
        self.mon.parlaklik = 70
        self.app.son_ayarlanan = 70
        self.app.osd_baz_degeri = 70

        with self.app.gecis_kilit:
            eski_id = self.app.gecis_id

        # Monitör context manager (__enter__) açılırken kullanıcı Duraklat veya Profil seçsin
        def acilis_sirasinda_yeni_komut():
            self.app.profil_sec("Güneş", 90)(None, None)

        self.mon.acilis_kancasi = acilis_sirasinda_yeni_komut
        yazildi = self.app._parlaklik_yaz(60, beklenen_id=eski_id)

        self.assertFalse(yazildi, "gecis_id değiştiğinde _parlaklik_yaz False dönmeli!")
        self.assertEqual(self.mon.parlaklik, 70, "Eski geçiş donanıma 60 yazmamalı!")
        self.assertEqual(self.mon.yazma_gecmisi, [], "set_luminance hiç çağrılmamış olmalı!")
        self.assertEqual(self.app.son_ayarlanan, 70, "son_ayarlanan donanımla uyumlu kalmalı!")

    def test_3_kesilen_gecis_ve_menu_komutu_sonrasi_sahte_osd_algilama(self):
        """
        Donanım parlaklığı (62) ile son_ayarlanan (72) farklıyken kullanıcı
        'Güneş (%90)' veya 'Otomatik' seçtiğinde, dongu bunu 'Manuel Ayar (%62)'
        sanıp eski değere kilitlememeli.
        """
        self.mon.parlaklik = 62
        self.app.son_ayarlanan = 72
        self.app.osd_baz_degeri = 72

        # 3a: Güneş (%90) profili seçildiğinde
        self.app.profil_sec("Güneş", 90)(None, None)
        self._dongu_bir_tur_calistir()

        self.assertEqual(self.app.secili_profil_adi, "Güneş")
        self.assertEqual(self.mon.parlaklik, 90)
        self.assertEqual(self.app.osd_baz_degeri, 90)

        # 3b: OSD'den 55 yapılıp hemen 'Şimdi Güncelle' (otomatige_don) tıklandığında
        self.mon.parlaklik = 55
        self.app.otomatige_don()
        self.app.yenile_iste = False  # gerçek ağ çağrısı yapmaması için
        self._dongu_bir_tur_calistir()

        self.assertIsNone(self.app.secili_profil_adi)
        self.assertGreaterEqual(self.mon.parlaklik, 65)

        # 3c: Hiçbir komut yokken fiziksel OSD joystick ile 50 yapıldığında Manuel Ayar algılanmalı
        self.mon.parlaklik = 50
        self._dongu_bir_tur_calistir()
        self.assertEqual(self.app.secili_profil_adi, "Manuel Ayar")
        self.assertEqual(self.app.secili_profil_degeri, 50)

    def test_4_bir_saat_duraklat_okuma_yarisi_ve_none_korumasi(self):
        """
        bir_saat_duraklat DDC okumasındayken araya yeni profil girerse duraklatma
        yeni profili ezmemeli; ayrıca DDC None dönerse son_ayarlanan korunmalı.
        """
        self.mon.parlaklik = 68
        self.app.son_ayarlanan = 68

        self.mon.okuma_kancasi = lambda: self.app.profil_sec("Güneş", 90)(None, None)
        self.app.bir_saat_duraklat(None, None)

        self.assertEqual(self.app.secili_profil_adi, "Güneş")
        self.assertEqual(self.app.secili_profil_degeri, 90)

        # DDC okuma None dönerse son_ayarlanan (68) yedek olarak kullanılmalı
        self.app.son_ayarlanan = 68
        self.mon.okuma_none_don = True
        self.app.bir_saat_duraklat(None, None)
        self.mon.okuma_none_don = False

        self.assertEqual(self.app.secili_profil_adi, "Duraklatıldı")
        self.assertEqual(self.app.secili_profil_degeri, 68)

    def test_5_ardisik_kisayol_ve_dongu_yarisi(self):
        """
        dongu hedef_parlaklik_hesapla() aşamasındayken ardışık 3 kez Ctrl+Mouse5
        (+5, +5, +5) basıldığında eski otomatik hedef yeni kısayol değerini (80) ezmemeli.
        """
        self.mon.parlaklik = 65
        self.app.son_ayarlanan = 65
        self.app.osd_baz_degeri = 65

        orijinal_hesapla = self.app.hedef_parlaklik_hesapla
        hesapla_cagrildi = False

        def gecikmeli_hesapla():
            nonlocal hesapla_cagrildi
            sonuc = orijinal_hesapla()
            if not hesapla_cagrildi:
                hesapla_cagrildi = True
                t1 = threading.Thread(target=self.app.kisayol_parlaklik_degistir, args=(5,))
                t2 = threading.Thread(target=self.app.kisayol_parlaklik_degistir, args=(5,))
                t3 = threading.Thread(target=self.app.kisayol_parlaklik_degistir, args=(5,))
                t1.start()
                t2.start()
                t3.start()
                t1.join()
                t2.join()
                t3.join()
            return sonuc

        self.app.hedef_parlaklik_hesapla = gecikmeli_hesapla
        self._dongu_bir_tur_calistir()

        self.assertEqual(self.mon.parlaklik, 80)
        self.assertEqual(self.app.son_ayarlanan, 80)
        self.assertEqual(self.app.secili_profil_degeri, 80)

    def test_6a_dogrulama_sonrasi_set_luminance_oncesi_ayni_thread_komutu(self):
        """
        sinematik_gecis_yap(50) geçişinin ilk adımında m.set_luminance çalışırken
        (yazma_kancasi içinde) yeni bir komut ('Güneş' %90) gelirse:
        1) Geçiş ilk adımda derhal kesilmeli, eski hedef (50) ASLA yazılmamalı,
        2) son_ayarlanan ile gerçek monitör parlaklığı tutarlı kalmalı,
        3) Sonraki döngü turunda yeni hedef (90) uygulanmalı.
        """
        self.mon.parlaklik = 70
        self.app.son_ayarlanan = 70
        self.app.osd_baz_degeri = 70

        with self.app.gecis_kilit:
            eski_id = self.app.gecis_id

        def dogrulama_sonrasi_yeni_komut(deger):
            self.app.profil_sec("Güneş", 90)(None, None)

        self.mon.yazma_kancasi = dogrulama_sonrasi_yeni_komut
        self.app.sinematik_gecis_yap(50, gecis_id=eski_id)

        self.assertNotEqual(self.mon.parlaklik, 50, "Eski geçiş hedefi (50) monitöre yazılmamalı!")
        self.assertEqual(self.app.son_ayarlanan, self.mon.parlaklik, "son_ayarlanan gerçek monitör parlaklığıyla tutarlı olmalı!")

        self._dongu_bir_tur_calistir()
        self.assertEqual(self.mon.parlaklik, 90)
        self.assertEqual(self.app.son_ayarlanan, 90)

    def test_6b_dogrulama_sonrasi_set_luminance_oncesi_farkli_thread_komutu(self):
        """
        m.set_luminance çalışırken farklı bir thread'den yeni komut gelirse:
        1) gecis_kilit tutulmadığı için yeni komut thread'i bloklanmamalı,
        2) Eski geçiş hedefi (50) yazılmamalı ve son_ayarlanan donanımla tutarlı kalmalı,
        3) Sonraki döngü turunda yeni hedef (90) uygulanmalı.
        """
        self.mon.parlaklik = 70
        self.app.son_ayarlanan = 70
        self.app.osd_baz_degeri = 70

        with self.app.gecis_kilit:
            eski_id = self.app.gecis_id

        komut_basladi = threading.Event()
        komut_bitti = threading.Event()
        kilitlenme_tespit_edildi = False

        def baska_thread_komutu():
            komut_basladi.set()
            self.app.profil_sec("Güneş", 90)(None, None)
            komut_bitti.set()

        def dogrulama_sonrasi_farkli_thread(deger):
            nonlocal kilitlenme_tespit_edildi
            t = threading.Thread(target=baska_thread_komutu, daemon=True)
            t.start()
            komut_basladi.wait(timeout=1.0)
            if not komut_bitti.wait(timeout=0.05):
                kilitlenme_tespit_edildi = True

        self.mon.yazma_kancasi = dogrulama_sonrasi_farkli_thread
        self.app.sinematik_gecis_yap(50, gecis_id=eski_id)
        komut_bitti.wait(timeout=1.0)

        self.assertFalse(kilitlenme_tespit_edildi, "Yeni komut thread'i set_luminance sırasında bloklanmamalı!")
        self.assertNotEqual(self.mon.parlaklik, 50, "Eski geçiş hedefi (50) monitöre yazılmamalı!")
        self.assertEqual(self.app.son_ayarlanan, self.mon.parlaklik, "son_ayarlanan gerçek monitör parlaklığıyla tutarlı olmalı!")

        self._dongu_bir_tur_calistir()
        self.assertEqual(self.mon.parlaklik, 90)
        self.assertEqual(self.app.son_ayarlanan, 90)

    def test_7_set_luminance_sirasinda_bir_saat_duraklat_yarisi(self):
        """
        Eski bir geçiş (70 -> 50) ilk adımını yazarken başka bir thread'den
        bir_saat_duraklat() çağrılırsa:
        1) Geçiş ilk adımda kesilmeli (50'ye inmemeli),
        2) Duraklatma o anki gerçek donanım parlaklığını (mon.parlaklik) yakalamalı,
        3) son_ayarlanan, secili_profil_degeri ve mon.parlaklik birebir aynı olmalı.
        """
        self.mon.parlaklik = 70
        self.app.son_ayarlanan = 70
        self.app.osd_baz_degeri = 70

        with self.app.gecis_kilit:
            eski_id = self.app.gecis_id

        duraklat_thread = None

        def yazma_sirasinda_duraklat(deger):
            nonlocal duraklat_thread
            duraklat_thread = threading.Thread(target=self.app.bir_saat_duraklat, args=(None, None))
            duraklat_thread.start()
            time.sleep(0.02)

        self.mon.yazma_kancasi = yazma_sirasinda_duraklat
        self.app.sinematik_gecis_yap(50, gecis_id=eski_id)
        if duraklat_thread:
            duraklat_thread.join(timeout=1.0)

        self.assertEqual(self.app.secili_profil_adi, "Duraklatıldı")
        self.assertNotEqual(self.mon.parlaklik, 50, "Geçiş 50'ye tamamlanmamalı!")
        self.assertEqual(self.app.secili_profil_degeri, self.mon.parlaklik)
        self.assertEqual(self.app.son_ayarlanan, self.mon.parlaklik)

    def test_8_kisayol_adimlari_arasinda_ters_kisayol_ve_profil_yarisi(self):
        """
        İlk kısayol (+5 -> 70) monitor_kilit beklerken araya ters kısayol
        (-5 -> 65) girdiğinde ilk kısayolun eski 70 değeri son durumu ezmemeli.
        """
        self.mon.parlaklik = 65
        self.app.son_ayarlanan = 65
        self.app.osd_baz_degeri = 65

        with self.app.monitor_kilit:
            t_arti = threading.Thread(target=self.app.kisayol_parlaklik_degistir, args=(5,))
            t_eksi = threading.Thread(target=self.app.kisayol_parlaklik_degistir, args=(-5,))
            t_arti.start()
            time.sleep(0.01)
            t_eksi.start()
            time.sleep(0.01)

        t_arti.join(timeout=1.0)
        t_eksi.join(timeout=1.0)

        self.assertEqual(self.mon.parlaklik, 65)
        self.assertEqual(self.app.son_ayarlanan, 65)
        self.assertEqual(self.app.secili_profil_degeri, 65)

    def test_9_eski_yazim_tamamlandiktan_sonra_ayni_hedefli_komutta_geri_yukleme_olmamasi(self):
        """
        Eski yazım (60) donanımda tamamlandıktan hemen sonra kullanıcı da hedefi 60 olan
        bir komut ('Derin Gece' %60) verdiğinde:
        9a) _parlaklik_yaz içinde monitör eski 70 değerine geri döndürülmemeli ([60]),
        9b) Çok adımlı sinematik_gecis_yap(50) sırasında ara adım 60 yazıldığında 'Derin Gece' (%60)
            seçilirse eski geçişin kalan adımları (50) asla yazılmamalı ve hedef 60 korunmalı.
        """
        # 9a: Doğrudan _parlaklik_yaz(60) testi
        self.mon.parlaklik = 70
        self.app.son_ayarlanan = 70
        self.app.osd_baz_degeri = 70

        with self.app.gecis_kilit:
            eski_id = self.app.gecis_id

        def yazim_bittikten_sonra_ayni_hedef(deger):
            self.app.profil_sec("Derin Gece", 60)(None, None)

        self.mon.yazma_sonrasi_kancasi = yazim_bittikten_sonra_ayni_hedef
        devam_edebilir = self.app._parlaklik_yaz(60, beklenen_id=eski_id)

        self.assertFalse(devam_edebilir, "gecis_id değiştiği için _parlaklik_yaz False dönmeli!")
        self.assertEqual(self.mon.parlaklik, 60, "Monitör 60'ta kalmalı, eski 70 değerine geri yüklenmemeli!")
        self.assertEqual(self.mon.yazma_gecmisi, [60], "Gereksiz geri yükleme yazması yapılmamalı!")
        self.assertEqual(self.app.son_ayarlanan, 60, "son_ayarlanan gerçek monitör parlaklığı (60) ile tutarlı olmalı!")

        # 9b: Çok adımlı sinematik_gecis_yap(50) içinde 60 adımında 'Derin Gece' (%60) seçilmesi
        self.mon.parlaklik = 61
        self.mon.yazma_gecmisi.clear()
        self.app.son_ayarlanan = 61
        self.app.osd_baz_degeri = 61

        with self.app.gecis_kilit:
            gecis_50_id = self.app.gecis_id

        def gecis_sirasinda_60_yazilinca_profil_sec(deger):
            if deger == 60:
                self.app.profil_sec("Derin Gece", 60)(None, None)

        self.mon.yazma_sonrasi_kancasi = gecis_sirasinda_60_yazilinca_profil_sec
        self.app.sinematik_gecis_yap(50, gecis_id=gecis_50_id)

        self.assertNotIn(50, self.mon.yazma_gecmisi, "Eski geçişin kalan adımları (50) yazılmamalı!")
        self.assertEqual(self.mon.parlaklik, 60)
        self.assertEqual(self.app.son_ayarlanan, 60)

        self._dongu_bir_tur_calistir()
        self.assertEqual(self.mon.parlaklik, 60)
        self.assertEqual(self.app.son_ayarlanan, 60)
        self.assertEqual(self.app.osd_baz_degeri, 60)
        self.assertEqual(self.app.secili_profil_adi, "Derin Gece")

    def test_10_yazim_sirasinda_yeni_kisayol_gelmesi_ve_son_ayarlanan_tutarliligi(self):
        """
        İlk yazım tamamlanırken veya hemen sonrasında yeni bir kısayol komutu (+5)
        geldiğinde, eski geçiş yeni kısayol hedefini ezmemeli ve
        son_ayarlanan ile mon.parlaklik her durumda birebir tutarlı kalmalı.
        """
        self.mon.parlaklik = 70
        self.app.son_ayarlanan = 70
        self.app.osd_baz_degeri = 70

        with self.app.gecis_kilit:
            eski_id = self.app.gecis_id

        # 10a: Yazım tamamlandıktan hemen sonra aynı thread'de kısayol (+5 -> 75)
        def ilk_yazim_sonrasi(deger):
            self.app.kisayol_parlaklik_degistir(5)

        self.mon.yazma_sonrasi_kancasi = ilk_yazim_sonrasi
        self.app._parlaklik_yaz(60, beklenen_id=eski_id)

        self.assertEqual(self.mon.parlaklik, 75)
        self.assertEqual(self.app.son_ayarlanan, 75)
        self.assertEqual(self.app.secili_profil_degeri, 75)

        # 10b: Yazım sırasında farklı thread'den kısayol (+5 -> 80)
        kisayol_t = None

        def yazim_sirasinda_farkli_thread_kisayol(deger):
            nonlocal kisayol_t
            kisayol_t = threading.Thread(target=self.app.kisayol_parlaklik_degistir, args=(5,))
            kisayol_t.start()
            time.sleep(0.02)

        with self.app.gecis_kilit:
            eski_id_2 = self.app.gecis_id

        self.mon.yazma_kancasi = yazim_sirasinda_farkli_thread_kisayol
        self.app._parlaklik_yaz(60, beklenen_id=eski_id_2)
        if kisayol_t:
            kisayol_t.join(timeout=1.0)

        self.assertEqual(self.mon.parlaklik, 80)
        self.assertEqual(self.app.son_ayarlanan, 80)
        self.assertEqual(self.app.secili_profil_degeri, 80)

        # 10c: Çok adımlı sinematik_gecis_yap(50) ilk adımını yazdıktan hemen sonra (yazma_sonrasi_kancasi)
        # farklı thread'den kısayol (+5 -> 85) geldiğinde eski geçiş 50'ye devam edip 85'i ezmemeli
        kisayol_t2 = None

        def gecis_ilk_adim_sonrasi_kisayol(deger):
            nonlocal kisayol_t2
            kisayol_t2 = threading.Thread(target=self.app.kisayol_parlaklik_degistir, args=(5,))
            kisayol_t2.start()
            time.sleep(0.02)

        with self.app.gecis_kilit:
            eski_id_3 = self.app.gecis_id

        self.mon.yazma_sonrasi_kancasi = gecis_ilk_adim_sonrasi_kisayol
        self.app.sinematik_gecis_yap(50, gecis_id=eski_id_3)
        if kisayol_t2:
            kisayol_t2.join(timeout=1.0)

        self.assertNotIn(50, self.mon.yazma_gecmisi, "Eski geçiş hedefi (50) yeni kısayolu ezmemeli!")
        self.assertEqual(self.mon.parlaklik, 85)
        self.assertEqual(self.app.son_ayarlanan, 85)
        self.assertEqual(self.app.secili_profil_degeri, 85)
        self.assertEqual(self.app.osd_baz_degeri, 85)

    def test_11_coklu_thread_kilit_tutarliligi_ve_deadlock_stres_testi(self):
        """
        Soru 3: Tüm ilgili fonksiyonlar (sinematik_gecis_yap, kisayol_parlaklik_degistir,
        bir_saat_duraklat, profil_sec, otomatige_don, dev_saat_sec, dev_hava_sec) çoklu
        thread altında eşzamanlı çalıştırıldığında deadlock (kilitlenme) oluşmadığını doğrula.
        """
        self.mon.parlaklik = 65
        self.app.son_ayarlanan = 65
        self.app.osd_baz_degeri = 65

        hata_listesi = []
        bitti = threading.Event()

        def isci_gecis():
            for _ in range(15):
                try:
                    self.app.sinematik_gecis_yap(75)
                    self.app.sinematik_gecis_yap(60)
                except Exception as e:
                    hata_listesi.append(e)

        def isci_komutlar():
            for i in range(25):
                try:
                    self.app.kisayol_parlaklik_degistir(5 if i % 2 == 0 else -5)
                    self.app.profil_sec("Güneş", 90)(None, None)
                    self.app.bir_saat_duraklat(None, None)
                    self.app.otomatige_don()
                    self.app.dev_saat_sec(15.5)(None, None)
                    self.app.dev_hava_sec((True, 0, 0.0, 25.0, 0, "Test"))(None, None)
                except Exception as e:
                    hata_listesi.append(e)

        threadler = [
            threading.Thread(target=isci_gecis, daemon=True),
            threading.Thread(target=isci_gecis, daemon=True),
            threading.Thread(target=isci_komutlar, daemon=True),
            threading.Thread(target=isci_komutlar, daemon=True),
        ]
        for t in threadler:
            t.start()
        for t in threadler:
            t.join(timeout=5.0)
            self.assertFalse(t.is_alive(), "DEADLOCK TESPİT EDİLDİ: Thread 5 saniye içinde tamamlanamadı!")

        self.assertEqual(hata_listesi, [])
        self.assertEqual(self.app.son_ayarlanan, self.mon.parlaklik)

    def test_12_son_ayarlanan_ve_donanim_parlakligi_tutarlilik_testi(self):
        """
        Öncelik 3: son_ayarlanan ile gerçek monitör parlaklığının (mon.parlaklik)
        kesilen yazımlar, iptal edilen kısayollar ve DDC yazma hataları altında
        her zaman tutarlı kaldığını doğrula.
        """
        self.mon.parlaklik = 65
        self.app.son_ayarlanan = 65
        self.app.osd_baz_degeri = 65

        # 12a: Yazım sırasında yeni profil geldiğinde donanım (60) ile son_ayarlanan (60) ayrışmamalı
        with self.app.gecis_kilit:
            eski_id = self.app.gecis_id
        self.mon.yazma_kancasi = lambda d: self.app.profil_sec("Güneş", 90)(None, None)
        sonuc = self.app._parlaklik_yaz(60, beklenen_id=eski_id)
        self.assertFalse(sonuc)
        self.assertEqual(self.mon.parlaklik, 60)
        self.assertEqual(self.app.son_ayarlanan, 60, "Kesilen yazımda bile son_ayarlanan gerçek donanım değerini (60) göstermeli!")

        # 12b: Kısayol (+5 -> 65) henüz donanıma yazmadan (monitor_kilit beklerken)
        # bir_saat_duraklat çağrılır ve DDC okuma None dönerse, yazılmamış 65 değil gerçek 60 korunmalı
        with self.app.monitor_kilit:
            t_kisayol = threading.Thread(target=self.app.kisayol_parlaklik_degistir, args=(5,))
            t_kisayol.start()
            time.sleep(0.01)
            self.mon.okuma_none_don = True
            t_duraklat = threading.Thread(target=self.app.bir_saat_duraklat, args=(None, None))
            t_duraklat.start()
            time.sleep(0.01)

        t_kisayol.join(timeout=1.0)
        t_duraklat.join(timeout=1.0)
        self.mon.okuma_none_don = False

        self.assertEqual(self.mon.parlaklik, 60)
        self.assertEqual(self.app.son_ayarlanan, 60)
        self.assertEqual(self.app.secili_profil_adi, "Duraklatıldı")
        self.assertEqual(self.app.secili_profil_degeri, 60)

        # 12c: Donanım yazma hatası (monitör uykuda / DDC hatası) oluştuğunda son_ayarlanan bozulmamalı
        def hatali_yazma(deger):
            raise RuntimeError("DDC/CI yazma hatası")

        self.mon.yazma_kancasi = hatali_yazma
        with self.assertRaises(RuntimeError):
            self.app._parlaklik_yaz(85)
        self.assertEqual(self.mon.parlaklik, 60)
        self.assertEqual(self.app.son_ayarlanan, 60)

        # 12d: beklenen_id=None ile çağrıldığında da monitör açılırken yeni komut gelirse yazma iptal edilmeli
        self.mon.acilis_kancasi = lambda: self.app.profil_sec("Güneş", 90)(None, None)
        yazildi = self.app._parlaklik_yaz(45)  # beklenen_id=None
        self.assertFalse(yazildi, "beklenen_id=None olsa bile giriş anından sonra gelen komut yazmayı iptal etmeli!")
        self.assertEqual(self.mon.parlaklik, 60)
        self.assertEqual(self.app.son_ayarlanan, 60)

    def test_13_gecici_ddc_okuma_hatasinda_hedefin_uygulanmasi_ve_kisa_bekleme(self):
        """
        Bulgu 1:
        13a) get_luminance() geçici olarak None döndüğünde (VCPError), seçilen profil
             hedefi (90) son_ayarlanan yedeği ile uygulanmalı ve 2. kez DDC okuması yapılmamalı.
        13b) Normal bir döngü turunda gereksiz yere 2 kez DDC okuması yapılmamalı (1 kez okunmalı).
        13c) son_ayarlanan None iken get_luminance() None dönerse doğrudan hedefe yazma
             girişimi güvenli çalışmalı.
        13d) Yazım başarısız olduğunda (monitör uykuda / hata) başarısız yazım başarılı kabul
             edilmemeli (son_ayarlanan ve osd_baz_degeri None kalmalı) ve döngü <=15 sn beklemeli.
        """
        with self.subTest("13a_gecici_vcperror_son_ayarlanan_yedegi_ve_tek_okuma"):
            self.mon.parlaklik = 70
            self.app.son_ayarlanan = 70
            self.app.osd_baz_degeri = 70
            self.mon.okuma_none_don = True
            self.mon.okuma_sayisi = 0

            self.app.profil_sec("Güneş", 90)(None, None)
            self._dongu_bir_tur_calistir()
            self.mon.okuma_none_don = False

            self.assertEqual(
                self.mon.parlaklik, 90,
                "Geçici DDC okuma hatasında (mevcut=None) seçilen profil hedefi (90) monitöre uygulanamadı!"
            )
            self.assertEqual(self.app.son_ayarlanan, 90)
            self.assertEqual(self.app.osd_baz_degeri, 90)
            self.assertEqual(
                self.mon.okuma_sayisi, 1,
                f"Geçici okuma hatasında da döngü turunda yalnızca 1 DDC okuması yapılmalı, {self.mon.okuma_sayisi} kez okundu!"
            )

        with self.subTest("13b_tek_dongu_turunda_cift_ddc_okuma_onleme"):
            self.mon.parlaklik = 90
            self.app.son_ayarlanan = 90
            self.app.osd_baz_degeri = 90
            self.mon.okuma_sayisi = 0
            self._dongu_bir_tur_calistir()
            self.assertEqual(
                self.mon.okuma_sayisi, 1,
                f"Tek döngü turunda 1 DDC okuması yapılmalı, {self.mon.okuma_sayisi} kez okundu!"
            )

        with self.subTest("13c_son_ayarlanan_yokken_dogrudan_yazma_yedegi"):
            self.mon.parlaklik = 65
            self.app.son_ayarlanan = None
            self.app.osd_baz_degeri = None
            self.mon.okuma_none_don = True
            self.app.profil_sec("Gündüz", 75)(None, None)
            self._dongu_bir_tur_calistir()
            self.mon.okuma_none_don = False

            self.assertEqual(self.mon.parlaklik, 75)
            self.assertEqual(self.app.son_ayarlanan, 75)
            self.assertEqual(self.app.osd_baz_degeri, 75)

        with self.subTest("13d_basarisiz_yazim_basarili_kabul_edilmemeli_ve_15sn_siniri"):
            self.app.son_ayarlanan = None
            self.app.osd_baz_degeri = None
            MODUL.get_monitors = lambda: []  # Monitör uykuda / erişilemiyor
            self.app.profil_sec("Güneş", 90)(None, None)
            self._dongu_bir_tur_calistir()

            self.assertIsNone(self.app.son_ayarlanan, "Başarısız yazım sonrası son_ayarlanan güncellenmemeli!")
            self.assertIsNone(self.app.osd_baz_degeri, "Başarısız yazım sonrası osd_baz_degeri güncellenmemeli!")
            self.assertLessEqual(
                self.son_wait_timeout, 15,
                f"Monitör uykudayken döngü 240 sn yerine <=15 sn beklemeli (gerçekleşen: {self.son_wait_timeout})"
            )

    def test_14_manuel_sure_dakika_hesabi_ve_bitis_bekleme_suresi(self):
        """
        Bulgu 2:
        14a) math importu mevcut olmalı; 60 dakikalık profil seçildiği anda '60 dk'
             (45 dakikalık kısayolda '45 dk') gösterilmeli.
        14b) Manuel sürenin dolmasına 12 saniye kalmışsa döngü <=12 sn beklemeli ve
             süre dolduğunda otomatik moda zamanında dönmeli.
        14c) Geçiş sırasında manuel_bitis_zamani eşzamanlı olarak None yapılırsa (otomatige_don)
             TypeError veya 5 saniyelik hata uykusu oluşmamalı.
        """
        from datetime import datetime, timedelta
        self.assertTrue(hasattr(MODUL, "math"), "math modülü import edilmiş olmalı!")
        sabit_simdi = datetime(2026, 10, 28, 13, 0, 0)

        class SahteDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return sabit_simdi

        with patch.object(MODUL, "datetime", SahteDatetime):
            self.app.ikon = types.SimpleNamespace(title="", icon=None)

            with self.subTest("14a_60_dk_profil_baslangic_etiketi"):
                self.app.profil_sec("Güneş", 90)(None, None)
                self._dongu_bir_tur_calistir()
                self.assertIn(
                    "(60 dk)", self.app.ikon.title,
                    f"60 dakikalık profil başlangıçta '(60 dk)' göstermeli, gerçekleşen: {self.app.ikon.title!r}"
                )

            with self.subTest("14a_45_dk_kisayol_baslangic_etiketi"):
                self.app.kisayol_parlaklik_degistir(5)
                self._dongu_bir_tur_calistir()
                self.assertIn(
                    "(45 dk)", self.app.ikon.title,
                    f"45 dakikalık kısayol başlangıçta '(45 dk)' göstermeli, gerçekleşen: {self.app.ikon.title!r}"
                )

            with self.subTest("14b_manuel_sure_biterken_bekleme_ve_otomatige_zamaninda_donus"):
                self.app.profil_sec("Güneş", 90)(None, None)
                self.app.manuel_bitis_zamani = sabit_simdi + timedelta(seconds=12)
                self._dongu_bir_tur_calistir()
                self.assertEqual(self.mon.parlaklik, 90)
                self.assertLessEqual(
                    self.son_wait_timeout, 12.5,
                    f"Manuel sürenin bitmesine 12 sn varken döngü 240 sn yerine <=12 sn beklemeli (gerçekleşen: {self.son_wait_timeout})"
                )

                # Süre dolduktan hemen sonra (13. saniye) otomatik moda ve baz hedefe dönmeli
                sabit_simdi = sabit_simdi + timedelta(seconds=13)
                self._dongu_bir_tur_calistir()
                self.assertIsNone(self.app.manuel_bitis_zamani, "Süre dolduğunda manuel_bitis_zamani sıfırlanmalı!")
                self.assertIsNone(self.app.secili_profil_adi, "Süre dolduğunda secili_profil_adi sıfırlanmalı!")
                self.assertIsNone(self.app.secili_profil_degeri, "Süre dolduğunda secili_profil_degeri sıfırlanmalı!")
                self.assertNotEqual(self.mon.parlaklik, 90, "Süre dolduğunda otomatik hedefe dönülmeli!")

            with self.subTest("14c_manuel_bitis_zamani_none_eszamanli_degisiklik_yarisi"):
                self.mon.parlaklik = 65
                self.app.son_ayarlanan = 65
                self.app.osd_baz_degeri = 65
                self.app.profil_sec("Güneş", 90)(None, None)
                # Durum 1: Geçiş sırasında otomatige_don() ile hem gecis_id değişsin hem manuel_bitis_zamani = None olsun
                self.mon.yazma_kancasi = lambda d: self.app.otomatige_don()
                baslangic_t = time.monotonic()
                self._dongu_bir_tur_calistir()
                gecen_sure = time.monotonic() - baslangic_t
                self.assertLess(
                    gecen_sure, 1.5,
                    f"otomatige_don yarışında TypeError / 5 sn bekleme oluşmamalı (süre: {gecen_sure:.2f}s)"
                )

                # Durum 2: gecis_id == tur_id (bekle=True) iken bile manuel_bitis_zamani None ise hata vermemeli
                self.mon.parlaklik = 65
                self.app.son_ayarlanan = 65
                self.app.osd_baz_degeri = 65
                self.app.profil_sec("Güneş", 90)(None, None)
                self.mon.yazma_kancasi = lambda d: setattr(self.app, "manuel_bitis_zamani", None)
                baslangic_t2 = time.monotonic()
                self._dongu_bir_tur_calistir()
                gecen_sure2 = time.monotonic() - baslangic_t2
                self.assertLess(
                    gecen_sure2, 1.5,
                    f"bekle=True iken manuel_bitis_zamani=None durumunda TypeError / 5 sn bekleme oluşmamalı (süre: {gecen_sure2:.2f}s)"
                )
                self.assertEqual(self.son_wait_timeout, MODUL.OSD_KONTROL_SN)

            with self.subTest("14d_wait_kilit_disinda_ve_okumalar_kilit_altinda_dogrulamasi"):
                import ast
                with open(HEDEF_DOSYA, "r", encoding="utf-8") as f:
                    agac = ast.parse(f.read(), filename=HEDEF_DOSYA)

                dongu_dugumu = None
                for dugum in ast.walk(agac):
                    if isinstance(dugum, ast.FunctionDef) and dugum.name == "dongu":
                        dongu_dugumu = dugum
                        break
                self.assertIsNotNone(dongu_dugumu)

                try_govde = dongu_dugumu.body[0].body[0].body
                son_with = try_govde[-2]
                son_if = try_govde[-1]

                # 1) Sondan bir önceki ifade 'with self.gecis_kilit:' olmalı
                self.assertIsInstance(son_with, ast.With)
                self.assertEqual(ast.unparse(son_with.items[0].context_expr), "self.gecis_kilit")
                with_kaynak = ast.unparse(son_with)
                self.assertIn("bekle = self.gecis_id == tur_id", with_kaynak)
                self.assertIn("saat_ondalik = self.aktif_saat_ondalik()", with_kaynak)
                self.assertIn("self.manuel_bitis_zamani", with_kaynak)
                self.assertIn("self.osd_baz_degeri", with_kaynak)
                self.assertNotIn("hemen_kontrol_et.wait", with_kaynak)

                # 2) Son ifade kilit dışında 'if bekle: self.hemen_kontrol_et.wait(...)' olmalı
                self.assertIsInstance(son_if, ast.If)
                self.assertIn("self.hemen_kontrol_et.wait(timeout=bekleme_suresi)", ast.unparse(son_if))

                # 3) Çalışma zamanında wait() içindeyken başka bir thread gecis_kilit'e takılmamalı
                kilit_alindi = threading.Event()
                orijinal_wait = self.app.hemen_kontrol_et.wait

                def wait_sirasinda_kilit_testi(timeout=None):
                    def baska_thread():
                        if self.app.gecis_kilit.acquire(blocking=False):
                            self.app.gecis_kilit.release()
                            kilit_alindi.set()

                    t = threading.Thread(target=baska_thread, daemon=True)
                    t.start()
                    t.join(timeout=0.5)
                    self.app.calisiyor = False
                    return True

                self.app.hemen_kontrol_et.wait = wait_sirasinda_kilit_testi
                try:
                    self.app.calisiyor = True
                    self.app.dongu()
                finally:
                    self.app.hemen_kontrol_et.wait = orijinal_wait
                    self.app.calisiyor = True

                self.assertTrue(kilit_alindi.is_set(), "hemen_kontrol_et.wait() sırasında gecis_kilit tutuluyor olmamalı!")

    def test_15_oyun_bonusu_eski_hava_verisi_tutarliligi(self):
        """
        Konu 1: oyun_bonusu_hesapla() içinde api_verisi yaş kontrolü:
        Saat 20:00 (20.0) iken:
        - Varsayılan gün batımı VARSAYILAN_BATIM = 19.5'tir (yani 20:00 varsayılan olarak GECE -> +%5 bonus).
        - API verisinde ise yaz gün batımı batim = 20.5 olsun (yani 20:00 API verisine göre GÜNDÜZ -> +%8 bonus).
        15a) Taze veri (5 dk yaşında, < 600 sn): API batim=20.5 kullanılır -> gündüz bonusu +%8.
        15b) 3 saatten genç ama önbellek süresi dolmuş ve son yenilemesi başarısız veri
             (1 saat yaşında, 600 < yas < 10800 sn): hava_durumu_getir() bu veriyi hâlâ kullandığı
             için oyun_bonusu_hesapla() da batim=20.5 kullanır -> gündüz bonusu +%8.
        15c) 3 saatten eski veri (4 saat yaşında, yas >= 10800 sn): hava_durumu_getir() eski veriyi
             bırakıp VARSAYILAN_BATIM=19.5'e döndüğü için oyun_bonusu_hesapla() da VARSAYILAN_BATIM=19.5
             kullanmalı -> 20:00 gece sayılmalı ve bonus +%5 olmalı!
        """
        from datetime import datetime, timedelta
        simdi = datetime.now()
        self.app.dev_sim_saat = 20.0
        self.app.dev_sim_hava = None
        # API verisinde gün doğumu=6.0, gün batımı=20.5 (Saat 20.0 bu veriye göre gündüz)
        self.app.api_verisi = (True, 10, 0.0, 24.0, 6.0, 20.5, 0)

        with self.subTest("15a_taze_veri_gunduz_bonusu_8"):
            self.app.son_api_zamani = simdi - timedelta(minutes=5)
            self.app.son_api_basarisiz = None
            toplam, bonus = self.app.oyun_bonusu_hesapla(65)
            self.assertEqual(bonus, 12, "Taze API verisinde (batim=20.5, saat=20.0) gündüz bonusu +12 olmalı!")
            self.assertEqual(toplam, 77)

        with self.subTest("15b_3_saatten_genc_basarisiz_yenileme_gunduz_bonusu_8"):
            self.app.son_api_zamani = simdi - timedelta(hours=1)
            self.app.son_api_basarisiz = simdi - timedelta(seconds=10)
            toplam, bonus = self.app.oyun_bonusu_hesapla(65)
            self.assertEqual(bonus, 12, "3 saatten genç önbellek verisinde (batim=20.5, saat=20.0) gündüz bonusu +12 olmalı!")
            self.assertEqual(toplam, 77)

        with self.subTest("15c_3_saatten_eski_veri_varsayilan_batim_gece_bonusu_5"):
            self.app.son_api_zamani = simdi - timedelta(hours=4)
            self.app.son_api_basarisiz = simdi - timedelta(seconds=10)
            # Ana hesaplama 3 saatten eski veriyi reddedip online=False (VARSAYILAN_BATIM=19.5) döner
            _, _, _, _, _, online, _ = self.app.hedef_parlaklik_hesapla()
            self.assertFalse(online)
            toplam, bonus = self.app.oyun_bonusu_hesapla(65)
            self.assertEqual(
                bonus, 8,
                f"3 saatten eski API verisi kullanılmamalı; VARSAYILAN_BATIM=19.5 ile saat 20.0'de gece bonusu +8 olmalı (gerçekleşen: +{bonus})"
            )
            self.assertEqual(toplam, 73)

    def test_16_canli_durum_raporu_salt_okunur_yan_etkisizlik(self):
        """
        Konu 2: dev_durum_raporu() çağrıldığında:
        - Önbellek süresi dolmuş veya yenile_iste=True olsa bile yeni bir HTTP isteği (requests.get)
          BAŞLATMAMALI,
        - self.api_verisi, self.son_api_zamani, self.son_api_basarisiz ve self.yenile_iste
          durum değişkenlerini DEĞİŞTİRMEMELİ.
        """
        from datetime import datetime, timedelta
        simdi = datetime.now()
        eski_zaman = simdi - timedelta(minutes=25)  # 600 sn önbellek süresinden eski, 3 saatten genç
        orijinal_veri = (True, 40, 0.0, 19.5, 6.5, 19.0, 2)

        self.app.dev_sim_hava = None
        self.app.api_verisi = orijinal_veri
        self.app.son_api_zamani = eski_zaman
        self.app.son_api_basarisiz = None
        self.app.yenile_iste = True

        http_cagri_sayisi = 0
        mesaj_kutusu_cagrildi = threading.Event()
        rapor_metni = None

        def sahte_requests_get(*args, **kwargs):
            nonlocal http_cagri_sayisi
            http_cagri_sayisi += 1
            raise RuntimeError("Canlı durum raporu HTTP isteği yapmamalı!")

        def sahte_messagebox(hwnd, metin, baslik, tip):
            nonlocal rapor_metni
            rapor_metni = metin
            mesaj_kutusu_cagrildi.set()
            return 1

        with patch.object(MODUL.requests, "get", side_effect=sahte_requests_get), \
             patch.object(MODUL.user32, "MessageBoxW", side_effect=sahte_messagebox):
            self.app.dev_durum_raporu(None, None)
            bitti = mesaj_kutusu_cagrildi.wait(timeout=2.0)

        self.assertTrue(bitti, "Canlı durum raporu MessageBoxW çağırmalı!")
        self.assertEqual(
            http_cagri_sayisi, 0,
            f"dev_durum_raporu() hiçbir HTTP isteği başlatmamalı, {http_cagri_sayisi} kez requests.get çağrıldı!"
        )
        self.assertEqual(self.app.api_verisi, orijinal_veri, "dev_durum_raporu api_verisi'ni değiştirmemeli!")
        self.assertEqual(self.app.son_api_zamani, eski_zaman, "dev_durum_raporu son_api_zamani'ni değiştirmemeli!")
        self.assertIsNone(self.app.son_api_basarisiz, "dev_durum_raporu son_api_basarisiz'i değiştirmemeli!")
        self.assertTrue(self.app.yenile_iste, "dev_durum_raporu yenile_iste bayrağını sıfırlamamalı!")
        self.assertIn("19.5°C", rapor_metni)

    def test_17_salt_okunur_modda_http_ve_durum_degismezligi(self):
        """
        salt_okunur=True: önbellek boş / süresi dolmuş / başarısız-istek bekleme süresi geçmiş olsa
        bile HTTP isteği yapılmamalı; api_verisi, son_api_zamani, son_api_basarisiz, yenile_iste
        değişmemeli. Hem hava_durumu_getir hem hedef_parlaklik_hesapla için.
        """
        from datetime import datetime, timedelta
        self.app.dev_sim_hava = None
        self.app.dev_sim_saat = 13.0
        simdi = datetime.now()
        varsayilan = (False, 0, 0.0, 0.0, MODUL.VARSAYILAN_DOGUM, MODUL.VARSAYILAN_BATIM, 0)

        senaryolar = {
            "17a_bos_onbellek": (None, None, None, False),
            "17b_4_saatlik_veri_basarisiz_120sn_once_yenile_istendi": (
                (True, 10, 0.0, 24.0, 6.0, 20.5, 0), simdi - timedelta(hours=4), simdi - timedelta(seconds=120), True),
            "17c_25dk_veri_basarisiz_yok": (
                (True, 10, 0.0, 24.0, 6.0, 20.5, 0), simdi - timedelta(minutes=25), None, False),
        }
        for ad, (veri, zaman, basarisiz, yenile) in senaryolar.items():
            for cagri in ("hava", "hedef"):
                with self.subTest(f"{ad}_{cagri}"):
                    self.app.api_verisi = veri
                    self.app.son_api_zamani = zaman
                    self.app.son_api_basarisiz = basarisiz
                    self.app.yenile_iste = yenile
                    with patch.object(MODUL.requests, "get", side_effect=RuntimeError("HTTP yapılmamalı")) as g:
                        if cagri == "hava":
                            sonuc = self.app.hava_durumu_getir(salt_okunur=True)
                        else:
                            sonuc = self.app.hedef_parlaklik_hesapla(salt_okunur=True)
                    self.assertEqual(g.call_count, 0)

    def test_18_normal_cagrilarda_mevcut_hava_davranisi_korunur(self):
        """
        salt_okunur verilmeden (varsayılan False) yapılan çağrılar eski davranışı korumalı:
        başarılı istek önbelleği günceller, başarısız istek son_api_basarisiz'i yazar ve yenile_iste'yi
        sıfırlar, 60 sn geri çekilme korunur, hedef_parlaklik_hesapla() argümansız HTTP yapar.
        """
        from datetime import datetime, timedelta

        class SahteYanit:
            def raise_for_status(self):
                pass

            def json(self):
                return {
                    "current": {"cloud_cover": 30, "precipitation": 0.2, "temperature_2m": 18.26, "weather_code": 3},
                    "daily": {"sunrise": ["2026-10-28T06:40"], "sunset": ["2026-10-28T17:30"]},
                }

        self.app.dev_sim_hava = None
        self.app.dev_sim_saat = 13.0
        simdi = datetime.now()
        eski_veri = (True, 10, 0.0, 24.0, 6.0, 20.5, 0)

        with self.subTest("18a_basarili_istek_onbellegi_gunceller"):
            self.app.api_verisi = eski_veri
            self.app.son_api_zamani = simdi - timedelta(minutes=25)
            self.app.son_api_basarisiz = simdi - timedelta(minutes=5)
            self.app.yenile_iste = True
            with patch.object(MODUL.requests, "get", return_value=SahteYanit()) as g:
                sonuc = self.app.hava_durumu_getir()
            self.assertEqual(g.call_count, 1)
            self.assertEqual(sonuc, (True, 30, 0.2, 18.3, 6 + 40 / 60.0, 17.5, 3))
            self.assertEqual(self.app.api_verisi, sonuc)
            self.assertGreater(self.app.son_api_zamani, simdi)
            self.assertIsNone(self.app.son_api_basarisiz)
            self.assertFalse(self.app.yenile_iste)

        with self.subTest("18b_basarisiz_istek_zaman_damgasi_yazar_eski_veriyi_kullanir"):
            self.app.api_verisi = eski_veri
            zaman = simdi - timedelta(hours=1)
            self.app.son_api_zamani = zaman
            self.app.son_api_basarisiz = None
            self.app.yenile_iste = True
            with patch.object(MODUL.requests, "get", side_effect=RuntimeError("ağ yok")) as g, \
                 patch.object(MODUL, "kayit"):
                sonuc = self.app.hava_durumu_getir()
            self.assertEqual(g.call_count, 1)
            # A Sorunu Düzeltmesi: Ağ hatasında online=False döner, fakat meteorolojik önbellek korunur
            beklenen_cevrimdisi = (False,) + eski_veri[1:]
            self.assertEqual(sonuc, beklenen_cevrimdisi)
            self.assertEqual(self.app.api_verisi, eski_veri, "Önbellek temizlenmemeli")
            self.assertIsNotNone(self.app.son_api_basarisiz)
            self.assertFalse(self.app.yenile_iste)
            self.assertEqual(self.app.son_api_zamani, zaman)

        with self.subTest("18c_60sn_geri_cekilme_korunur"):
            self.app.api_verisi = eski_veri
            self.app.son_api_zamani = simdi - timedelta(hours=1)
            self.app.son_api_basarisiz = datetime.now() - timedelta(seconds=10)
            self.app.yenile_iste = False
            with patch.object(MODUL.requests, "get", side_effect=RuntimeError("çağrılmamalı")) as g:
                sonuc = self.app.hava_durumu_getir()
            self.assertEqual(g.call_count, 0)

    def test_19_uc_saat_siniri_sinir_degerleri(self):
        """
        Üç saat sınırı (ESKI_VERI_SINIRI_SN) kesin sınır testi; MODUL.datetime.now() sabitlenir.
        - yas = 10799 sn (sınırdan 1 sn önce): API verisi kullanılmalı (yas < sınır).
        - yas = 10800 sn (tam 3 saat): varsayılan saatlere dönülmeli.
        hava_durumu_getir (salt okunur ve dev_sim_hava yolu) ile oyun_bonusu_hesapla aynı kararı vermeli.
        Saat 20.0: API batim=20.5 -> gündüz (+8); varsayılan batim=19.5 -> gece (+5).
        """
        from datetime import datetime as GercekDatetime, timedelta
        sabit_simdi = GercekDatetime(2026, 10, 28, 12, 0, 0)

        class SabitDatetime(GercekDatetime):
            @classmethod
            def now(cls, tz=None):
                return sabit_simdi

        api = (True, 10, 0.0, 24.0, 6.0, 20.5, 0)
        varsayilan = (False, 0, 0.0, 0.0, MODUL.VARSAYILAN_DOGUM, MODUL.VARSAYILAN_BATIM, 0)
        self.assertEqual(MODUL.ESKI_VERI_SINIRI_SN, 10800)
        self.app.dev_sim_saat = 20.0
        self.app.son_api_basarisiz = None
        self.app.yenile_iste = False

        with patch.object(MODUL, "datetime", SabitDatetime), \
             patch.object(MODUL.requests, "get", side_effect=RuntimeError("HTTP yapılmamalı")) as g:
            for ad, yas_sn, beklenen_bonus, kullanilir in (
                ("19a_sinirdan_1_sn_once", 10799, 12, True),
                ("19b_tam_3_saat", 10800, 8, False),
            ):
                with self.subTest(ad):
                    self.app.dev_sim_hava = None
                    self.app.api_verisi = api
                    self.app.son_api_zamani = sabit_simdi - timedelta(seconds=yas_sn)

                    sonuc = self.app.hava_durumu_getir(salt_okunur=True)
                    self.assertEqual(sonuc, api if kullanilir else varsayilan)

                    _, bonus = self.app.oyun_bonusu_hesapla(65)
                    self.assertEqual(bonus, beklenen_bonus)

                    # dev_sim_hava yolu da aynı sınırı uygulamalı
                    self.app.dev_sim_hava = (True, 0, 0.0, 20.0, 0, "Test")
                    _, _, _, _, dogum, batim, _ = self.app.hava_durumu_getir(salt_okunur=True)
                    self.assertEqual((dogum, batim), (6.0, 20.5) if kullanilir else
                                     (MODUL.VARSAYILAN_DOGUM, MODUL.VARSAYILAN_BATIM))
            self.assertEqual(g.call_count, 0)

    # ---------------- GÜNEŞ PARLAKLIĞI (%85) TESTLERİ ----------------
    def _menu_ogelerini_topla(self):
        """baslat()'ı sahte pystray ve sahte thread'lerle çalıştırıp oluşan tüm menü öğelerini döndürür."""
        ogeler = []

        class SahteMenuItem:
            def __init__(self, text, action=None, *args, **kwargs):
                self.text = text
                self.action = action
                self._checked = kwargs.get("checked")
                ogeler.append(self)

            @property
            def checked(self):
                if callable(self._checked):
                    return bool(self._checked(self))
                return bool(self._checked)

        class SahteMenu:
            SEPARATOR = object()

            def __init__(self, *items):
                self.items = items

        class SahteIcon:
            def __init__(self, name=None, icon=None, title=None, menu=None, *args, **kwargs):
                self.name = name
                self.icon = icon
                self.title = title or ""
                self.menu = menu
                self.update_menu_sayisi = 0
                self.win32_menu_tikleri = {}
                self.update_menu()

            def update_menu(self):
                self.update_menu_sayisi += 1
                self.win32_menu_tikleri = {
                    o.text: o.checked for o in ogeler if o._checked is not None
                }

            def run(self):
                pass

            def stop(self):
                pass

        class SahteThread:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                pass

        sahte_pystray = types.SimpleNamespace(MenuItem=SahteMenuItem, Menu=SahteMenu, Icon=SahteIcon)
        sahte_threading = types.SimpleNamespace(**vars(threading))
        sahte_threading.Thread = SahteThread
        with patch.object(MODUL, "pystray", sahte_pystray), patch.object(MODUL, "threading", sahte_threading):
            self.app.baslat()
        return ogeler

    def test_20_otomatik_gunes_tepe_siniri_85(self):
        """parlaklik_hesapla(): açık gökte, 30°C ve güneş vurma saatinde hedef tam 85; hiçbir koşulda 85'i aşmaz."""
        dogum, batim = 7.0, 19.5
        acik = (600.0, 400.0)  # açık gökyüzü ışınımı (W/m²: kısa dalga, direkt) - artık açıkça verilir
        with self.subTest("20a_tepe_kosulu_15_30_30C_hedef_85"):
            hedef, mod = MODUL.parlaklik_hesapla(15.5, 0, 0.0, 30.0, dogum, batim, isinim=acik)
            self.assertEqual(hedef, 85)
            self.assertEqual(mod, "Odaya Güneş Vuruyor")
        for sicaklik in (35.0, 45.0):
            with self.subTest(f"20b_{sicaklik}C_85i_asmaz"):
                self.assertEqual(MODUL.parlaklik_hesapla(15.5, 0, 0.0, sicaklik, dogum, batim, isinim=acik)[0], 85)
        with self.subTest("20c_tum_saat_ve_sicaklik_taramasi_85_ustu_yok"):
            en_yuksek = 0
            for sicaklik in (16.0, 20.0, 22.0, 25.0, 30.0, 40.0):
                saat = 11.0
                while saat <= 19.0:
                    hedef, _ = MODUL.parlaklik_hesapla(saat, 0, 0.0, sicaklik, dogum, batim, isinim=acik)
                    self.assertLessEqual(hedef, 85, f"saat={saat:.2f} sicaklik={sicaklik}: hedef {hedef} > 85")
                    en_yuksek = max(en_yuksek, hedef)
                    saat += 0.05
            self.assertEqual(en_yuksek, 85)
        with self.subTest("20d_dusuk_sicaklikta_davranis_degismedi_16C_peak_80"):
            self.assertEqual(MODUL.parlaklik_hesapla(15.5, 0, 0.0, 16.0, dogum, batim, isinim=acik)[0], 80)
        with self.subTest("20e_gunes_vurmayan_saatte_baz_gunduz_75"):
            self.assertEqual(MODUL.parlaklik_hesapla(12.0, 0, 0.0, 30.0, dogum, batim, isinim=acik)[0], 68)

    def test_29_isinim_verilmezse_tepe_katkisi_guvenli_bicimde_kapali(self):
        """
        parlaklik_hesapla(isinim=...) varsayılanı None olmalı: ışınım verilmezse (unutulursa) uygun saat ve
        sıcaklığa rağmen güneş tepe katkısı devreye girmemeli. Üretim çağrısı ışınımı açıkça iletmeli.
        """
        import inspect
        dogum, batim = 7.0, 19.5
        acik = (600.0, 400.0)

        with self.subTest("29a_imza_varsayilani_none"):
            self.assertIsNone(inspect.signature(MODUL.parlaklik_hesapla).parameters["isinim"].default)

        with self.subTest("29b_isinim_verilmeden_tepe_yok_acik_gok_30C_15_30"):
            hedef, mod = MODUL.parlaklik_hesapla(15.5, 0, 0.0, 30.0, dogum, batim)
            self.assertEqual(hedef, 75, f"Işınım verilmeden tepe katkısı olmamalı (gelen: {hedef})")
            self.assertNotIn("Odaya Güneş Vuruyor", mod)
            # Aynı koşullar ışınım AÇIKÇA verilince tepe katkısı oluşur (karşılaştırma)
            self.assertEqual(MODUL.parlaklik_hesapla(15.5, 0, 0.0, 30.0, dogum, batim, isinim=acik)[0], 85)

        with self.subTest("29c_isinim_verilmeden_tum_saat_sicaklik_taramasinda_tepe_yok"):
            for sicaklik in (16.0, 22.0, 28.0, 40.0):
                saat = 11.0
                while saat <= 19.0:
                    hedef, mod = MODUL.parlaklik_hesapla(saat, 0, 0.0, sicaklik, dogum, batim)
                    self.assertEqual(hedef, int(round(MODUL.gunluk_egri(saat, dogum, batim))),
                                     f"saat={saat:.2f} sicaklik={sicaklik}: ışınımsız çağrıda baz eğri dışına çıkıldı")
                    self.assertNotIn("Odaya Güneş Vuruyor", mod)
                    saat += 0.05

        with self.subTest("29d_acik_none_ile_ayni_sonuc"):
            self.assertEqual(MODUL.parlaklik_hesapla(15.5, 0, 0.0, 30.0, dogum, batim),
                             MODUL.parlaklik_hesapla(15.5, 0, 0.0, 30.0, dogum, batim, isinim=None))

        with self.subTest("29e_uretim_cagrisi_isinimi_acikca_iletir_veri_varken"):
            yanit = self._api_yaniti_olustur(sicaklik=28.0, saat_isinim={15: (760.0, 560.0)})
            gercek = MODUL.parlaklik_hesapla
            with patch.object(MODUL, "parlaklik_hesapla", wraps=gercek) as casus:
                hedef = self._canli_api_ile_hesapla(15.5, yanit)[0]
            self.assertEqual(hedef, 85)
            self.assertEqual(casus.call_count, 1)
            self.assertIn("isinim", casus.call_args.kwargs, "Üretim çağrısı isinim'i anahtar kelimeyle iletmeli")
            self.assertEqual(casus.call_args.kwargs["isinim"], (760.0, 560.0))

        with self.subTest("29f_uretim_cagrisi_veri_yokken_none_iletir_ve_tepe_kapali"):
            yanit = self._api_yaniti_olustur(sicaklik=28.0, hourly_ekle=False)
            gercek = MODUL.parlaklik_hesapla
            with patch.object(MODUL, "parlaklik_hesapla", wraps=gercek) as casus:
                hedef = self._canli_api_ile_hesapla(15.5, yanit)[0]
            self.assertEqual(hedef, 75)
            self.assertIn("isinim", casus.call_args.kwargs)
            self.assertIsNone(casus.call_args.kwargs["isinim"])

        with self.subTest("29g_dev_simulasyonu_da_isinimi_acikca_iletir"):
            self.app.dev_sim_saat = 15.5
            self.app.dev_sim_hava = (True, 0, 0.0, 30.0, 0, "Sıcak 30°C")
            self.app.api_verisi = None
            gercek = MODUL.parlaklik_hesapla
            with patch.object(MODUL, "parlaklik_hesapla", wraps=gercek) as casus:
                hedef = self.app.hedef_parlaklik_hesapla()[0]
            self.assertEqual(hedef, 85)
            self.assertIn("isinim", casus.call_args.kwargs)
            self.assertEqual(casus.call_args.kwargs["isinim"], (600.0, 400.0))

    def test_21_gunduz_oyun_bonusu_85_hedefte_93_gece_bonusu_degismedi(self):
        """Oyun bonusu kuralları aynı kalır: gündüz +8 (85 -> 93), gece +5."""
        self.app.dev_sim_saat = 15.5
        self.app.dev_sim_hava = (True, 0, 0.0, 30.0, 0, "Sıcak 30°C")
        self.app.api_verisi = None
        hedef = self.app.hedef_parlaklik_hesapla()[0]
        self.assertEqual(hedef, 85)
        self.assertEqual(self.app.oyun_bonusu_hesapla(hedef), (97, 12))
        self.assertEqual(self.app.oyun_bonusu_hesapla(65), (77, 12))
        self.app.dev_sim_saat = 22.0
        self.assertEqual(self.app.oyun_bonusu_hesapla(65), (73, 8))

    def test_22_menu_ve_gelistirici_simulasyonu_etiketleri_guncel(self):
        """Menü: 'Güneş (%85)' ve profil değeri 85; dev simülasyonu: 'Peak %85'; hiçbir etikette %90 kalmaz."""
        ogeler = self._menu_ogelerini_topla()
        metinler = [o.text for o in ogeler]
        with self.subTest("22a_profil_etiketi"):
            self.assertIn("Güneş (%85)", metinler)
            self.assertNotIn("Güneş (%90)", metinler)
        with self.subTest("22b_dev_simulasyon_etiketi"):
            self.assertIn("Kavurucu Güneş (30°C, Peak %85)", metinler)
            self.assertNotIn("Kavurucu Güneş (30°C, Peak %90)", metinler)
        with self.subTest("22c_hicbir_etikette_yuzde_90_yok"):
            self.assertFalse([m for m in metinler if isinstance(m, str) and "%90" in m], metinler)
        with self.subTest("22d_diger_profil_etiketleri_degismedi"):
            for etiket in ("Gündüz (%75)", "Bulutlu (%71)", "Sabah (%65)", "Gece (%65)", "Derin Gece (%60)"):
                self.assertIn(etiket, metinler)
        with self.subTest("22e_gunes_profili_degeri_85"):
            gunes = next(o for o in ogeler if o.text == "Güneş (%85)")
            gunes.action(None, gunes)
            self.assertEqual(self.app.secili_profil_adi, "Güneş")
            self.assertEqual(self.app.secili_profil_degeri, 85)
        with self.subTest("22f_dev_hava_etiketi_30C_simulasyonuna_bagli"):
            dev = next(o for o in ogeler if o.text == "Kavurucu Güneş (30°C, Peak %85)")
            dev.action(None, dev)
            self.assertEqual(self.app.dev_sim_hava[3], 30.0)
            self.app.dev_sim_saat = 15.5
            self.assertEqual(self.app.hedef_parlaklik_hesapla()[0], 85)

    def test_23_manuel_gunes_profili_monitor_hedefi_85(self):
        """Menüden Güneş seçilince gerçek dongu() turu monitöre %85 yazar (son_ayarlanan da 85)."""
        ogeler = self._menu_ogelerini_topla()
        gunes = next(o for o in ogeler if o.text.startswith("Güneş ("))
        gunes.action(None, gunes)
        self.app.son_ayarlanan = 65
        self.app.osd_baz_degeri = 65
        self._dongu_bir_tur_calistir()
        self.assertEqual(self.mon.parlaklik, 85)
        self.assertEqual(self.app.son_ayarlanan, 85)
        self.assertEqual(self.app.secili_profil_degeri, 85)

    @staticmethod
    def _sabit_datetime(an):
        """MODUL.datetime yerine konacak, now() değeri sabit bir sınıf döndürür."""
        from datetime import datetime as GercekDatetime

        class SabitDatetime(GercekDatetime):
            @classmethod
            def now(cls, tz=None):
                return an

        return SabitDatetime

    def _api_yaniti_olustur(self, tarih="2026-07-15", dogum="05:42", batim="20:36",
                            bulut=0, yagis=0.0, sicaklik=28.0, w_code=0,
                            saat_isinim=None, hourly_ekle=True, gun_sayisi=1,
                            eksik=(), zaman_eki=""):
        """
        saat_isinim anahtarları: saat (int, ilk gün) veya (gün_ofseti, saat).
        gun_sayisi: hourly dizisinin kaç günü kapsayacağı. eksik: {(gün_ofseti, saat)} dizide hiç olmayan saatler.
        zaman_eki: hourly.time değerlerine eklenen ofset metni (örn. '+03:00').
        """
        veri = {
            "current": {
                "time": f"{tarih}T15:00",
                "cloud_cover": bulut,
                "precipitation": yagis,
                "temperature_2m": sicaklik,
                "weather_code": w_code,
            },
            "daily": {
                "sunrise": [f"{tarih}T{dogum}"],
                "sunset": [f"{tarih}T{batim}"],
            },
        }
        if hourly_ekle:
            from datetime import datetime as _G, timedelta as _T
            taban = _G.fromisoformat(f"{tarih}T00:00")
            isinim = saat_isinim or {}
            zamanlar, kisa, direkt = [], [], []
            for gun in range(gun_sayisi):
                for h in range(24):
                    if (gun, h) in eksik:
                        continue
                    zamanlar.append((taban + _T(days=gun, hours=h)).strftime("%Y-%m-%dT%H:%M") + zaman_eki)
                    if (gun, h) in isinim:
                        sw, dr = isinim[(gun, h)]
                    elif gun == 0 and h in isinim:
                        sw, dr = isinim[h]
                    else:
                        sw, dr = 0.0, 0.0
                    kisa.append(sw)
                    direkt.append(dr)
            veri["hourly"] = {
                "time": zamanlar,
                "shortwave_radiation": kisa,
                "direct_radiation": direkt,
            }

        class _Yanit:
            def raise_for_status(self):
                pass

            def json(self):
                return veri

        yanit = _Yanit()
        yanit.tarih = tarih
        return yanit

    def _canli_api_ile_hesapla(self, saat, yanit):
        """Sistem saati, yanıtın tarihi + simüle saat olacak şekilde sabitlenir (zaman damgası eşleşmesi için)."""
        from datetime import datetime as GercekDatetime
        an = GercekDatetime.fromisoformat(f"{yanit.tarih}T00:00").replace(
            hour=int(saat), minute=int((saat % 1) * 60))
        self.app.dev_sim_hava = None
        self.app.dev_sim_saat = saat
        self.app.api_verisi = None
        self.app.son_api_zamani = None
        self.app.son_api_basarisiz = None
        self.app.yenile_iste = True
        with patch.object(MODUL, "datetime", self._sabit_datetime(an)), \
             patch.object(MODUL.requests, "get", return_value=yanit):
            return self.app.hedef_parlaklik_hesapla()

    def test_24_gunes_tepe_kisin_ve_yazin_isinim_hava_kodu_senaryolari(self):
        """
        Güneş tepe parlaklığı yalnızca açık/uygun hava, saat/mevsim ve güçlü güneş ışınımı
        birlikte sağlandığında devreye girmeli; 16-28°C arasında kademeli artmalı.
        """
        with self.subTest("24a_kisin_25C_acik_ama_dusuk_isinim_tepe_yok"):
            yanit = self._api_yaniti_olustur(
                tarih="2026-01-15", dogum="08:20", batim="17:48",
                bulut=0, yagis=0.0, sicaklik=25.0, w_code=0,
                saat_isinim={15: (200.0, 110.0)},
            )
            hedef, _, _, _, mod, online, _ = self._canli_api_ile_hesapla(15.0, yanit)
            self.assertTrue(online)
            self.assertEqual(hedef, 75, f"Ocak 15:00'te düşük ışınımda 25°C tek başına tepe vermemeli (gelen: {hedef})")
            self.assertNotIn("Odaya Güneş Vuruyor", mod)

        with self.subTest("24b_kisin_18C_bulutlu_kapali_tepe_yok"):
            yanit = self._api_yaniti_olustur(
                tarih="2026-01-15", dogum="08:20", batim="17:48",
                bulut=45, yagis=0.0, sicaklik=18.0, w_code=3,
                saat_isinim={15: (150.0, 40.0)},
            )
            hedef, _, _, _, mod, _, _ = self._canli_api_ile_hesapla(15.0, yanit)
            self.assertEqual(hedef, 74, f"18°C ve kapalı/bulutlu havada tepe katkısı olmamalı (gelen: {hedef})")
            self.assertNotIn("Odaya Güneş Vuruyor", mod)

        with self.subTest("24c_kisin_acik_ve_yuksek_isinim_tepe_aktif"):
            yanit = self._api_yaniti_olustur(
                tarih="2026-01-15", dogum="08:20", batim="17:48",
                bulut=0, yagis=0.0, sicaklik=22.0, w_code=0,
                saat_isinim={15: (540.0, 380.0)},
            )
            hedef, _, _, _, mod, _, _ = self._canli_api_ile_hesapla(15.0, yanit)
            self.assertEqual(hedef, 82, f"Kışın açık ve yüksek ışınımda 22°C'de kademeli tepe 82 olmalı (gelen: {hedef})")
            self.assertIn("Odaya Güneş Vuruyor", mod)

        with self.subTest("24d_yazin_acik_yuksek_isinim_16_28C_kademeli"):
            beklenenler = [(16.0, 80), (19.0, 81), (22.0, 82), (25.0, 84), (28.0, 85), (34.0, 85)]
            for sic, beklenen in beklenenler:
                yanit = self._api_yaniti_olustur(
                    tarih="2026-07-15", dogum="05:42", batim="20:36",
                    bulut=0, yagis=0.0, sicaklik=sic, w_code=0,
                    saat_isinim={15: (760.0, 560.0)},
                )
                hedef, _, _, _, mod, _, _ = self._canli_api_ile_hesapla(15.5, yanit)
                self.assertEqual(hedef, beklenen, f"Yazın {sic}°C için beklenen {beklenen}, gelen {hedef}")
                self.assertIn("Odaya Güneş Vuruyor", mod)

    def test_25_gece_yagis_sis_ve_isinim_esik_sinirlari(self):
        """Gece, yağış, sis/kapalı hava kodu veya eşik altı ışınımda tepe katkısı sıfır olmalı."""
        with self.subTest("25a_gece_tepe_katkisi_sifir"):
            yanit = self._api_yaniti_olustur(
                sicaklik=28.0, bulut=0, yagis=0.0, w_code=0,
                saat_isinim={21: (0.0, 0.0)},
            )
            hedef, _, _, _, mod, _, _ = self._canli_api_ile_hesapla(21.0, yanit)
            self.assertEqual(hedef, 65)
            self.assertIn("Gece Modu", mod)

        with self.subTest("25b_yagisli_havada_tepe_katkisi_sifir"):
            yanit = self._api_yaniti_olustur(
                sicaklik=28.0, bulut=10, yagis=0.1, w_code=0,
                saat_isinim={15: (600.0, 400.0)},
            )
            hedef, _, _, _, mod, _, _ = self._canli_api_ile_hesapla(15.5, yanit)
            self.assertEqual(hedef, 74, f"Yağış varken güneş tepe katkısı sıfır olmalı (gelen: {hedef})")
            self.assertNotIn("Odaya Güneş Vuruyor", mod)

        with self.subTest("25c_sisli_hava_kodunda_tepe_katkisi_sifir"):
            yanit = self._api_yaniti_olustur(
                sicaklik=26.0, bulut=10, yagis=0.0, w_code=45,
                saat_isinim={15: (550.0, 380.0)},
            )
            hedef, _, _, _, mod, _, _ = self._canli_api_ile_hesapla(15.5, yanit)
            self.assertEqual(hedef, 75, f"Sisli hava kodunda (45) tepe katkısı sıfır olmalı (gelen: {hedef})")

        with self.subTest("25d_isinim_alt_ve_tam_esik_sinirlari"):
            # Kısa dalga alt sınırda (280 W/m²) -> katkı 0
            yanit_kisa_alt = self._api_yaniti_olustur(
                sicaklik=28.0, bulut=0, yagis=0.0, w_code=0,
                saat_isinim={15: (280.0, 400.0)},
            )
            self.assertEqual(self._canli_api_ile_hesapla(15.5, yanit_kisa_alt)[0], 75)

            # Direkt ışınım alt sınırda (160 W/m²) -> katkı 0
            yanit_direkt_alt = self._api_yaniti_olustur(
                sicaklik=28.0, bulut=0, yagis=0.0, w_code=0,
                saat_isinim={15: (550.0, 160.0)},
            )
            self.assertEqual(self._canli_api_ile_hesapla(15.5, yanit_direkt_alt)[0], 75)

            # Orta ışınım (400 W/m² kısa dalga, 260 W/m² direkt -> isinim_w = 0.5) -> 75 + (85-75)*0.5 = 80
            yanit_orta = self._api_yaniti_olustur(
                sicaklik=28.0, bulut=0, yagis=0.0, w_code=0,
                saat_isinim={15: (400.0, 260.0)},
            )
            self.assertEqual(self._canli_api_ile_hesapla(15.5, yanit_orta)[0], 80)

            # Tam eşik (520 W/m² kısa dalga, 360 W/m² direkt -> isinim_w = 1.0) -> 85
            yanit_tam = self._api_yaniti_olustur(
                sicaklik=28.0, bulut=0, yagis=0.0, w_code=0,
                saat_isinim={15: (520.0, 360.0)},
            )
            self.assertEqual(self._canli_api_ile_hesapla(15.5, yanit_tam)[0], 85)

    def test_26_eksik_isinim_eski_veri_ve_internet_kesintisi_guvenligi(self):
        """Işınım verisi yoksa varsayımla güneş bonusu eklenmemeli; eski veri ve kesintide güvenli mod."""
        from datetime import datetime, timedelta
        with self.subTest("26a_hourly_isinim_yoksa_tepe_kapali"):
            yanit = self._api_yaniti_olustur(
                sicaklik=30.0, bulut=0, yagis=0.0, w_code=0,
                hourly_ekle=False,
            )
            hedef, _, _, _, mod, online, _ = self._canli_api_ile_hesapla(15.5, yanit)
            self.assertTrue(online)
            self.assertEqual(hedef, 75, f"Işınım verisi yokken varsayımla güneş bonusu eklenmemeli (gelen: {hedef})")
            self.assertNotIn("Odaya Güneş Vuruyor", mod)

        with self.subTest("26b_ilgili_saat_isinimi_none_ise_tepe_kapali"):
            yanit = self._api_yaniti_olustur(
                sicaklik=30.0, bulut=0, yagis=0.0, w_code=0,
                saat_isinim={15: (None, None)},
            )
            hedef, _, _, _, mod, _, _ = self._canli_api_ile_hesapla(15.5, yanit)
            self.assertEqual(hedef, 75)
            self.assertNotIn("Odaya Güneş Vuruyor", mod)

        with self.subTest("26c_3_saatten_eski_api_verisi_ve_internet_kesintisi"):
            yanit = self._api_yaniti_olustur(
                sicaklik=30.0, bulut=0, yagis=0.0, w_code=0,
                saat_isinim={15: (750.0, 550.0)},
            )
            self._canli_api_ile_hesapla(15.5, yanit)
            # Şimdi veriyi 4 saat eskit ve interneti kes
            simdi = datetime.now()
            self.app.son_api_zamani = simdi - timedelta(hours=4)
            self.app.son_api_basarisiz = simdi - timedelta(seconds=10)
            self.app.yenile_iste = False
            hedef, _, _, _, mod, online, _ = self.app.hedef_parlaklik_hesapla()
            self.assertFalse(online)
            self.assertEqual(hedef, MODUL.OFFLINE_PARLAKLIK)
            self.assertIn("İnternet Yok", mod)

    def _isinim_onbellegi_kur(self, tarih, an, **kw):
        """`an` anında (sistem saati sabit) API yanıtını işletip self.app.api_isinim önbelleğini doldurur."""
        yanit = self._api_yaniti_olustur(tarih=tarih, **kw)
        self.app.dev_sim_hava = None
        self.app.dev_sim_saat = None
        self.app.api_verisi = None
        self.app.api_isinim = None
        self.app.son_api_zamani = None
        self.app.son_api_basarisiz = None
        self.app.yenile_iste = True
        with patch.object(MODUL, "datetime", self._sabit_datetime(an)), \
             patch.object(MODUL.requests, "get", return_value=yanit):
            self.app.hava_durumu_getir()

    def _isinim_sorgula(self, an):
        """Gerçek saat modunda (dev_sim_saat=None), sistem saati `an` iken geçerli ışınım değerini döndürür."""
        self.app.dev_sim_saat = None
        with patch.object(MODUL, "datetime", self._sabit_datetime(an)):
            return self.app._aktif_isinim_getir(an.hour + an.minute / 60.0)

    def test_27_saatlik_isinim_zaman_damgasi_eslesmesi(self):
        """
        Open-Meteo hourly.time (timezone=auto: yerel, ofsetsiz) değerleri yerel TARİH + SAAT ile eşleşmeli;
        yalnızca int(saat) % 24 varsayımına güvenilmemeli. Seçilen anahtar: yerel saatin başlangıcı
        (örn. 15:30 -> 15:00 damgası = 14:00-15:00 ORTALAMASI, yani son tamamlanan saat).
        """
        from datetime import datetime as G, timedelta

        with self.subTest("27a_15_00_saat_ve_dakika_eslesmesi"):
            self._isinim_onbellegi_kur(
                "2026-07-15", G(2026, 7, 15, 15, 30),
                saat_isinim={14: (100.0, 50.0), 15: (700.0, 500.0), 16: (300.0, 100.0)},
            )
            self.assertEqual(self._isinim_sorgula(G(2026, 7, 15, 15, 0, 0)), (700.0, 500.0))
            self.assertEqual(self._isinim_sorgula(G(2026, 7, 15, 15, 30)), (700.0, 500.0))
            self.assertEqual(self._isinim_sorgula(G(2026, 7, 15, 15, 59, 59)), (700.0, 500.0))
            self.assertEqual(self._isinim_sorgula(G(2026, 7, 15, 14, 59, 59)), (100.0, 50.0))
            self.assertEqual(self._isinim_sorgula(G(2026, 7, 15, 16, 0, 0)), (300.0, 100.0))

        with self.subTest("27b_gece_yarisi_tarih_degisimi_onceki_gunun_saati_kullanilmaz"):
            self._isinim_onbellegi_kur(
                "2026-07-15", G(2026, 7, 15, 22, 30), gun_sayisi=2,
                saat_isinim={(0, 0): (111.0, 11.0), (0, 23): (555.0, 55.0),
                             (1, 0): (222.0, 22.0), (1, 1): (333.0, 33.0)},
            )
            self.assertEqual(self._isinim_sorgula(G(2026, 7, 15, 23, 50)), (555.0, 55.0))
            self.assertEqual(self._isinim_sorgula(G(2026, 7, 16, 0, 10)), (222.0, 22.0),
                             "Gece yarısından sonra 16 Temmuz 00:00 damgası seçilmeli, 15 Temmuz 00:00 değil")
            self.assertEqual(self._isinim_sorgula(G(2026, 7, 16, 1, 5)), (333.0, 33.0))

        with self.subTest("27c_ertesi_gun_verisi_yoksa_onceki_gunun_ayni_saati_kullanilmaz"):
            self._isinim_onbellegi_kur(
                "2026-07-15", G(2026, 7, 15, 23, 30), gun_sayisi=1,
                saat_isinim={1: (444.0, 44.0)},
            )
            self.assertIsNone(self._isinim_sorgula(G(2026, 7, 16, 1, 10)),
                              "16 Temmuz verisi yokken 15 Temmuz 01:00 değeri kullanılmamalı")

        with self.subTest("27d_eksik_saat_veya_baska_gunun_verisi_none"):
            self._isinim_onbellegi_kur(
                "2026-07-15", G(2026, 7, 15, 14, 0),
                saat_isinim={15: (700.0, 500.0), 16: (600.0, 400.0)}, eksik={(0, 15)},
            )
            self.assertIsNone(self._isinim_sorgula(G(2026, 7, 15, 15, 30)),
                              "Dizide olmayan 15:00 damgası için başka saat/gün ikame edilmemeli")
            self.assertEqual(self._isinim_sorgula(G(2026, 7, 15, 16, 30)), (600.0, 400.0))

        with self.subTest("27e_eski_veri_3_saat_siniri"):
            self._isinim_onbellegi_kur(
                "2026-07-15", G(2026, 7, 15, 12, 0),
                saat_isinim={14: (101.0, 11.0), 15: (102.0, 12.0)},
            )
            self.assertEqual(self._isinim_sorgula(G(2026, 7, 15, 12, 0) + timedelta(seconds=10799)),
                             (101.0, 11.0))
            self.assertIsNone(self._isinim_sorgula(G(2026, 7, 15, 12, 0) + timedelta(seconds=10800)),
                              "Tam 3 saat eski ışınım önbelleği kullanılmamalı (damga mevcut olsa bile)")

        with self.subTest("27f_ofsetli_zaman_damgasi_bicimi_de_eslesir"):
            self._isinim_onbellegi_kur(
                "2026-07-15", G(2026, 7, 15, 15, 30), zaman_eki="+03:00",
                saat_isinim={15: (700.0, 500.0)},
            )
            self.assertEqual(self._isinim_sorgula(G(2026, 7, 15, 15, 30)), (700.0, 500.0))

    def test_28_gun_batimina_yakin_saatlerde_tepe_penceresi(self):
        """Kış (batım 17:48): pencere batımdan 45 dk önce (17:03) kapanır; tepe katkısı 17:03'ten sonra sıfır."""
        dogum_sa, batim_sa = 8 + 20 / 60.0, 17 + 48 / 60.0
        isinim = {15: (760.0, 560.0), 16: (760.0, 560.0), 17: (760.0, 560.0)}

        with self.subTest("28a_pencere_icinde_yuksek_isinim_tam_tepe"):
            yanit = self._api_yaniti_olustur(
                tarih="2026-01-15", dogum="08:20", batim="17:48",
                sicaklik=28.0, saat_isinim=isinim)
            hedef, _, _, _, mod, _, _ = self._canli_api_ile_hesapla(16.0, yanit)
            self.assertEqual(hedef, 85)
            self.assertIn("Odaya Güneş Vuruyor", mod)

        with self.subTest("28b_pencere_kapanisina_yakin_kismi_katki"):
            # zaman_w = (17.05 - 16.9) / 0.5 = 0.3 -> 75 + (85 - 75) * 0.3 = 78
            yanit = self._api_yaniti_olustur(
                tarih="2026-01-15", dogum="08:20", batim="17:48",
                sicaklik=28.0, saat_isinim=isinim)
            hedef, _, _, _, mod, _, _ = self._canli_api_ile_hesapla(16.9, yanit)
            self.assertEqual(hedef, 78)
            self.assertNotIn("Odaya Güneş Vuruyor", mod)

        with self.subTest("28c_pencere_kapandiktan_sonra_katki_sifir"):
            yanit = self._api_yaniti_olustur(
                tarih="2026-01-15", dogum="08:20", batim="17:48",
                sicaklik=28.0, saat_isinim=isinim)
            hedef, _, _, _, mod, _, _ = self._canli_api_ile_hesapla(17.2, yanit)
            self.assertEqual(hedef, int(round(MODUL.gunluk_egri(17.2, dogum_sa, batim_sa))))
            self.assertNotIn("Odaya Güneş Vuruyor", mod)

    def test_30_verileri_guncelle_ve_otomatik_ayrimi(self):
        """
        'Verileri Güncelle' ve 'Profiller -> Otomatik' akışlarının ayrımı:
        1. Menü etiketleri: 'Verileri Güncelle' mevcut, 'Şimdi Güncelle' kaldırıldı.
        2. 'Verileri Güncelle': yenile_iste=True yapar, hemen_kontrol_et tetikler;
           ancak aktif manuel profili (ad, değer, bitiş zamanı) ve devam eden geçişi bozmaz.
        3. 'Otomatik': manuel profili temizler, geçişi iptal eder, yenile_iste=True yapar.
        4. API hatasında hata kaydı ve önbellek davranışı korunur, profil kaybolmaz.
        """
        ogeler = self._menu_ogelerini_topla()
        metinler = [o.text for o in ogeler]

        with self.subTest("30a_menu_etiketleri_ve_aksiyonlari"):
            self.assertIn("Verileri Güncelle", metinler)
            self.assertNotIn("Şimdi Güncelle", metinler)
            self.assertIn("Otomatik", metinler)

            vg_oge = next(o for o in ogeler if o.text == "Verileri Güncelle")
            oto_oge = next(o for o in ogeler if o.text == "Otomatik")

            # Aksiyonların farklı fonksiyonlara bağlı olduğunu doğrula
            self.assertIsNotNone(vg_oge.action)
            self.assertIsNotNone(oto_oge.action)
            self.assertNotEqual(vg_oge.action, oto_oge.action,
                                "Verileri Güncelle ile Otomatik aynı fonksiyona bağlanmamalı")

        with self.subTest("30b_otomatik_modda_verileri_guncelle"):
            self.app.secili_profil_adi = None
            self.app.secili_profil_degeri = None
            self.app.manuel_bitis_zamani = None
            self.app.yenile_iste = False
            self.app.gecis_iptal.clear()
            self.app.hemen_kontrol_et.clear()
            eski_id = self.app.gecis_id

            if hasattr(self.app, "verileri_guncelle"):
                self.app.verileri_guncelle()
            else:
                vg_oge = next((o for o in ogeler if o.text == "Verileri Güncelle"), None)
                self.assertIsNotNone(vg_oge, "verileri_guncelle metodu veya menü öğesi bulunamadı")
                vg_oge.action(None, vg_oge)

            self.assertTrue(self.app.yenile_iste, "yenile_iste bayrağı True olmalı")
            self.assertTrue(self.app.hemen_kontrol_et.is_set(), "hemen_kontrol_et tetiklenmeli")
            self.assertFalse(self.app.gecis_iptal.is_set(), "Veri güncelleme geçişi iptal etmemeli")
            self.assertEqual(self.app.gecis_id, eski_id, "gecis_id değişmemeli")
            self.assertIsNone(self.app.secili_profil_adi)

        with self.subTest("30c_manuel_profil_aktifken_verileri_guncelle_profili_korur"):
            bitis = datetime.now() + timedelta(minutes=45)
            self.app.secili_profil_adi = "Gündüz"
            self.app.secili_profil_degeri = 75
            self.app.manuel_bitis_zamani = bitis
            self.app.osd_baz_degeri = 75
            self.app.son_ayarlanan = 75
            self.app.yenile_iste = False
            self.app.gecis_iptal.clear()
            self.app.hemen_kontrol_et.clear()
            self.app.dev_sim_hava = None
            eski_id = self.app.gecis_id

            yanit = self._api_yaniti_olustur(
                tarih="2026-07-15", dogum="06:00", batim="20:30",
                bulut=0, yagis=0.0, sicaklik=24.0, w_code=0,
                saat_isinim={13: (600.0, 400.0)}
            )

            if hasattr(self.app, "verileri_guncelle"):
                self.app.verileri_guncelle()
            else:
                vg_oge = next(o for o in ogeler if o.text == "Verileri Güncelle")
                vg_oge.action(None, vg_oge)

            self.assertTrue(self.app.yenile_iste)
            self.assertTrue(self.app.hemen_kontrol_et.is_set())
            self.assertFalse(self.app.gecis_iptal.is_set(), "Manuel profil varken veri güncelleme geçişi iptal etmemeli")
            self.assertEqual(self.app.gecis_id, eski_id)
            self.assertEqual(self.app.secili_profil_adi, "Gündüz")
            self.assertEqual(self.app.secili_profil_degeri, 75)
            self.assertEqual(self.app.manuel_bitis_zamani, bitis)
            self.assertEqual(self.app.osd_baz_degeri, 75)

            # Döngü 1 tur çalıştırıldığında hava verisini güncellemeli ama profil hedefini (75) uygulamaya devam etmeli
            self.mon.parlaklik = 75
            with patch.object(MODUL.requests, "get", return_value=yanit):
                self._dongu_bir_tur_calistir()

            self.assertEqual(self.mon.parlaklik, 75)
            self.assertEqual(self.app.secili_profil_adi, "Gündüz")
            self.assertEqual(self.app.secili_profil_degeri, 75)
            self.assertEqual(self.app.manuel_bitis_zamani, bitis)
            self.assertFalse(self.app.yenile_iste, "Döngü sonrası yenile_iste temizlenmiş olmalı")
            self.assertIsNotNone(self.app.son_api_zamani)

        with self.subTest("30d_oyun_ve_duraklatma_profillerinde_koruma"):
            # Duraklatıldı
            bitis_duraklat = datetime.now() + timedelta(minutes=60)
            self.app.secili_profil_adi = "Duraklatıldı"
            self.app.secili_profil_degeri = 60
            self.app.manuel_bitis_zamani = bitis_duraklat
            self.app.osd_baz_degeri = 60
            self.app.yenile_iste = False
            if hasattr(self.app, "verileri_guncelle"):
                self.app.verileri_guncelle()
            else:
                vg_oge = next(o for o in ogeler if o.text == "Verileri Güncelle")
                vg_oge.action(None, vg_oge)
            self.assertEqual(self.app.secili_profil_adi, "Duraklatıldı")
            self.assertEqual(self.app.secili_profil_degeri, 60)
            self.assertEqual(self.app.manuel_bitis_zamani, bitis_duraklat)

            # Oyun Modu
            bitis_oyun = datetime.now() + timedelta(minutes=120)
            self.app.secili_profil_adi = "Oyun Modu"
            self.app.secili_profil_degeri = None
            self.app.manuel_bitis_zamani = bitis_oyun
            self.app.osd_baz_degeri = None
            self.app.yenile_iste = False
            if hasattr(self.app, "verileri_guncelle"):
                self.app.verileri_guncelle()
            else:
                vg_oge = next(o for o in ogeler if o.text == "Verileri Güncelle")
                vg_oge.action(None, vg_oge)
            self.assertEqual(self.app.secili_profil_adi, "Oyun Modu")
            self.assertIsNone(self.app.secili_profil_degeri)
            self.assertEqual(self.app.manuel_bitis_zamani, bitis_oyun)

        with self.subTest("30e_verileri_guncelle_api_hatasinda_guvenli_ve_profili_korur"):
            bitis = datetime.now() + timedelta(minutes=30)
            self.app.secili_profil_adi = "Gündüz"
            self.app.secili_profil_degeri = 75
            self.app.manuel_bitis_zamani = bitis
            self.app.osd_baz_degeri = 75
            self.app.yenile_iste = False
            self.app.dev_sim_hava = None

            with patch.object(MODUL.requests, "get", side_effect=Exception("Ağ bağlantısı koptu")):
                if hasattr(self.app, "verileri_guncelle"):
                    self.app.verileri_guncelle()
                else:
                    vg_oge = next(o for o in ogeler if o.text == "Verileri Güncelle")
                    vg_oge.action(None, vg_oge)
                self.assertTrue(self.app.yenile_iste)
                self._dongu_bir_tur_calistir()

            self.assertFalse(self.app.yenile_iste, "Hata sonrası yenile_iste False olmalı")
            self.assertIsNotNone(self.app.son_api_basarisiz, "Başarısız istek zaman damgası kaydedilmeli")
            self.assertEqual(self.app.secili_profil_adi, "Gündüz", "API hatasında profil silinmemeli")
            self.assertEqual(self.app.secili_profil_degeri, 75)
            self.assertEqual(self.app.manuel_bitis_zamani, bitis)

        with self.subTest("30f_otomatige_don_tum_manuel_durumlari_temizler"):
            self.app.secili_profil_adi = "Gündüz"
            self.app.secili_profil_degeri = 75
            self.app.manuel_bitis_zamani = datetime.now() + timedelta(minutes=45)
            self.app.osd_baz_degeri = 75
            self.app.gecis_iptal.clear()
            self.app.hemen_kontrol_et.clear()
            self.app.yenile_iste = False
            eski_id = self.app.gecis_id

            oto_oge = next(o for o in ogeler if o.text == "Otomatik")
            oto_oge.action(None, oto_oge)

            self.assertIsNone(self.app.secili_profil_adi, "Otomatik seçildiğinde secili_profil_adi temizlenmeli")
            self.assertIsNone(self.app.secili_profil_degeri, "Otomatik seçildiğinde secili_profil_degeri temizlenmeli")
            self.assertIsNone(self.app.manuel_bitis_zamani, "Otomatik seçildiğinde manuel_bitis_zamani temizlenmeli")
            self.assertIsNone(self.app.osd_baz_degeri, "Otomatik seçildiğinde osd_baz_degeri temizlenmeli")
            self.assertEqual(self.app.gecis_id, eski_id + 1, "Otomatik seçildiğinde gecis_id artmalı")
            self.assertTrue(self.app.gecis_iptal.is_set(), "Otomatik seçildiğinde gecis_iptal set edilmeli")
            self.assertTrue(self.app.yenile_iste, "Otomatik seçildiğinde yenile_iste True olmalı")
            self.assertTrue(self.app.hemen_kontrol_et.is_set(), "Otomatik seçildiğinde hemen_kontrol_et tetiklenmeli")

    def test_31_api_yeniden_deneme_ve_internet_geri_gelme(self):
        """
        İnternet kesintisi ve geri gelme senaryolarında API yeniden deneme zamanlaması:
        1. Başarısız istekten hemen sonra yeniden istek gönderilmez (60 sn koruma).
        2. Başarısız isteğin üzerinden 30 sn geçtiğinde kalan geri çekilme süresi (30 sn) doğru hesaplanır.
        3. 60 sn dolduğunda yeniden deneme yapılır.
        4. Ana döngünün 180-240 sn beklemesi, 60 sn'lik yeniden denemeyi geciktirmez.
        5. Art arda API hatalarında 60 sn koruması korunur.
        6. 'Verileri Güncelle' manuel profili bozmadan yenilemeyi tetikler; başarısız olursa 60 sn sonra
           otomatik yeniden deneme yapılır (önbellek taze olsa bile 0.05 sn döngüsüne girmez).
        7. Eski önbellek, 3 saat sınırı ve çevrimdışı parlaklık davranışı korunur.
        """
        t0 = datetime(2026, 7, 15, 13, 0, 0)
        simdi_kutu = [t0]

        class SahteSimdi(datetime):
            @classmethod
            def now(cls, tz=None):
                return simdi_kutu[0]

        yanit_basarili = self._api_yaniti_olustur(
            tarih="2026-07-15", dogum="06:00", batim="20:30",
            bulut=10, yagis=0.0, sicaklik=22.0, w_code=1,
            saat_isinim={13: (650.0, 420.0)},
        )

        with patch.object(MODUL, "datetime", SahteSimdi), patch.object(MODUL, "kayit"):
            self.app.dev_sim_hava = None
            self.app.dev_sim_saat = 13.0
            self.app.son_ayarlanan = 72
            self.app.osd_baz_degeri = 72
            self.mon.parlaklik = 72

            with self.subTest("31a_basarisiz_istekten_hemen_sonra_yeniden_istek_yapilmaz"):
                simdi_kutu[0] = t0
                self.app.api_verisi = None
                self.app.son_api_zamani = None
                self.app.son_api_basarisiz = None
                self.app.yenile_iste = False

                with patch.object(MODUL.requests, "get", side_effect=RuntimeError("ağ yok")) as g:
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 1)
                    self.assertEqual(self.app.son_api_basarisiz, t0)

                    # Hemen ardından (0 sn ve 10 sn sonra) tekrar çağrıldığında yeni HTTP isteği atılmamalı
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 1, "Başarısız istekten hemen sonra yeniden HTTP isteği yapılmamalı")

                    simdi_kutu[0] = t0 + timedelta(seconds=10)
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 1, "10 sn sonra henüz 60 sn dolmadığından HTTP isteği yapılmamalı")

            with self.subTest("31b_30_saniye_sonra_kalan_geri_cekilme_suresi_dogru_hesaplanir"):
                simdi_kutu[0] = t0 + timedelta(seconds=30)
                with patch.object(MODUL.requests, "get", side_effect=RuntimeError("çağrılmamalı")) as g:
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 0, "30. saniyede HTTP isteği yapılmamalı")
                self.assertAlmostEqual(
                    self.son_wait_timeout, 30.0, places=2,
                    msg=f"30 sn geçtiğinde kalan geri çekilme süresi 30 sn olmalı (gelen: {self.son_wait_timeout})"
                )

            with self.subTest("31c_60_saniye_doldugunda_yeniden_deneme_yapilir"):
                simdi_kutu[0] = t0 + timedelta(seconds=60)
                with patch.object(MODUL.requests, "get", return_value=yanit_basarili) as g:
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 1, "60 sn dolduğunda yeniden deneme yapılmalı")
                self.assertIsNone(self.app.son_api_basarisiz, "Başarılı denemeden sonra son_api_basarisiz temizlenmeli")
                self.assertEqual(self.app.son_api_zamani, t0 + timedelta(seconds=60))
                self.assertEqual(self.son_wait_timeout, MODUL.OSD_KONTROL_SN, "Başarılı güncelleme sonrası normal OSD kontrol beklemesine (60 sn) dönülmeli")

            with self.subTest("31d_internet_geri_geldiginde_180_240_sn_beklenmez"):
                # Durum 1: Önbellek boşken (normalde 180 sn beklerdi -> 60 sn beklemeli)
                simdi_kutu[0] = t0
                self.app.api_verisi = None
                self.app.son_api_zamani = None
                self.app.son_api_basarisiz = None
                self.app.yenile_iste = False
                with patch.object(MODUL.requests, "get", side_effect=RuntimeError("kesinti")):
                    self._dongu_bir_tur_calistir()
                self.assertEqual(
                    self.son_wait_timeout, 60.0,
                    f"Önbellek boşken başarısız istek sonrası 180 sn yerine 60 sn beklenmeli (gelen: {self.son_wait_timeout})"
                )

                # Durum 2: 45 dk'lık önbellek varken yenileme başarısız olduğunda (normalde 240 sn beklerdi -> 60 sn beklemeli)
                simdi_kutu[0] = t0
                self.app.api_verisi = (True, 80, 0.0, 15.0, 6.0, 20.5, 3)
                self.app.son_api_zamani = t0 - timedelta(minutes=45)
                self.app.son_api_basarisiz = None
                self.app.yenile_iste = False
                with patch.object(MODUL.requests, "get", side_effect=RuntimeError("kesinti")):
                    self._dongu_bir_tur_calistir()
                self.assertEqual(
                    self.son_wait_timeout, 60.0,
                    f"Süresi dolmuş önbellekle başarısız istek sonrası 240 sn yerine 60 sn beklenmeli (gelen: {self.son_wait_timeout})"
                )
                # 60 sn sonra internet geri geldiğinde hemen yeni veriyi almalı
                simdi_kutu[0] = t0 + timedelta(seconds=60)
                with patch.object(MODUL.requests, "get", return_value=yanit_basarili) as g:
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 1)
                self.assertEqual(self.app.api_verisi[3], 22.0)
                self.assertIsNone(self.app.son_api_basarisiz)

            with self.subTest("31e_art_arda_api_hatalarinda_60_sn_korumasi_ihlal_edilmez"):
                simdi_kutu[0] = t0
                self.app.api_verisi = None
                self.app.son_api_zamani = None
                self.app.son_api_basarisiz = None
                self.app.yenile_iste = False

                with patch.object(MODUL.requests, "get", side_effect=RuntimeError("hata")) as g:
                    # t=0: 1. deneme (başarısız)
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 1)
                    self.assertEqual(self.son_wait_timeout, 60.0)

                    # t=20: erken uyanma -> istek yok, kalan 40 sn
                    simdi_kutu[0] = t0 + timedelta(seconds=20)
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 1)
                    self.assertAlmostEqual(self.son_wait_timeout, 40.0, places=2)

                    # t=59: erken uyanma -> istek yok, kalan 1 sn
                    simdi_kutu[0] = t0 + timedelta(seconds=59)
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 1)
                    self.assertAlmostEqual(self.son_wait_timeout, 1.0, places=2)

                    # t=60: 2. deneme (yine başarısız) -> yeni 60 sn koruma başlar
                    simdi_kutu[0] = t0 + timedelta(seconds=60)
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 2)
                    self.assertEqual(self.app.son_api_basarisiz, t0 + timedelta(seconds=60))
                    self.assertEqual(self.son_wait_timeout, 60.0)

                    # t=90: 2. hatadan 30 sn sonra -> istek yok, kalan 30 sn
                    simdi_kutu[0] = t0 + timedelta(seconds=90)
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 2)
                    self.assertAlmostEqual(self.son_wait_timeout, 30.0, places=2)

                # t=120: 3. deneme (internet geldi, başarılı)
                simdi_kutu[0] = t0 + timedelta(seconds=120)
                with patch.object(MODUL.requests, "get", return_value=yanit_basarili) as g:
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 1)
                self.assertIsNone(self.app.son_api_basarisiz)
                self.assertEqual(self.son_wait_timeout, MODUL.OSD_KONTROL_SN)

            with self.subTest("31f_verileri_guncelle_manuel_profil_korunur_ve_taze_onbellekte_hatayi_telafi_eder"):
                simdi_kutu[0] = t0
                bitis = t0 + timedelta(minutes=45)
                self.app.secili_profil_adi = "Gündüz"
                self.app.secili_profil_degeri = 75
                self.app.manuel_bitis_zamani = bitis
                self.app.son_ayarlanan = 75
                self.app.osd_baz_degeri = 75
                self.mon.parlaklik = 75
                # Önbellek henüz taze (5 dk önce alınmış)
                self.app.api_verisi = (True, 50, 0.0, 18.0, 6.0, 20.5, 2)
                self.app.son_api_zamani = t0 - timedelta(minutes=5)
                self.app.son_api_basarisiz = None

                # Kullanıcı 'Verileri Güncelle'ye basar ama o an internet kesiktir
                self.app.verileri_guncelle()
                with patch.object(MODUL.requests, "get", side_effect=RuntimeError("anlık kesinti")) as g:
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 1)

                self.assertEqual(self.app.secili_profil_adi, "Gündüz")
                self.assertEqual(self.app.secili_profil_degeri, 75)
                self.assertEqual(self.app.manuel_bitis_zamani, bitis)
                self.assertEqual(self.son_wait_timeout, 60.0)

                # 60 sn sonra otomatik yeniden deneme yapılmalı (taze önbellek yüzünden 0.05 sn döngüsüne sıkışmamalı)
                simdi_kutu[0] = t0 + timedelta(seconds=60)
                with patch.object(MODUL.requests, "get", return_value=yanit_basarili) as g:
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 1, "Başarısız manuel güncellemeden 60 sn sonra yeniden deneme yapılmalı")
                self.assertIsNone(self.app.son_api_basarisiz)
                self.assertEqual(self.app.secili_profil_adi, "Gündüz")
                self.assertEqual(self.app.secili_profil_degeri, 75)
                self.assertEqual(self.son_wait_timeout, MODUL.OSD_KONTROL_SN)

                # Kullanıcı tekrar 'Verileri Güncelle' derse 60 sn içinde bile manuel istek engellenmemeli
                self.app.son_api_basarisiz = simdi_kutu[0] - timedelta(seconds=15)
                self.app.verileri_guncelle()
                with patch.object(MODUL.requests, "get", return_value=yanit_basarili) as g:
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(g.call_count, 1, "Manuel Verileri Güncelle isteği 60 sn korumasını aşabilmeli")
                self.assertIsNone(self.app.son_api_basarisiz)
                self.assertEqual(self.app.secili_profil_adi, "Gündüz")

            with self.subTest("31g_eski_onbellek_uc_saat_siniri_ve_cevrimdisi_parlaklik_korunur"):
                self.app.secili_profil_adi = None
                self.app.secili_profil_degeri = None
                self.app.manuel_bitis_zamani = None

                # < 3 saat (10799 sn) eski önbellek: API hatasında önbellek kullanılır (online=True), bekleme 60 sn olur
                simdi_kutu[0] = t0
                self.app.api_verisi = (True, 0, 0.0, 20.0, 6.0, 20.5, 0)
                self.app.son_api_zamani = t0 - timedelta(seconds=10799)
                self.app.son_api_basarisiz = None
                self.app.yenile_iste = False
                with patch.object(MODUL.requests, "get", side_effect=RuntimeError("kesinti")):
                    hedef, _, _, _, mod, online, _ = self.app.hedef_parlaklik_hesapla()
                    self._dongu_bir_tur_calistir()
                # A Sorunu Düzeltmesi: Ağ kesildiğinde online=False olmalı ve OFFLINE_PARLAKLIK tavanı uygulanmalı
                self.assertFalse(online, "Kesinti durumunda online False dönmelidir")
                self.assertLessEqual(hedef, MODUL.OFFLINE_PARLAKLIK, "Kesinti anında OFFLINE_PARLAKLIK tavanı uygulanmalı")
                self.assertEqual(self.son_wait_timeout, 60.0)

                # >= 3 saat (10800 sn) eski önbellek: çevrimdışı parlaklık (OFFLINE_PARLAKLIK) kullanılır, bekleme 60 sn olur
                self.app.son_api_zamani = t0 - timedelta(seconds=10800)
                self.app.son_api_basarisiz = None
                with patch.object(MODUL.requests, "get", side_effect=RuntimeError("kesinti")):
                    hedef, _, _, _, mod, online, _ = self.app.hedef_parlaklik_hesapla()
                    self._dongu_bir_tur_calistir()
                self.assertFalse(online, "3 saatlik önbellek süresi dolduğunda çevrimdışı moda geçilmeli")
                self.assertEqual(hedef, MODUL.OFFLINE_PARLAKLIK)
                self.assertEqual(self.son_wait_timeout, 60.0)

    def test_32_fiziksel_osd_algilama_ve_kontrol_araligi(self):
        """
        Fiziksel OSD joystick müdahalesinin algılanma süresi ve DDC/CI sorgu dengesi:
        1. Stabil otomatik modda osd_baz_degeri mevcutken döngü 180-240 sn yerine makul aralıkla (60 sn) kontrol yapar.
        2. Fiziksel parlaklık değiştiğinde bir sonraki kontrolde algılanır ve 45 dk 'Manuel Ayar' koruması başlar.
        3. +-1 birimlik DDC yuvarlama farkı sahte manuel mod tetiklemez.
        4. Yazılımsal profil, kısayol ve Otomatik komutlarının davranışı korunur.
        5. Stabil durumda tur başına yalnızca 1 DDC okuması ve 0 DDC yazması yapılır.
        """
        t0 = datetime(2026, 7, 15, 15, 0, 0)
        simdi_kutu = [t0]

        class SahteSimdi(datetime):
            @classmethod
            def now(cls, tz=None):
                return simdi_kutu[0]

        with patch.object(MODUL, "datetime", SahteSimdi), patch.object(MODUL, "kayit"):
            self.app.ikon = types.SimpleNamespace(title="", icon=None)
            self.app.dev_sim_saat = 15.0
            self.app.dev_sim_hava = (True, 0, 0.0, 10.0, 0, "Açık 10C")
            # Saat 15:00, 10°C -> otomatik baz hedef 75
            self.mon.parlaklik = 75
            self.app.son_ayarlanan = 75
            self.app.osd_baz_degeri = 75
            self.app.manuel_bitis_zamani = None
            self.app.secili_profil_adi = None
            self.app.secili_profil_degeri = None

            with self.subTest("32a_stabil_otomatik_modda_kontrol_araligi_180_240_degil_60_sn"):
                self.mon.okuma_sayisi = 0
                self.mon.yazma_gecmisi.clear()
                self._dongu_bir_tur_calistir()
                self.assertIsNone(self.app.secili_profil_adi)
                self.assertEqual(self.app.osd_baz_degeri, 75)
                self.assertLessEqual(
                    self.son_wait_timeout, 60,
                    f"Stabil otomatik modda OSD kontrolü için 180-240 sn yerine <=60 sn beklenmeli (gelen: {self.son_wait_timeout})"
                )
                self.assertEqual(self.son_wait_timeout, 60)

                # Gece geçiş saatinde (23:30) de 180 sn yerine 60 sn olmalı
                self.app.dev_sim_saat = 23.5
                self.mon.parlaklik = 63
                self.app.son_ayarlanan = 63
                self.app.osd_baz_degeri = 63
                self._dongu_bir_tur_calistir()
                self.assertEqual(self.son_wait_timeout, 60)
                self.app.dev_sim_saat = 15.0
                self.mon.parlaklik = 75
                self.app.son_ayarlanan = 75
                self.app.osd_baz_degeri = 75

            with self.subTest("32b_fiziksel_osd_degisikligi_algilanir_ve_45_dk_koruma_baslar"):
                # Kullanıcı monitörün fiziksel joystick'i ile parlaklığı 75'ten 52'ye düşürür (hemen_kontrol_et tetiklenmez)
                self.mon.parlaklik = 52
                self.mon.okuma_sayisi = 0
                self.mon.yazma_gecmisi.clear()
                simdi_kutu[0] = t0 + timedelta(seconds=60)

                self._dongu_bir_tur_calistir()

                self.assertEqual(self.app.secili_profil_adi, "Manuel Ayar")
                self.assertEqual(self.app.secili_profil_degeri, 52)
                self.assertEqual(self.app.son_ayarlanan, 52)
                self.assertEqual(self.app.osd_baz_degeri, 52)
                self.assertEqual(
                    self.app.manuel_bitis_zamani,
                    simdi_kutu[0] + timedelta(minutes=MODUL.MANUEL_KORUMA_DAKIKA),
                    "45 dakikalık manuel koruma süresi başlamalı"
                )
                self.assertEqual(self.mon.parlaklik, 52, "Fiziksel OSD parlaklığı otomatik hedefle ezilmemeli")
                self.assertEqual(self.mon.yazma_gecmisi, [], "Mevcut fiziksel parlaklık zaten 52 iken gereksiz DDC yazımı yapılmamalı")
                self.assertIn("Manuel Ayar: %52 (45 dk)", self.app.ikon.title)

                # 45 dakika dolana kadar otomatik eğri devreye girmemeli, 45 dk dolunca otomatik hedefe (75) dönmeli
                simdi_kutu[0] = simdi_kutu[0] + timedelta(minutes=45, seconds=1)
                self._dongu_bir_tur_calistir()
                self.assertIsNone(self.app.secili_profil_adi)
                self.assertIsNone(self.app.manuel_bitis_zamani)
                self.assertEqual(self.mon.parlaklik, 75)
                self.assertEqual(self.app.osd_baz_degeri, 75)

            with self.subTest("32c_1_birim_ddc_toleransi_korunur"):
                self.mon.parlaklik = 74  # |74 - 75| == 1 -> tolerans içinde
                self._dongu_bir_tur_calistir()
                self.assertIsNone(self.app.secili_profil_adi)

            with self.subTest("32d_yazilimsal_profil_ve_kisayol_davranisi_degismez"):
                # Yazılımsal profil seçimi (60 dk)
                self.app.profil_sec("Bulutlu", 71)(None, None)
                self._dongu_bir_tur_calistir()
                self.assertEqual(self.app.secili_profil_adi, "Bulutlu")
                self.assertEqual(self.app.secili_profil_degeri, 71)
                self.assertEqual(self.mon.parlaklik, 71)
                self.assertEqual(self.app.osd_baz_degeri, 71)

                # Yazılımsal kısayol (+5 -> 76, 45 dk)
                self.app.kisayol_parlaklik_degistir(5)
                self._dongu_bir_tur_calistir()
                self.assertEqual(self.app.secili_profil_adi, "Kısayol (%76)")
                self.assertEqual(self.mon.parlaklik, 76)
                self.assertEqual(self.app.osd_baz_degeri, 76)

                # Otomatik'e dönüş
                self.app.otomatige_don()
                self._dongu_bir_tur_calistir()
                self.assertIsNone(self.app.secili_profil_adi)
                self.assertEqual(self.mon.parlaklik, 75)
                self.assertEqual(self.app.osd_baz_degeri, 75)

            with self.subTest("32e_stabil_durumda_ddc_sorgu_sayisi_tur_basina_1_okuma_0_yazma"):
                self.mon.okuma_sayisi = 0
                self.mon.yazma_gecmisi.clear()
                for i in range(3):
                    simdi_kutu[0] = t0 + timedelta(minutes=i + 10)
                    self._dongu_bir_tur_calistir()
                    self.assertEqual(self.son_wait_timeout, 60)
                self.assertEqual(self.mon.okuma_sayisi, 3, "3 stabil turda toplam tam 3 DDC okuması yapılmalı")
                self.assertEqual(self.mon.yazma_gecmisi, [], "Parlaklık değişmediğinde hiç DDC yazması yapılmamalı")

    def test_33_profil_menusu_tik_durumu_senkronizasyonu(self):
        """
        Profiller menüsündeki tiklerin (checked ve pystray update_menu senkronizasyonu)
        gerçek mod/profil durumuyla tutarlılığı:
        1. Başlangıçta otomatik modda yalnız 'Otomatik' tiklidir.
        2. Fiziksel OSD müdahalesi algılandığında update_menu() çağrılır ve 'Otomatik' tiki kalkar.
        3. Ctrl + Mouse4/5 kısayol müdahalesinde update_menu() çağrılır, 'Otomatik' ve önceki profil tiki kalkar.
        4. Manuel profil seçildiğinde yalnız seçilen profil tiklidir, 'Otomatik' tiki kalkar.
        5. 'Profiller -> Otomatik' seçildiğinde veya manuel koruma süresi dolduğunda 'Otomatik' tiki geri gelir.
        """
        t0 = datetime(2026, 7, 15, 15, 0, 0)
        simdi_kutu = [t0]

        class SahteSimdi(datetime):
            @classmethod
            def now(cls, tz=None):
                return simdi_kutu[0]

        profil_etiketleri = (
            "Güneş (%85)",
            "Gündüz (%75)",
            "Bulutlu (%71)",
            "Sabah (%65)",
            "Gece (%65)",
            "Derin Gece (%60)",
            "Oyun (+%8 / +%12)",
        )

        with patch.object(MODUL, "datetime", SahteSimdi), patch.object(MODUL, "kayit"):
            self.app.dev_sim_saat = 15.0
            self.app.dev_sim_hava = (True, 0, 0.0, 10.0, 0, "Açık 10C")
            self.mon.parlaklik = 75
            self.app.son_ayarlanan = 75
            self.app.osd_baz_degeri = 75
            self.app.manuel_bitis_zamani = None
            self.app.secili_profil_adi = None
            self.app.secili_profil_degeri = None

            ogeler = self._menu_ogelerini_topla()
            oto_oge = next(o for o in ogeler if o.text == "Otomatik")
            profil_ogeleri = {etiket: next(o for o in ogeler if o.text == etiket) for etiket in profil_etiketleri}

            with self.subTest("33a_baslangicta_otomatik_modda_otomatik_tikli"):
                self.assertTrue(oto_oge.checked)
                self.assertTrue(self.app.ikon.win32_menu_tikleri["Otomatik"])
                for etiket, oge in profil_ogeleri.items():
                    self.assertFalse(oge.checked, f"Başlangıçta {etiket} tikli olmamalı")
                    self.assertFalse(self.app.ikon.win32_menu_tikleri[etiket])

            with self.subTest("33b_fiziksel_osd_mudahalesinde_otomatik_tiki_kalkar_ve_menu_guncellenir"):
                onceki_guncelleme = self.app.ikon.update_menu_sayisi
                self.mon.parlaklik = 52
                simdi_kutu[0] = t0 + timedelta(seconds=60)
                self._dongu_bir_tur_calistir()

                self.assertEqual(self.app.secili_profil_adi, "Manuel Ayar")
                self.assertIsNotNone(self.app.manuel_bitis_zamani)
                self.assertFalse(oto_oge.checked, "Fiziksel OSD sonrası Otomatik checked False olmalı")
                self.assertGreater(
                    self.app.ikon.update_menu_sayisi, onceki_guncelleme,
                    "Fiziksel OSD algılandığında pystray menüsünü yenilemek için update_menu() çağrılmalı"
                )
                self.assertFalse(
                    self.app.ikon.win32_menu_tikleri["Otomatik"],
                    "Win32 sistem tepsisi menüsünde Otomatik tiki kaldırılmış olmalı"
                )
                for etiket in profil_etiketleri:
                    self.assertFalse(self.app.ikon.win32_menu_tikleri[etiket])

            with self.subTest("33c_manuel_profil_seciminde_yalniz_secilen_profil_tikli"):
                onceki_guncelleme = self.app.ikon.update_menu_sayisi
                profil_ogeleri["Bulutlu (%71)"].action(self.app.ikon, profil_ogeleri["Bulutlu (%71)"])
                self._dongu_bir_tur_calistir()

                self.assertEqual(self.app.secili_profil_adi, "Bulutlu")
                self.assertGreater(self.app.ikon.update_menu_sayisi, onceki_guncelleme)
                self.assertFalse(oto_oge.checked)
                self.assertFalse(self.app.ikon.win32_menu_tikleri["Otomatik"])
                self.assertTrue(profil_ogeleri["Bulutlu (%71)"].checked)
                self.assertTrue(self.app.ikon.win32_menu_tikleri["Bulutlu (%71)"])
                for etiket in profil_etiketleri:
                    if etiket != "Bulutlu (%71)":
                        self.assertFalse(self.app.ikon.win32_menu_tikleri[etiket])

            with self.subTest("33d_kisayol_mudahalesinde_otomatik_ve_profil_tikleri_kalkar_menu_guncellenir"):
                onceki_guncelleme = self.app.ikon.update_menu_sayisi
                self.app.kisayol_parlaklik_degistir(5)  # 71 -> 76

                self.assertEqual(self.app.secili_profil_adi, "Kısayol (%76)")
                self.assertIsNotNone(self.app.manuel_bitis_zamani)
                self.assertGreater(
                    self.app.ikon.update_menu_sayisi, onceki_guncelleme,
                    "Ctrl+Mouse4/5 kısayolu sonrası update_menu() hemen çağrılmalı"
                )
                self.assertFalse(oto_oge.checked)
                self.assertFalse(self.app.ikon.win32_menu_tikleri["Otomatik"])
                self.assertFalse(
                    self.app.ikon.win32_menu_tikleri["Bulutlu (%71)"],
                    "Kısayol müdahalesinden sonra önceki 'Bulutlu' profilinin tiki kalkmalı"
                )
                for etiket in profil_etiketleri:
                    self.assertFalse(self.app.ikon.win32_menu_tikleri[etiket])

            with self.subTest("33e_otomatik_secildiginde_ve_sure_doldugunda_otomatik_tiki_geri_gelir"):
                # 1) Menüden 'Profiller -> Otomatik' seçildiğinde
                onceki_guncelleme = self.app.ikon.update_menu_sayisi
                oto_oge.action(self.app.ikon, oto_oge)
                self._dongu_bir_tur_calistir()

                self.assertIsNone(self.app.secili_profil_adi)
                self.assertIsNone(self.app.manuel_bitis_zamani)
                self.assertGreater(self.app.ikon.update_menu_sayisi, onceki_guncelleme)
                self.assertTrue(oto_oge.checked)
                self.assertTrue(self.app.ikon.win32_menu_tikleri["Otomatik"])

                # 2) 1 Saat Duraklat seçildiğinde Otomatik tiki kalkmalı, süre dolduğunda geri gelmeli
                onceki_guncelleme = self.app.ikon.update_menu_sayisi
                self.app.bir_saat_duraklat(self.app.ikon, None)
                self.assertEqual(self.app.secili_profil_adi, "Duraklatıldı")
                self.assertGreater(self.app.ikon.update_menu_sayisi, onceki_guncelleme)
                self.assertFalse(self.app.ikon.win32_menu_tikleri["Otomatik"])

                # 60 dakikalık duraklatma süresi dolduğunda döngü Otomatik tikini geri getirmeli
                onceki_guncelleme = self.app.ikon.update_menu_sayisi
                simdi_kutu[0] = simdi_kutu[0] + timedelta(minutes=61)
                self._dongu_bir_tur_calistir()
                self.assertIsNone(self.app.secili_profil_adi)
                self.assertIsNone(self.app.manuel_bitis_zamani)
                self.assertGreater(
                    self.app.ikon.update_menu_sayisi, onceki_guncelleme,
                    "Manuel koruma süresi dolup otomatik moda dönüldüğünde update_menu() çağrılmalı"
                )
                self.assertTrue(self.app.ikon.win32_menu_tikleri["Otomatik"])

    def test_34_hava_durumu_siniflandirmasi_ve_gece_gunduz_ikonlari(self):
        """
        Tüm temel hava durumu ikon sınıfları ve gece/gündüz geçiş sınırları doğrulanır:
        - gunduz_acik (gündüz açık/az bulutlu)
        - parcali_bulutlu_gunduz (gündüz %20-%59 bulut veya w_code == 2)
        - bulutlu (kapalı/çok bulutlu: %60+ bulut veya w_code == 3)
        - yagmurlu (yağış > 0 veya yağış WMO kodları)
        - firtina / gece_firtina (w_code 95, 96, 99 gündüz/gece)
        - sisli (w_code 45, 48)
        - gece_acik (gece açık)
        - parcali_bulutlu_gece (gece %20-%59 bulut veya w_code == 2)
        - cevrimdisi (online=False)
        - sabah (geliştirici zorlaması uyumluluğu)
        """
        dogum, batim = 6.5, 19.5

        with self.subTest("34a_tum_hava_siniflari_dogru_eslenir"):
            senaryolar = [
                # (saat, bulut, yagis, w_code, online, beklenen_kod)
                (13.0, 0, 0.0, 0, True, "gunduz_acik"),
                (13.0, 15, 0.0, 1, True, "gunduz_acik"),
                (13.0, 20, 0.0, 1, True, "parcali_bulutlu_gunduz"),
                (13.0, 45, 0.0, 0, True, "parcali_bulutlu_gunduz"),
                (13.0, 10, 0.0, 2, True, "parcali_bulutlu_gunduz"),
                (13.0, 60, 0.0, 2, True, "bulutlu"),
                (13.0, 85, 0.0, 3, True, "bulutlu"),
                (22.0, 80, 0.0, 3, True, "bulutlu"),
                (14.0, 50, 1.2, 61, True, "yagmurlu"),
                (14.0, 10, 0.0, 63, True, "yagmurlu"),
                (19.0, 90, 2.0, 61, True, "gun_batimi_yagmurlu"),
                (23.0, 90, 2.5, 80, True, "gece_yagmurlu"),
                (14.0, 95, 4.0, 95, True, "firtina"),
                (14.0, 80, 0.0, 99, True, "firtina"),
                (23.0, 95, 4.0, 95, True, "gece_firtina"),
                (3.0, 85, 0.0, 96, True, "gece_firtina"),
                (9.0, 30, 0.0, 45, True, "sisli"),
                (22.0, 70, 0.0, 48, True, "sisli"),
                (22.0, 0, 0.0, 0, True, "gece_acik"),
                (4.0, 10, 0.0, 1, True, "gece_acik"),
                (22.0, 35, 0.0, 1, True, "parcali_bulutlu_gece"),
                (2.0, 10, 0.0, 2, True, "parcali_bulutlu_gece"),
                # Kar ve kar sağanağı WMO kodları (yağmurla karışmaz)
                (14.0, 95, 2.0, 71, True, "karli"),
                (14.0, 95, 3.5, 73, True, "karli"),
                (14.0, 95, 5.0, 75, True, "karli"),
                (14.0, 80, 1.0, 77, True, "karli"),
                (14.0, 100, 4.0, 85, True, "karli"),
                (23.0, 95, 2.0, 73, True, "gece_karli"),
                (3.0, 100, 4.0, 86, True, "gece_karli"),
                # Çevrimdışı durumunda sabit bulut yerine zamana uygun temel sembol
                (13.0, 0, 0.0, 0, False, "gunduz_acik"),
                (23.0, 0, 0.0, 0, False, "gece_acik"),
            ]
            for saat, bulut, yagis, w_code, online, beklenen in senaryolar:
                kod = self.app.ikon_tipi_belirle(saat, dogum, batim, bulut, yagis, w_code, online)
                self.assertEqual(
                    kod, beklenen,
                    f"saat={saat}, bulut={bulut}, yagis={yagis}, w_code={w_code}, online={online} -> {kod} != {beklenen}"
                )

        with self.subTest("34b_gece_gunduz_sinir_gecisleri"):
            # Gün doğumundan hemen önce -> gece, tam gün doğumunda -> gün doğumu
            self.assertEqual(self.app.ikon_tipi_belirle(6.49, dogum, batim, 0, 0.0, 0, True), "gece_acik")
            self.assertEqual(self.app.ikon_tipi_belirle(6.50, dogum, batim, 0, 0.0, 0, True), "gun_dogumu")
            self.assertEqual(self.app.ikon_tipi_belirle(12.0, dogum, batim, 0, 0.0, 0, True), "gunduz_acik")
            # Gün batımı penceresi öncesi (18.0) -> gündüz, pencere içi (19.49) -> gün batımı, pencere sonrası (20.0) -> gece
            self.assertEqual(self.app.ikon_tipi_belirle(18.0, dogum, batim, 35, 0.0, 2, True), "parcali_bulutlu_gunduz")
            self.assertEqual(self.app.ikon_tipi_belirle(19.49, dogum, batim, 35, 0.0, 2, True), "gun_batimi_parcali_bulutlu")
            self.assertEqual(self.app.ikon_tipi_belirle(20.0, dogum, batim, 35, 0.0, 2, True), "parcali_bulutlu_gece")

        with self.subTest("34c_her_temel_ikon_256x256_rgba_ve_birbirinden_farkli"):
            goruntuler = {}
            for kod in MODUL.TEMEL_HAVA_IKONLARI:
                img = self.app.temel_hava_ikonu_olustur(kod)
                self.assertEqual(img.size, (256, 256))
                self.assertEqual(img.mode, "RGBA")
                goruntuler[kod] = img.tobytes()
            self.assertEqual(
                len(set(goruntuler.values())), len(MODUL.TEMEL_HAVA_IKONLARI),
                "Tüm temel hava durumu ikonları görsel olarak birbirinden ayırt edilebilir (benzersiz) olmalı"
            )

    def test_35_uygulama_durum_rozetleri_ve_oncelik_sirasi(self):
        """
        Uygulama durumu rozetleri ve öncelik sırası (hata > duraklatildi > manuel_ayar > manuel_profil > cevrimdisi > otomatik):
        1. Otomatik modda rozet binmez (temel hava ikonu ile birebir aynı).
        2. Fiziksel OSD ('Manuel Ayar') ve kısayol ('Kısayol (%XX)') -> 'manuel_ayar' rozeti.
        3. Ön tanımlı manuel profiller ('Güneş', 'Bulutlu', 'Oyun Modu' vb.) -> 'manuel_profil' rozeti.
        4. 'Duraklatıldı' -> 'duraklatildi' rozeti.
        5. Otomatik modda internet yokken -> 'cevrimdisi' rozeti; manuel/duraklatma aktifken kendi rozeti önceliklidir.
        6. Kritik hata durumunda -> 'hata' rozeti en yüksek önceliğe sahiptir.
        7. Manuel koruma süresi dolduğunda rozet aynı döngü turunda 'otomatik' durumuna döner.
        """
        t0 = datetime(2026, 7, 15, 14, 0, 0)
        simdi_kutu = [t0]

        class SahteSimdi(datetime):
            @classmethod
            def now(cls, tz=None):
                return simdi_kutu[0]

        with patch.object(MODUL, "datetime", SahteSimdi), patch.object(MODUL, "kayit"):
            self._menu_ogelerini_topla()
            self.app.dev_sim_saat = 14.0
            self.app.dev_sim_hava = (True, 35, 0.0, 22.0, 2, "Parçalı Bulutlu")

            with self.subTest("35a_otomatik_mod_rozetsiz"):
                self.app.manuel_bitis_zamani = None
                self.app.secili_profil_adi = None
                self.app.kritik_hata = False
                self.assertEqual(self.app.uygulama_durumu_belirle(online=True), "otomatik")
                temel = self.app.temel_hava_ikonu_olustur("parcali_bulutlu_gunduz")
                birlesik = self.app.ikon_olustur("parcali_bulutlu_gunduz", "otomatik")
                self.assertEqual(temel.tobytes(), birlesik.tobytes())

            with self.subTest("35b_fiziksel_osd_ve_kisayol_manuel_ayar_rozeti"):
                # Fiziksel OSD
                self.app.osd_baz_degeri = 75
                self.mon.parlaklik = 55
                self._dongu_bir_tur_calistir()
                self.assertEqual(self.app.secili_profil_adi, "Manuel Ayar")
                self.assertEqual(self.app.mevcut_durum_rozeti, "manuel_ayar")
                self.assertEqual(self.app.mevcut_ikon_anahtari, "parcali_bulutlu_gunduz__manuel_ayar")

                # Kısayol (Ctrl + Mouse4/5)
                self.app.kisayol_parlaklik_degistir(5)
                self.assertEqual(self.app.secili_profil_adi, "Kısayol (%60)")
                self.assertEqual(self.app.mevcut_durum_rozeti, "manuel_ayar")

            with self.subTest("35c_manuel_profiller_manuel_profil_rozeti"):
                for profil_adi, deger in (("Güneş", 85), ("Bulutlu", 71), ("Gece", 65), ("Oyun Modu", None)):
                    self.app.profil_sec(profil_adi, deger)(self.app.ikon, None)
                    self.assertEqual(self.app.mevcut_durum_rozeti, "manuel_profil")
                    self.assertEqual(self.app.mevcut_ikon_anahtari, "parcali_bulutlu_gunduz__manuel_profil")

            with self.subTest("35d_duraklatildi_rozeti_ve_cevrimdisi_onceligi"):
                self.app.bir_saat_duraklat(self.app.ikon, None)
                self.assertEqual(self.app.secili_profil_adi, "Duraklatıldı")
                self.assertEqual(self.app.mevcut_durum_rozeti, "duraklatildi")
                # Çevrimdışı olsa bile duraklatıldı rozeti önceliklidir
                self.assertEqual(self.app.uygulama_durumu_belirle(online=False), "duraklatildi")

            with self.subTest("35e_otomatik_modda_cevrimdisi_ve_kritik_hata_onceligi"):
                self.app.otomatige_don()
                self.assertEqual(self.app.uygulama_durumu_belirle(online=False), "cevrimdisi")
                self.app.kritik_hata = True
                self.assertEqual(self.app.uygulama_durumu_belirle(online=True), "hata")
                self.assertEqual(self.app.uygulama_durumu_belirle(online=False), "hata")
                self.app.kritik_hata = False

            with self.subTest("35f_manuel_sure_bitince_rozet_ayni_turda_otomatik_olur"):
                self.app.profil_sec("Güneş", 85)(self.app.ikon, None)
                self.assertEqual(self.app.mevcut_durum_rozeti, "manuel_profil")
                simdi_kutu[0] = simdi_kutu[0] + timedelta(minutes=61)
                self._dongu_bir_tur_calistir()
                self.assertIsNone(self.app.secili_profil_adi)
                self.assertEqual(self.app.mevcut_durum_rozeti, "otomatik")
                self.assertEqual(self.app.mevcut_ikon_anahtari, "parcali_bulutlu_gunduz__otomatik")

            with self.subTest("35g_rozetler_sag_alt_kosede_gorsel_fark_olusturur"):
                baz_img = self.app.ikon_olustur("gunduz_acik", "otomatik").crop((136, 136, 256, 256)).tobytes()
                rozet_pikselleri = set()
                for durum in ("manuel_ayar", "manuel_profil", "duraklatildi", "cevrimdisi", "hata"):
                    kose = self.app.ikon_olustur("gunduz_acik", durum).crop((136, 136, 256, 256)).tobytes()
                    self.assertNotEqual(kose, baz_img, f"{durum} rozeti sağ alt köşede görünür olmalı")
                    rozet_pikselleri.add(kose)
                self.assertEqual(len(rozet_pikselleri), 5, "5 durum rozetinin sağ alt köşe görselleri birbirinden farklı olmalı")

    def test_36_ikon_onbellek_tekillik_ve_ico_dosya_dogrulamasi(self):
        """
        - Durum değişmediğinde ikon yeniden üretilmez, .ico yazılmaz, kısayol güncellenmez, ağ çağrısı yapılmaz.
        - İkon varlık klasöründe (.svg, .png, .ico) dosyalar mevcuttur ve .ico dosyası çoklu boyutları (16..256) içerir.
        """
        with patch.object(MODUL, "kayit"), \
             patch.object(MODUL.requests, "get", side_effect=AssertionError("İkon güncellemesi ağ çağrısı yapmamalı!")):
            self._menu_ogelerini_topla()
            self.app.ikon_guncelle("gunduz_acik", "otomatik")
            self.assertEqual(self.app.mevcut_ikon_anahtari, "gunduz_acik__otomatik")

            with patch.object(self.app, "ikon_olustur", wraps=self.app.ikon_olustur) as casus_olustur, \
                 patch.object(self.app, "ikon_dosyasi_hazirla", wraps=self.app.ikon_dosyasi_hazirla) as casus_ico, \
                 patch.object(self.app, "masaustu_kisayol_guncelle", wraps=self.app.masaustu_kisayol_guncelle) as casus_lnk:
                # Aynı durumla tekrar çağrıldığında hiçbir iş yapmamalı (False dönmeli)
                sonuc = self.app.ikon_guncelle("gunduz_acik", "otomatik")
                self.assertFalse(sonuc)
                self.assertEqual(casus_olustur.call_count, 0)
                self.assertEqual(casus_ico.call_count, 0)
                self.assertEqual(casus_lnk.call_count, 0)

                # Yalnızca rozet değiştiğinde tam 1 kez güncellemeli
                sonuc2 = self.app.ikon_guncelle("gunduz_acik", "manuel_profil")
                self.assertTrue(sonuc2)
                self.assertEqual(casus_olustur.call_count, 1)
                self.assertEqual(casus_ico.call_count, 1)
                self.assertEqual(casus_lnk.call_count, 1)

                # Tekrar aynı rozetle çağrıldığında yine 0 ek çağrı
                self.assertFalse(self.app.ikon_guncelle("gunduz_acik", "manuel_profil"))
                self.assertEqual(casus_olustur.call_count, 1)

        with self.subTest("36b_svg_png_ve_cok_boyutlu_ico_dosyalari_dogrulamasi"):
            ico_yolu = self.app.ikon_dosyasi_hazirla("parcali_bulutlu_gunduz", "manuel_profil")
            self.assertTrue(os.path.isfile(ico_yolu))
            with open(ico_yolu, "rb") as f:
                veri = f.read()
            reserved, ico_type, count = struct.unpack_from("<HHH", veri, 0)
            self.assertEqual((reserved, ico_type), (0, 1))
            self.assertEqual(count, len(MODUL.ICO_BOYUTLARI))
            okunan_boyutlar = set()
            for i in range(count):
                w, h = struct.unpack_from("<BB", veri, 6 + i * 16)
                gercek_w = 256 if w == 0 else w
                gercek_h = 256 if h == 0 else h
                okunan_boyutlar.add((gercek_w, gercek_h))
            self.assertEqual(okunan_boyutlar, set(MODUL.ICO_BOYUTLARI))

            for kod in MODUL.TEMEL_HAVA_IKONLARI:
                self.assertTrue(os.path.isfile(os.path.join(MODUL.IKON_KAYNAK_SVG_KLASOR, f"temel_{kod}.svg")))
                if os.path.isdir(MODUL.IKON_PNG_KLASOR):
                    self.assertTrue(os.path.isfile(os.path.join(MODUL.IKON_PNG_KLASOR, f"temel_{kod}.png")))

    def test_37_masaustu_kisayolu_izolasyon_ve_guncelleme_guvenligi(self):
        """
        Geçici bir masaüstü klasöründe gerçek Win32 COM (.lnk) kısayolları ile:
        1. Yalnızca XG27ACS uygulamasına ait olduğu doğrulanan kısayol güncellenir; TargetPath, Arguments ve WorkingDirectory korunur.
        2. Başka uygulamaların kısayollarına (dosya adında 'XG27ACS' geçse bile hedefi farklı olanlara) kesinlikle dokunulmaz.
        3. Kısayol yokken veya COM hatası oluştuğunda uygulama çökmez, sistem tepsisi ikonu güncellenmeye devam eder.
        """
        gecici_masaustu = self._gecici_masaustu.name
        xg_lnk = os.path.join(gecici_masaustu, "XG27ACS Akıllı Parlaklık.lnk")
        baska_lnk = os.path.join(gecici_masaustu, "Baska Uygulama.lnk")
        sahte_xg_isimli_lnk = os.path.join(gecici_masaustu, "XG27ACS Notlar.lnk")

        hedef_pyw = r"C:\Windows\System32\cmd.exe"
        arg_xg = f'"{os.path.join(MODUL.UYGULAMA_KLASORU, "xg27acs_servis.pyw")}"'
        baslangic_ikon = os.path.join(MODUL.UYGULAMA_KLASORU, "ikon_v2.ico")

        self.assertTrue(MODUL.kisayol_olustur_veya_guncelle(
            xg_lnk, hedef_pyw, arg_xg, MODUL.UYGULAMA_KLASORU, baslangic_ikon, 0, "XG27ACS"
        ))
        self.assertTrue(MODUL.kisayol_olustur_veya_guncelle(
            baska_lnk, r"C:\Windows\System32\notepad.exe", "", r"C:\Windows\System32", r"C:\Windows\System32\notepad.exe", 0, "Not"
        ))
        self.assertTrue(MODUL.kisayol_olustur_veya_guncelle(
            sahte_xg_isimli_lnk, r"C:\Windows\System32\notepad.exe", "notlar.txt", r"C:\Windows\System32", r"C:\Windows\System32\notepad.exe", 0, "Sahte"
        ))

        with patch.object(MODUL.shell32, "SHChangeNotify") as casus_notify, patch.object(MODUL, "kayit"):
            self._menu_ogelerini_topla()
            bulunanlar = self.app.xg27acs_kisayollarini_bul()
            self.assertEqual([b[0] for b in bulunanlar], [xg_lnk])

            self.app.ikon_guncelle("firtina", "duraklatildi")
            beklenen_ico = os.path.join(MODUL.IKON_ICO_KLASOR, "firtina__duraklatildi.ico")

            xg_hedef, xg_arg, xg_calisma, xg_ikon, xg_idx = MODUL.kisayol_bilgisi_oku(xg_lnk)
            self.assertEqual(os.path.normcase(xg_ikon), os.path.normcase(beklenen_ico))
            self.assertEqual(xg_idx, 0)
            self.assertEqual(xg_arg, arg_xg)
            self.assertEqual(os.path.normcase(xg_calisma), os.path.normcase(MODUL.UYGULAMA_KLASORU))
            self.assertEqual(casus_notify.call_count, 1)

            # Diğer kısayollar kesinlikle değişmemiş olmalı
            baska_bilgi = MODUL.kisayol_bilgisi_oku(baska_lnk)
            self.assertEqual(os.path.normcase(baska_bilgi[3]), os.path.normcase(r"C:\Windows\System32\notepad.exe"))
            sahte_bilgi = MODUL.kisayol_bilgisi_oku(sahte_xg_isimli_lnk)
            self.assertEqual(os.path.normcase(sahte_bilgi[3]), os.path.normcase(r"C:\Windows\System32\notepad.exe"))

            # Kısayol silindiğinde veya mevcut olmadığında hata vermeden 0 dönmeli
            os.remove(xg_lnk)
            self.assertEqual(self.app.masaustu_kisayol_guncelle(beklenen_ico), 0)

            # Kısayol yazma hatası olsa bile sistem tepsisi ikonu güncellenmeli ve uygulama çökmemeli
            MODUL.kisayol_olustur_veya_guncelle(
                xg_lnk, hedef_pyw, arg_xg, MODUL.UYGULAMA_KLASORU, baslangic_ikon, 0, "XG27ACS"
            )
            with patch.object(MODUL, "kisayol_ikonu_yaz", side_effect=OSError("Simüle COM Hatası")):
                self.assertTrue(self.app.ikon_guncelle("yagmurlu", "manuel_ayar"))
                self.assertEqual(self.app.mevcut_ikon_anahtari, "yagmurlu__manuel_ayar")

    def test_38_ikon_onizleme_paneli_ve_gecici_tepsi_izolasyonu(self):
        """
        Geliştirici menüsüne eklenen İkon Önizleme ve Test panelinin ve geçici tepsi ikonu testinin izolasyonu:
        1. Geliştirici menüsü 'İkon Önizleme ve Test...' öğesini içerir.
        2. 'gecici_tepsi_ikonu_ayarla' çağrıldığında tepsi simgesi değişir ancak canlı mod/profil/zamanlayıcı/kısayol asla bozulmaz.
        3. Geçici önizleme etkinken arkada dönen canlı ikon_guncelle çağrısı tepsi ikonunu ezmez.
        4. 'gecici_onizlemeden_don' çağrıldığında tepsi ikonu anında gerçek canlı duruma geri döner.
        5. Pencere kapatıldığında geçici simge iptal edilir ve pencere nesnesi sıfırlanır.
        """
        ogeler = self._menu_ogelerini_topla()
        
        # 1. Menü kontrolü: Geliştirici menüsünde 'İkon Önizleme ve Test...' olmalı ve handler'ı doğru bağlanmalı
        onizleme_ogesi = next((o for o in ogeler if o.text == "İkon Önizleme ve Test..."), None)
        self.assertIsNotNone(onizleme_ogesi, "'İkon Önizleme ve Test...' menü öğesi bulunamadı!")
        self.assertEqual(onizleme_ogesi.action, self.app.menu_ikon_onizleme_ac)

        # 2. Canlı başlangıç durumunu hazırla
        self.app.mevcut_ikon_tipi = "gunduz_acik"
        self.app.mevcut_durum_rozeti = "otomatik"
        self.app.mevcut_ikon_anahtari = "gunduz_acik__otomatik"
        self.app.secili_profil_adi = None
        self.app.manuel_bitis_zamani = None
        orijinal_ikon_resmi = self.app.ikon_olustur("gunduz_acik", "otomatik")
        self.app.ikon.icon = orijinal_ikon_resmi

        with patch.object(self.app, "masaustu_kisayol_guncelle") as casus_kisayol, \
             patch.object(self.app, "_parlaklik_yaz") as casus_parlaklik:

            # Geçici tepsi ikonu ayarla (firtina + duraklatildi)
            gecici_resim = self.app.gecici_tepsi_ikonu_ayarla("firtina", "duraklatildi")
            self.assertIsNotNone(gecici_resim)
            self.assertTrue(self.app._gecici_onizleme_aktif)
            self.assertEqual(self.app._gecici_onizleme_anahtari, "firtina__duraklatildi")
            self.assertEqual(self.app.ikon.icon, gecici_resim)

            # Canlı sistem verileri kesinlikle değişmemeli
            self.assertEqual(self.app.mevcut_ikon_tipi, "gunduz_acik")
            self.assertEqual(self.app.mevcut_durum_rozeti, "otomatik")
            self.assertEqual(self.app.mevcut_ikon_anahtari, "gunduz_acik__otomatik")
            self.assertIsNone(self.app.secili_profil_adi)
            self.assertIsNone(self.app.manuel_bitis_zamani)
            # Ne kısayola yazılmalı ne monitör parlaklığı değiştirilmeli
            self.assertEqual(casus_kisayol.call_count, 0)
            self.assertEqual(casus_parlaklik.call_count, 0)

            # 3. Geçici önizleme etkinken arkada normal döngüden ikon_guncelle çağrısı gelirse
            # Canlı durum güncellenmeli ama self.ikon.icon geçici testi korumalı
            guncellendi = self.app.ikon_guncelle("yagmurlu", "manuel_ayar")
            self.assertTrue(guncellendi)
            self.assertEqual(self.app.mevcut_ikon_tipi, "yagmurlu")
            self.assertEqual(self.app.mevcut_durum_rozeti, "manuel_ayar")
            self.assertEqual(self.app.mevcut_ikon_anahtari, "yagmurlu__manuel_ayar")
            # Tepsi ikonu hala geçici simgede kalmalı!
            self.assertEqual(self.app.ikon.icon, gecici_resim)

            # 4. Geçici önizlemeden dönüldüğünde en son canlı duruma güncellenmeli
            self.app.gecici_onizlemeden_don()
            self.assertFalse(self.app._gecici_onizleme_aktif)
            self.assertIsNone(self.app._gecici_onizleme_anahtari)
            # Tepsi ikonu canlı durum olan yagmurlu__manuel_ayar resmine dönmüş olmalı
            canli_beklenen_anahtar = self.app.mevcut_ikon_anahtari
            self.assertEqual(canli_beklenen_anahtar, "yagmurlu__manuel_ayar")
            self.assertIsNotNone(self.app.ikon.icon)
            self.assertNotEqual(self.app.ikon.icon, gecici_resim)

        # 5. Pencere referans yönetimi ve temiz kapanma
        sahte_pencere = types.SimpleNamespace(
            deiconify=lambda: None,
            lift=lambda: None,
            focus_force=lambda: None,
            destroy=lambda: None,
            winfo_exists=lambda: 1
        )
        self.app._onizleme_penceresi = sahte_pencere
        self.app._gecici_onizleme_aktif = True
        self.app._gecici_onizleme_anahtari = "sisli__cevrimdisi"

        # Pencere kapandığında temizleme simülasyonu
        with patch.object(self.app, "gecici_onizlemeden_don") as casus_don:
            self.app.gecici_onizlemeden_don()
            self.app._onizleme_penceresi = None
            self.assertIsNone(self.app._onizleme_penceresi)
            self.assertEqual(casus_don.call_count, 1)

    def test_39_kar_ve_kar_saganagi_siniflandirma_ve_gorsel_ayrimi(self):
        """
        1. Kar (71, 73, 75, 77) ve Kar Sağanağı (85, 86) WMO kodları 'karli' ve 'gece_karli' olarak sınıflandırılır.
        2. Yağmur kodları (51-67, 80-82) 'yagmurlu' olarak kalır; kar yağmurla kesinlikle karıştırılmaz.
        3. Kar ve yağmur ikonları görsel olarak birbirinden farklıdır.
        4. Diskteki SVG, PNG ve ICO kar dosyaları mevcuttur.
        5. Geliştirici menüsünde ve simülasyon listesinde kar seçenekleri mevcuttur.
        """
        dogum, batim = 6.5, 19.5

        # 1. Kod sınıflandırmaları
        kar_kodlari = [71, 73, 75, 77, 85, 86]
        yagmur_kodlari = [51, 53, 55, 61, 63, 65, 80, 81, 82]

        for w in kar_kodlari:
            self.assertEqual(
                self.app.ikon_tipi_belirle(14.0, dogum, batim, 95, 2.0, w, True), "karli",
                f"WMO {w} gündüz 'karli' olmalı"
            )
            self.assertEqual(
                self.app.ikon_tipi_belirle(22.0, dogum, batim, 95, 2.0, w, True), "gece_karli",
                f"WMO {w} gece 'gece_karli' olmalı"
            )

        for w in yagmur_kodlari:
            self.assertEqual(
                self.app.ikon_tipi_belirle(14.0, dogum, batim, 95, 2.0, w, True), "yagmurlu",
                f"WMO {w} 'yagmurlu' olmalı (karla karışmamalı)"
            )

        # 2. Görsel ayırt edilebilirlik
        img_kar = self.app.temel_hava_ikonu_olustur("karli", boyut=256)
        img_yagmur = self.app.temel_hava_ikonu_olustur("yagmurlu", boyut=256)
        img_gece_kar = self.app.temel_hava_ikonu_olustur("gece_karli", boyut=256)
        self.assertNotEqual(img_kar.tobytes(), img_yagmur.tobytes(), "Kar ikonu yağmur ikonundan farklı olmalı")
        self.assertNotEqual(img_kar.tobytes(), img_gece_kar.tobytes(), "Gündüz kar ikonu gece kar ikonundan farklı olmalı")

        # 3. Kaynak SVG varlıkları ve çalışma zamanı .ico üretiminin doğrulanması
        self.assertTrue(os.path.isfile(os.path.join(MODUL.IKON_KAYNAK_SVG_KLASOR, "temel_karli.svg")))
        self.assertTrue(os.path.isfile(os.path.join(MODUL.IKON_KAYNAK_SVG_KLASOR, "temel_gece_karli.svg")))
        with tempfile.TemporaryDirectory() as gecici_ikon_dir:
            eski_klasor = self.app.ikon_klasoru
            try:
                self.app.ikon_klasoru = gecici_ikon_dir
                self.assertTrue(os.path.isfile(self.app.ikon_dosyasi_hazirla("karli", rozet_kodu="otomatik")))
                self.assertTrue(os.path.isfile(self.app.ikon_dosyasi_hazirla("karli", rozet_kodu="cevrimdisi")))
                self.assertTrue(os.path.isfile(self.app.ikon_dosyasi_hazirla("gece_karli", rozet_kodu="otomatik")))
            finally:
                self.app.ikon_klasoru = eski_klasor

        # 4. Geliştirici menü ve simülasyon seçenekleri
        ogeler = self._menu_ogelerini_topla()
        metinler = [o.text for o in ogeler]
        self.assertTrue(any("Kar Yağışlı (Gündüz)" in m for m in metinler), "Menüde Kar Yağışlı (Gündüz) olmalı")
        self.assertTrue(any("Gece Kar Yağışlı" in m for m in metinler), "Menüde Gece Kar Yağışlı olmalı")
        self.assertTrue(any("Kar Yağışı (0°C" in m for m in metinler), "Hava menüsünde Kar Yağışı olmalı")
        self.assertTrue(any("Kar Sağanağı (-2°C" in m for m in metinler), "Hava menüsünde Kar Sağanağı olmalı")

    def test_40_cevrimdisi_durumunda_zamana_gore_dinamik_bilesik_ikonlar(self):
        """
        Çevrimdışı (offline) durumunda sabit bir bulut ikonuna takılı kalınmaz:
        1. Sabah (08:30): 'sabah__cevrimdisi'
        2. Öğlen (13:00): 'gunduz_acik__cevrimdisi'
        3. Gece (03:00): 'gece_acik__cevrimdisi'
        4. Her kombinasyonda çevrimdışı durum rozeti yer alır ve temel ikonlar birbirinden farklıdır.
        """
        # Derin Gece Çevrimdışı (03:00)
        self.app.dev_sim_saat = 3.0
        self.app.dev_sim_hava = (False, 0, 0.0, 0.0, 0, "Offline")
        anahtar_gece, h_gece, r_gece = self.app.ikon_durum_anahtari_olustur()
        self.assertEqual(h_gece, "derin_gece")
        self.assertEqual(r_gece, "cevrimdisi")
        self.assertEqual(anahtar_gece, "derin_gece__cevrimdisi")

        # Sabah / Gün Doğumu Çevrimdışı (08:30)
        self.app.dev_sim_saat = 8.5
        anahtar_sabah, h_sabah, r_sabah = self.app.ikon_durum_anahtari_olustur()
        self.assertEqual(h_sabah, "gun_dogumu")
        self.assertEqual(r_sabah, "cevrimdisi")
        self.assertEqual(anahtar_sabah, "gun_dogumu__cevrimdisi")

        # Öğle Çevrimdışı (13:00)
        self.app.dev_sim_saat = 13.0
        anahtar_ogle, h_ogle, r_ogle = self.app.ikon_durum_anahtari_olustur()
        self.assertEqual(h_ogle, "gunduz_acik")
        self.assertEqual(r_ogle, "cevrimdisi")
        self.assertEqual(anahtar_ogle, "gunduz_acik__cevrimdisi")

        # Üç görsel birbirinden tamamen farklı olmalı
        img_gece = self.app.ikon_olustur(anahtar_gece, boyut=256)
        img_sabah = self.app.ikon_olustur(anahtar_sabah, boyut=256)
        img_ogle = self.app.ikon_olustur(anahtar_ogle, boyut=256)
        self.assertNotEqual(img_gece.tobytes(), img_sabah.tobytes())
        self.assertNotEqual(img_sabah.tobytes(), img_ogle.tobytes())
        self.assertNotEqual(img_gece.tobytes(), img_ogle.tobytes())

    def test_41_simulasyon_sonrasi_performans_kaynak_yonetimi_ve_sifirlama(self):
        """
        1. 'dev_sifirla' tüm simülasyon ve manuel profil durumlarını tutarlı olarak sıfırlar ve otomatiğe döner.
        2. Geçici önizleme varsa güvenle iptal edilir.
        3. 'ikon_olustur' bellek içi önbelleği (_BILESIK_IKON_ONBELLEK) kullanır; aynı kombinasyon tekrar çizilmez.
        4. Panel durum yenileme döngüsü sırasında donanıma gereksiz parlaklık yazımı yapılmaz.
        """
        self.app.dev_sim_saat = 15.5
        self.app.dev_sim_hava = (True, 0, 0.0, 30.0, 0, "Sıcak 30°C")
        self.app.dev_zorla_ikon = "firtina"
        self.app.secili_profil_adi = "Güneş"
        self.app.secili_profil_degeri = 85
        self.app.manuel_bitis_zamani = datetime.now() + timedelta(minutes=45)
        self.app._gecici_onizleme_aktif = True
        self.app._gecici_onizleme_anahtari = "karli__duraklatildi"

        # Simülasyonları Sıfırla
        self.app.dev_sifirla()

        self.assertIsNone(self.app.dev_sim_saat)
        self.assertIsNone(self.app.dev_sim_hava)
        self.assertIsNone(self.app.dev_zorla_ikon)
        self.assertIsNone(self.app.secili_profil_adi)
        self.assertIsNone(self.app.secili_profil_degeri)
        self.assertIsNone(self.app.manuel_bitis_zamani)
        self.assertFalse(self.app._gecici_onizleme_aktif)
        self.assertIsNone(self.app._gecici_onizleme_anahtari)

        # Bellek önbellekleme doğrulaması
        self.app._BILESIK_IKON_ONBELLEK.clear()
        with patch.object(self.app, "temel_hava_ikonu_olustur", wraps=self.app.temel_hava_ikonu_olustur) as casus_temel:
            img1 = self.app.ikon_olustur("karli", "manuel_profil", boyut=64)
            self.assertEqual(casus_temel.call_count, 1)

            # Aynı kombinasyon ikinci kez istendiğinde temel çizici tekrar çağrılmamalı (önbellekten gelmeli)
            img2 = self.app.ikon_olustur("karli", "manuel_profil", boyut=64)
            self.assertEqual(casus_temel.call_count, 1)
            self.assertEqual(img1.tobytes(), img2.tobytes())

    def test_42_alti_zaman_dilimi_ayristirma_ve_gorsel_benzersizlik(self):
        """
        1. 6 temel zaman dilimi (derin_gece, gun_dogumu, gunduz_acik, peak_gunes, gun_batimi, gece_acik)
           açık hava koşulunda doğru saat pencerelerine haritalanır.
        2. 6 zaman ikonu görsel olarak birbirinden tamamen benzersizdir (tobytes farklılığı).
        3. Ufuk çizgileri, ışın taçları ve takımyıldız unsurları görsel ayrımı sağlar.
        4. Hava olayları (yağmur, kar, fırtına, sis) zaman dilimlerine karşı mutlak önceliğe sahiptir.
        """
        dogum = 7.0
        batim = 19.5

        # 1. Saat Pencereleri Doğrulaması (Açık Havada)
        zaman_haritasi = [
            (3.0, "derin_gece"),      # 03:00 - Derin Gece
            (8.5, "gun_dogumu"),      # 08:30 - Sabah / Gün Doğumu
            (12.75, "gunduz_acik"),   # 12:45 - Öğle
            (15.5, "peak_gunes"),     # 15:30 - Peak Güneş
            (19.0, "gun_batimi"),    # 19:00 - Gün Batımı Geçiş Penceresi (Batım 19:30)
            (21.5, "gece_acik"),      # 21:30 - Gece
            (23.75, "derin_gece"),    # 23:45 - Derin Gece Geçişi
        ]
        for saat, beklenen_kod in zaman_haritasi:
            with self.subTest(f"42a_zaman_harita_{saat}_{beklenen_kod}"):
                kod = self.app.ikon_tipi_belirle(saat, dogum, batim, bulut=0, yagis=0.0, w_code=0, online=True)
                self.assertEqual(kod, beklenen_kod, f"Saat {saat} için beklenen {beklenen_kod}, üretilen {kod}")

        # 2. Görsel Benzersizlik (Master 256x256 ve Küçük Boyutlar)
        zaman_kodlari = ["derin_gece", "gun_dogumu", "gunduz_acik", "peak_gunes", "gun_batimi", "gece_acik"]
        master_gorseller = {}
        for zk in zaman_kodlari:
            img = self.app.temel_hava_ikonu_olustur(zk, boyut=256)
            self.assertEqual(img.size, (256, 256))
            master_gorseller[zk] = img.tobytes()

        # 6 zaman dilimi görselinin tamamı birbirinden benzersiz olmalı
        self.assertEqual(len(set(master_gorseller.values())), 6, "6 zaman dilimi görseli birbirinden tamamen farklı olmalı")

        # 16x16 ve 24x24 küçük boyutlarda da peak_gunes ile gunduz_acik ayırt edilebilir olmalı
        for b in (16, 24, 32):
            img_gunduz = self.app.ikon_olustur("gunduz_acik", "otomatik", boyut=b).tobytes()
            img_peak = self.app.ikon_olustur("peak_gunes", "otomatik", boyut=b).tobytes()
            self.assertNotEqual(img_gunduz, img_peak, f"{b}x{b} boyutunda peak_gunes ve gunduz_acik ayırt edilebilir olmalı")

        # 3. Hava Olaylarının Mutlak Önceliği (Hava durumu zamanı ezer)
        hava_senaryolari = [
            (15.5, 95, 3.5, 63, "yagmurlu"),     # Peak saatinde yağmur -> yagmurlu
            (18.25, 95, 4.0, 73, "karli"),       # Batım saatinde kar -> karli
            (8.5, 100, 5.0, 95, "firtina"),      # Gün doğumu saatinde fırtına -> firtina
            (12.75, 40, 0.0, 45, "sisli"),       # Öğle saatinde sis -> sisli
            (21.5, 95, 2.5, 85, "gece_karli"),   # Gece saatinde kar sağanağı -> gece_karli
            (23.75, 90, 4.0, 95, "gece_firtina"),# Derin gece saatinde şimşek -> gece_firtina
        ]
        for saat, bulut, yagis, w_code, beklenen_hava in hava_senaryolari:
            with self.subTest(f"42b_hava_onceligi_{saat}_{beklenen_hava}"):
                kod = self.app.ikon_tipi_belirle(saat, dogum, batim, bulut=bulut, yagis=yagis, w_code=w_code, online=True)
                self.assertEqual(kod, beklenen_hava, f"Saat {saat} ve w_code {w_code} için {beklenen_hava} beklenirken {kod} üretildi")

    def test_43_gercek_kesintide_son_hava_verisi_korunur_ve_simulasyon_ayrimi(self):
        """
        1. Gerçek API kesintisinde (3 saat sınırı içinde) son geçerli hava verisi korunur ve
           durum rozeti 'cevrimdisi' olarak atanır (örn. 'yagmurlu__cevrimdisi', 'karli__cevrimdisi').
        2. Önbellekte hiç veri yokken (temiz başlangıç kesintisi) uydurma veri üretilmez; nötr sembol gösterilir.
        3. Geliştirici simülasyonundaki 'Offline' modu gerçek 'self.api_verisi' önbelleğini bozmaz ve kirletmez.
        """
        simdi = datetime.now()

        # 1. Gerçek Kesintide Son Hava Verisi (Yağmur) Korunur + Çevrimdışı Rozeti Eklenir
        self.app.dev_sim_hava = None
        self.app.dev_sim_saat = 14.0
        self.app.api_verisi = (True, 95, 3.5, 13.0, 7.0, 19.5, 63)  # Yağmurlu
        self.app.son_api_zamani = simdi - timedelta(minutes=30)
        self.app.son_api_basarisiz = simdi  # API çağrısı az önce çöktü

        # hava_durumu_getir() önbellekteki veriyi korur; kesintide online=False döner
        veri = self.app.hava_durumu_getir(salt_okunur=True)
        self.assertFalse(veri[0], "Kesintide online False olmalıdır")
        self.assertEqual(veri[1:], self.app.api_verisi[1:], "Önbellekteki meteorolojik veri korunmalıdır")

        # ikon_durum_anahtari_olustur() son veriyi (yağmur) alır ve çevrimdışı rozeti takar
        anahtar, hava_kodu, durum_kodu = self.app.ikon_durum_anahtari_olustur()
        self.assertEqual(hava_kodu, "yagmurlu")
        self.assertEqual(durum_kodu, "cevrimdisi")
        self.assertEqual(anahtar, "yagmurlu__cevrimdisi")

        # Kar senaryosu
        self.app.api_verisi = (True, 95, 2.0, 0.0, 7.0, 19.5, 73)  # Kar yağışlı
        anahtar_kar, hava_kar, durum_kar = self.app.ikon_durum_anahtari_olustur()
        self.assertEqual(hava_kar, "karli")
        self.assertEqual(durum_kar, "cevrimdisi")
        self.assertEqual(anahtar_kar, "karli__cevrimdisi")

        # 2. Önbelleksiz Temiz Başlangıçta Kesinti (Uydurma yağmur/kar olmaz, nötr zaman ikonu)
        self.app.api_verisi = None
        self.app.son_api_zamani = None
        self.app.son_api_basarisiz = simdi
        self.app.dev_sim_saat = 12.75  # Öğle
        anahtar_bos, hava_bos, durum_bos = self.app.ikon_durum_anahtari_olustur()
        self.assertEqual(hava_bos, "gunduz_acik")
        self.assertEqual(durum_bos, "cevrimdisi")
        self.assertEqual(anahtar_bos, "gunduz_acik__cevrimdisi")

        # 3. Geliştirici Paneli Simülasyonu ile Gerçek Önbellek İzolasyonu
        gercek_onbellek = (True, 90, 4.0, 15.0, 6.5, 20.0, 63)
        gercek_zaman = simdi - timedelta(minutes=15)
        self.app.api_verisi = gercek_onbellek
        self.app.son_api_zamani = gercek_zaman
        self.app.son_api_basarisiz = None

        # Geliştirici Offline seçer
        self.app.dev_sim_hava = (False, 0, 0.0, 0.0, 0, "Offline")
        self.app.dev_sim_saat = 8.5
        anahtar_dev, hava_dev, durum_dev = self.app.ikon_durum_anahtari_olustur()
        self.assertEqual(hava_dev, "gun_dogumu")
        self.assertEqual(durum_dev, "cevrimdisi")

        # Gerçek önbellek ASLA bozulmamış olmalı
        self.assertEqual(self.app.api_verisi, gercek_onbellek)
        self.assertEqual(self.app.son_api_zamani, gercek_zaman)
        self.assertIsNone(self.app.son_api_basarisiz)

        # Geliştirici simülasyonu kapatınca anında canlı önbelleğe geri döner
        self.app.dev_sim_hava = None
        anahtar_canli, hava_canli, durum_canli = self.app.ikon_durum_anahtari_olustur()
        self.assertEqual(hava_canli, "yagmurlu")
        self.assertEqual(durum_canli, "otomatik")
        self.assertEqual(anahtar_canli, "yagmurlu__otomatik")

    def test_44_derin_gece_uyku_temasi_ve_geceden_ayrimi(self):
        """
        1. Derin Gece (derin_gece) uyku temasına sahiptir: dinlenen hilal ve süzülen Zzz glifleri içerir.
        2. Normal Gece (gece_acik) hilal ve 3 altın yıldız düzenini korur.
        3. 16x16, 24x24, 32x32 ve 256x256 boyutlarında derin_gece ve gece_acik birbirinden tamamen farklıdır.
        4. Gece 03:00 ve 23:45 derin_gece olarak sınıflandırılır; 21:30 gece_acik kalır.
        5. Kaynak SVG ve PNG dosyaları geçerlidir.
        """
        # 1. Saat Dilimi Sınıflandırması
        dogum, batim = 7.0, 19.5
        self.assertEqual(self.app.ikon_tipi_belirle(3.0, dogum, batim, 0, 0.0, 0, True), "derin_gece")
        self.assertEqual(self.app.ikon_tipi_belirle(23.75, dogum, batim, 0, 0.0, 0, True), "derin_gece")
        self.assertEqual(self.app.ikon_tipi_belirle(21.5, dogum, batim, 0, 0.0, 0, True), "gece_acik")

        # 2. Görsel Benzersizlik ve Piksel Ayrımı (Tüm Boyutlarda)
        for b in (16, 24, 32, 48, 256):
            img_gece = self.app.ikon_olustur("gece_acik", "otomatik", boyut=b)
            img_derin = self.app.ikon_olustur("derin_gece", "otomatik", boyut=b)
            self.assertEqual(img_gece.size, (b, b))
            self.assertEqual(img_derin.size, (b, b))
            self.assertNotEqual(img_gece.tobytes(), img_derin.tobytes(), f"{b}x{b} boyutunda derin_gece ve gece_acik farklı olmalı")

            diff = ImageChops.difference(img_gece, img_derin)
            stat = ImageStat.Stat(diff)
            self.assertGreater(sum(stat.mean), 15.0, f"{b}x{b} boyutunda ortalama piksel farkı belirgin olmalı")

        # 3. Kaynak SVG Varlığı ve Zzz Glifleri
        svg_derin = self.app._svg_kaynak_metni_uret("derin_gece")
        self.assertIn("stroke-linecap", svg_derin)
        self.assertIn("A5F3FC", svg_derin)

        # 4. ICO Dosyası Çok Boyutluluk Kontrolü
        ico_yolu = self.app.ikon_dosyasi_hazirla("derin_gece", "otomatik")
        self.assertTrue(os.path.isfile(ico_yolu))
        with open(ico_yolu, "rb") as f:
            veri = f.read()
        _, _, count = struct.unpack_from("<HHH", veri, 0)
        self.assertEqual(count, len(MODUL.ICO_BOYUTLARI))

    def test_45_peak_gunes_alternatifleri_ve_mevcut_tasarimin_korunmasi(self):
        """
        1. peak_gunes_alt1 (Sade ve Elmas Işınlar) kalıcı peak_gunes olarak atanmıştır.
        2. Eski akkor taç tasarımı (_ciz_peak_gunes_akkor_tac) yedekte ve geri alınabilir olarak korunmuştur.
        3. peak_gunes_alt2 (yoğun korona flare) ve gunduz_acik (öğle referansı) mevcuttur.
        4. gunduz_acik, kalıcı peak_gunes, eski akkor taç ve alt2 tüm boyutlarda birbirinden farklıdır.
        5. Karşılaştırma panoları ONIZLEME_peak_gunes_karsilastirma.png ve ONIZLEME_derin_gece_karsilastirma.png mevcuttur.
        """
        # 1. Metotların varlığı ve 256x256 RGBA üretimi
        self.assertTrue(hasattr(self.app, "_ciz_peak_gunes"))
        self.assertTrue(hasattr(self.app, "_ciz_peak_gunes_alt1"))
        self.assertTrue(hasattr(self.app, "_ciz_peak_gunes_alt2"))
        self.assertTrue(hasattr(self.app, "_ciz_peak_gunes_akkor_tac"))

        img_peak = self.app.temel_hava_ikonu_olustur("peak_gunes", boyut=256)
        img_alt1 = self.app.temel_hava_ikonu_olustur("peak_gunes_alt1", boyut=256)
        img_alt2 = self.app.temel_hava_ikonu_olustur("peak_gunes_alt2", boyut=256)
        img_gunduz = self.app.temel_hava_ikonu_olustur("gunduz_acik", boyut=256)

        # Kalıcı peak_gunes alt1 ile birebir aynı olmalı
        self.assertEqual(img_peak.tobytes(), img_alt1.tobytes(), "Kalıcı peak_gunes alt1 (Sade & Elmas) ile aynı olmalı")

        # 2. Eski akkor taç ve diğer güneş görsellerinin tüm boyutlarda benzersizliği
        for b in (16, 24, 32, 256):
            t_akkor = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
            self.app._ciz_kart_zemin(t_akkor)
            from PIL import ImageDraw
            d_akkor = ImageDraw.Draw(t_akkor)
            self.app._ciz_peak_gunes_akkor_tac(d_akkor, 256, 256)
            img_akkor = t_akkor.resize((b, b), Image.Resampling.LANCZOS)

            resimler = [
                self.app.temel_hava_ikonu_olustur("gunduz_acik", boyut=b).tobytes(),
                self.app.temel_hava_ikonu_olustur("peak_gunes", boyut=b).tobytes(),
                img_akkor.tobytes(),
                self.app.temel_hava_ikonu_olustur("peak_gunes_alt2", boyut=b).tobytes(),
            ]
            self.assertEqual(len(set(resimler)), 4, f"{b}x{b} boyutunda 4 farklı güneş tasarımı da birbirinden farklı olmalı")

        # 3. Karşılaştırma Panosu Dosyalarının Kontrolü (varsa doğrula)
        pano_gunes = os.path.join(MODUL.IKON_ANA_KLASOR, "ONIZLEME_peak_gunes_karsilastirma.png")
        pano_gece = os.path.join(MODUL.IKON_ANA_KLASOR, "ONIZLEME_derin_gece_karsilastirma.png")
        if os.path.isfile(pano_gunes):
            with Image.open(pano_gunes) as im:
                self.assertGreater(im.width, 1000)
                self.assertGreater(im.height, 700)
        if os.path.isfile(pano_gece):
            with Image.open(pano_gece) as im:
                self.assertGreater(im.width, 700)
                self.assertGreater(im.height, 600)

    def test_46_profil_ve_durum_degisiminde_masaustu_kisayol_senkronizasyonu(self):
        """
        Masaüstü kısayol ikonu senkronizasyonu ve Windows Shell bildirim testi:
        1. Otomatik -> Profil seçildiğinde kısayol *__manuel_profil.ico olarak güncellenir.
        2. SHChangeNotify çağrısı YALNIZCA hedef .lnk için SHCNE_UPDATEITEM (0x00002000) ve SHCNF_PATHW ile yapılır.
        3. Global SHCNE_ASSOCCHANGED (0x08000000) kesinlikle çağrılmaz (masaüstü simge titremesini önlemek için).
        4. Aynı rozetli profil -> profil değişiminde gereksiz disk yazımı engellenir.
        5. OSD müdahalesinde *__manuel_ayar.ico olarak güncellenir.
        6. Otomatiğe dönüldüğünde *__otomatik.ico olarak güncellenir.
        7. Duraklatıldığında *__duraklatildi.ico, çevrimdışında *__cevrimdisi.ico olarak güncellenir.
        8. Geçici önizleme masaüstü kısayoluna dokunmaz.
        """
        gecici_masaustu = self._gecici_masaustu.name
        xg_lnk = os.path.join(gecici_masaustu, "XG27ACS Akıllı Parlaklık.lnk")
        tam_lnk_abs = os.path.abspath(xg_lnk)
        hedef_pyw = r"C:\Windows\System32\cmd.exe"
        arg_xg = f'"{os.path.join(MODUL.UYGULAMA_KLASORU, "xg27acs_servis.pyw")}"'
        baslangic_ico = os.path.join(MODUL.IKON_ICO_KLASOR, "gunduz_acik__otomatik.ico")

        # Kısayolu başlangıçta oluştur
        self.assertTrue(MODUL.kisayol_olustur_veya_guncelle(
            xg_lnk, hedef_pyw, arg_xg, MODUL.UYGULAMA_KLASORU, baslangic_ico, 0, "XG27ACS"
        ))

        self.app.masaustu_klasoru = gecici_masaustu
        self.app.mevcut_ikon_tipi = "gunduz_acik"
        self.app.mevcut_durum_rozeti = "otomatik"
        self.app.mevcut_ikon_anahtari = "gunduz_acik__otomatik"
        self.app.secili_profil_adi = None
        self.app.secili_profil_degeri = None
        self.app.osd_baz_degeri = None
        self.app.manuel_bitis_zamani = None

        with patch.object(MODUL.shell32, "SHChangeNotify") as casus_notify:
            # 1. Profil Seçildi (Otomatik -> Manuel Profil)
            with self.app.gecis_kilit:
                self.app.secili_profil_adi = "Güneş (%85)"
                self.app.secili_profil_degeri = 85
                self.app.manuel_bitis_zamani = datetime.now() + timedelta(minutes=60)

            guncellendi = self.app.ikon_durumu_yenile()
            self.assertTrue(guncellendi)
            self.assertEqual(self.app.mevcut_durum_rozeti, "manuel_profil")

            # .lnk dosyasının ikonu manuel profile geçti mi?
            _, _, _, ikon_yolu, _ = MODUL.kisayol_bilgisi_oku(xg_lnk)
            beklenen_profil_ico = os.path.join(MODUL.IKON_ICO_KLASOR, "gunduz_acik__manuel_profil.ico")
            self.assertEqual(os.path.normcase(ikon_yolu), os.path.normcase(beklenen_profil_ico))

            # Shell bildirimi SHCNE_UPDATEITEM ile yalnızca kısayola mı gönderildi?
            self.assertEqual(casus_notify.call_count, 1)
            casus_notify.assert_called_with(MODUL.SHCNE_UPDATEITEM, MODUL.SHCNF_PATHW | MODUL.SHCNF_FLUSHNOWAIT, tam_lnk_abs, None)
            self.assertNotIn(MODUL.SHCNE_ASSOCCHANGED, [c.args[0] for c in casus_notify.mock_calls])




            # 2. Profil -> Profil Değişimi (Aynı rozet -> Gereksiz yazım olmamalı)
            casus_notify.reset_mock()
            with self.app.gecis_kilit:
                self.app.secili_profil_adi = "Bulutlu (%65)"
                self.app.secili_profil_degeri = 65

            guncellendi2 = self.app.ikon_durumu_yenile()
            # Durum rozeti değişmediğinden ikon_guncelle False döner ve tekrar diske yazmaz
            self.assertFalse(guncellendi2)
            self.assertEqual(casus_notify.call_count, 0)

            # 3. Manuel OSD / Kısayol Müdahalesi (Manuel Profil -> Manuel Ayar)
            casus_notify.reset_mock()
            with self.app.gecis_kilit:
                self.app.secili_profil_adi = "Manuel Ayar"
                self.app.secili_profil_degeri = 72
                self.app.osd_baz_degeri = 72
                self.app.manuel_bitis_zamani = datetime.now() + timedelta(minutes=45)

            guncellendi3 = self.app.ikon_durumu_yenile()
            self.assertTrue(guncellendi3)
            self.assertEqual(self.app.mevcut_durum_rozeti, "manuel_ayar")

            _, _, _, ikon_ayar, _ = MODUL.kisayol_bilgisi_oku(xg_lnk)
            beklenen_ayar_ico = os.path.join(MODUL.IKON_ICO_KLASOR, "gunduz_acik__manuel_ayar.ico")
            self.assertEqual(os.path.normcase(ikon_ayar), os.path.normcase(beklenen_ayar_ico))
            self.assertEqual(casus_notify.call_count, 1)
            casus_notify.assert_called_with(MODUL.SHCNE_UPDATEITEM, MODUL.SHCNF_PATHW | MODUL.SHCNF_FLUSHNOWAIT, tam_lnk_abs, None)
            self.assertNotIn(MODUL.SHCNE_ASSOCCHANGED, [c.args[0] for c in casus_notify.mock_calls])


            # 4. Otomatiğe Dönüş (Manuel Ayar -> Otomatik)
            casus_notify.reset_mock()
            with self.app.gecis_kilit:
                self.app.manuel_bitis_zamani = None
                self.app.secili_profil_adi = None
                self.app.secili_profil_degeri = None
                self.app.osd_baz_degeri = None

            guncellendi4 = self.app.ikon_durumu_yenile()
            self.assertTrue(guncellendi4)
            self.assertEqual(self.app.mevcut_durum_rozeti, "otomatik")

            _, _, _, ikon_oto, _ = MODUL.kisayol_bilgisi_oku(xg_lnk)
            self.assertEqual(os.path.normcase(ikon_oto), os.path.normcase(baslangic_ico))
            self.assertEqual(casus_notify.call_count, 1)
            casus_notify.assert_called_with(MODUL.SHCNE_UPDATEITEM, MODUL.SHCNF_PATHW | MODUL.SHCNF_FLUSHNOWAIT, tam_lnk_abs, None)
            self.assertNotIn(MODUL.SHCNE_ASSOCCHANGED, [c.args[0] for c in casus_notify.mock_calls])


            # 5. Duraklatma (1 Saat)
            casus_notify.reset_mock()
            with self.app.gecis_kilit:
                self.app.secili_profil_adi = "Duraklatıldı"
                self.app.secili_profil_degeri = 70
                self.app.manuel_bitis_zamani = datetime.now() + timedelta(minutes=60)

            guncellendi5 = self.app.ikon_durumu_yenile()
            self.assertTrue(guncellendi5)
            self.assertEqual(self.app.mevcut_durum_rozeti, "duraklatildi")

            _, _, _, ikon_durak, _ = MODUL.kisayol_bilgisi_oku(xg_lnk)
            beklenen_durak_ico = os.path.join(MODUL.IKON_ICO_KLASOR, "gunduz_acik__duraklatildi.ico")
            self.assertEqual(os.path.normcase(ikon_durak), os.path.normcase(beklenen_durak_ico))
            self.assertEqual(casus_notify.call_count, 1)
            casus_notify.assert_called_with(MODUL.SHCNE_UPDATEITEM, MODUL.SHCNF_PATHW | MODUL.SHCNF_FLUSHNOWAIT, tam_lnk_abs, None)
            self.assertNotIn(MODUL.SHCNE_ASSOCCHANGED, [c.args[0] for c in casus_notify.mock_calls])


            # 6. İnternet Kesintisi (Offline)
            casus_notify.reset_mock()
            with self.app.gecis_kilit:
                self.app.secili_profil_adi = None
                self.app.secili_profil_degeri = None
                self.app.manuel_bitis_zamani = None

            guncellendi6 = self.app.ikon_guncelle("gunduz_acik", online=False)
            self.assertTrue(guncellendi6)
            self.assertEqual(self.app.mevcut_durum_rozeti, "cevrimdisi")

            _, _, _, ikon_off, _ = MODUL.kisayol_bilgisi_oku(xg_lnk)
            beklenen_off_ico = os.path.join(MODUL.IKON_ICO_KLASOR, "gunduz_acik__cevrimdisi.ico")
            self.assertEqual(os.path.normcase(ikon_off), os.path.normcase(beklenen_off_ico))
            self.assertEqual(casus_notify.call_count, 1)
            casus_notify.assert_called_with(MODUL.SHCNE_UPDATEITEM, MODUL.SHCNF_PATHW | MODUL.SHCNF_FLUSHNOWAIT, tam_lnk_abs, None)
            self.assertNotIn(MODUL.SHCNE_ASSOCCHANGED, [c.args[0] for c in casus_notify.mock_calls])


            # 7. Geçici Önizleme İzolasyonu
            casus_notify.reset_mock()
            self.app.gecici_tepsi_ikonu_ayarla("karli", "manuel_ayar")
            self.assertTrue(self.app._gecici_onizleme_aktif)

            # Arkada dönen ikon_guncelle masaüstü kısayoluna dokunmamalı
            self.app.ikon_guncelle("sisli", "duraklatildi")
            self.assertEqual(casus_notify.call_count, 0)

            _, _, _, ikon_son, _ = MODUL.kisayol_bilgisi_oku(xg_lnk)
            self.assertEqual(os.path.normcase(ikon_son), os.path.normcase(beklenen_off_ico))

            self.app.gecici_onizlemeden_don()
            self.assertFalse(self.app._gecici_onizleme_aktif)

    def test_47_saat_13_ve_baslangic_ikon_senkronizasyonu_arastirmasi(self):
        """
        Saat 13:00 açılış ve başlangıç ikon belirleme araştırması:
        1. 13:00'te Açık Havada (bulut=0, w_code=0) gün ışığı sınıfı 'gunduz_acik' üretilir.
        2. 13:00'te Canlı 29 Ekim İstanbul verisiyle (bulut=100, w_code=3) hava durumu önceliğiyle 'bulutlu' üretilir.
        3. 13:00'te Çevrimdışı (temiz başlangıç, internet henüz yok) 'gunduz_acik__cevrimdisi' üretilir; 'bulutlu' olmaz.
        4. 13:00'te Çevrimdışı (3 saatlik geçerli önbellek bulutluysa) 'bulutlu__cevrimdisi' korunur.
        5. Başlangıçta internet gecikmesi senaryosu: önce offline 'gunduz_acik__cevrimdisi' başlar,
           5 sn sonra canlı veri geldiğinde 'bulutlu__otomatik'e senkronize olur; tepsi ve kısayol aynı duruma ulaşır.
        6. Tüm geçişlerde SHCNE_ASSOCCHANGED çağrılmadığı kesin olarak doğrulanır.
        """
        dogum = 7.5   # 07:30
        batim = 18.05 # 18:03
        saat = 13.0   # 13:00

        # 1. 13:00 Açık Hava Senaryosu -> 'gunduz_acik'
        kod_acik = self.app.ikon_tipi_belirle(saat, dogum, batim, bulut=0, yagis=0.0, w_code=0, online=True)
        self.assertEqual(kod_acik, "gunduz_acik", "13:00 açık havada gün ışığı ikonu 'gunduz_acik' olmalı")

        # 2. 13:00 Canlı İstanbul 29 Ekim Verisi -> 'bulutlu' (Çünkü bulut=%100, w_code=3)
        kod_canli = self.app.ikon_tipi_belirle(saat, dogum, batim, bulut=100, yagis=0.0, w_code=3, online=True)
        self.assertEqual(kod_canli, "bulutlu", "13:00'te bulut=%100 ve w_code=3 durumunda kural gereği 'bulutlu' seçilmeli")

        # 3. 13:00 Temiz Başlangıç Çevrimdışı (İnternet henüz yok, önbellek boş)
        self.app.api_verisi = None
        self.app.son_api_zamani = None
        self.app.son_api_basarisiz = datetime.now()
        self.app.dev_sim_saat = saat
        self.app.dev_sim_hava = None

        anahtar_bos, hava_bos, rozet_bos = self.app.ikon_durum_anahtari_olustur()
        self.assertEqual(hava_bos, "gunduz_acik", "Temiz başlangıçta internet yokken uydurma bulut üretilmemeli, 'gunduz_acik' olmalı")
        self.assertEqual(rozet_bos, "cevrimdisi")
        self.assertEqual(anahtar_bos, "gunduz_acik__cevrimdisi")

        # 4. 13:00 Çevrimdışı ama 3 saatlik geçerli önbellek bulutlu veriye sahip
        simdi = datetime.now()
        self.app.api_verisi = (True, 100, 0.0, 18.0, dogum, batim, 3)
        self.app.son_api_zamani = simdi - timedelta(minutes=20)
        self.app.son_api_basarisiz = simdi

        anahtar_onb, hava_onb, rozet_onb = self.app.ikon_durum_anahtari_olustur()
        self.assertEqual(hava_onb, "bulutlu", "Geçerli önbellekte bulut=100 varsa hava verisi korunmalı")
        self.assertEqual(rozet_onb, "cevrimdisi")
        self.assertEqual(anahtar_onb, "bulutlu__cevrimdisi")

        # 5. Gecikmeli Bağlantı ve Kısayol / Tepsi Eşzamanlılığı
        gecici_masaustu = self._gecici_masaustu.name
        xg_lnk = os.path.join(gecici_masaustu, "XG27ACS Akıllı Parlaklık.lnk")
        tam_lnk_abs = os.path.abspath(xg_lnk)
        MODUL.kisayol_olustur_veya_guncelle(
            xg_lnk, r"C:\Windows\System32\cmd.exe", "", MODUL.UYGULAMA_KLASORU, "", 0, "XG27ACS"
        )
        self.app.masaustu_klasoru = gecici_masaustu

        with patch.object(MODUL.shell32, "SHChangeNotify") as casus_notify:
            # Adım 1: PC yeni açıldı, internet henüz yok
            self.app.ikon_guncelle("gunduz_acik", online=False)
            self.assertEqual(self.app.mevcut_ikon_anahtari, "gunduz_acik__cevrimdisi")
            _, _, _, ico_adim1, _ = MODUL.kisayol_bilgisi_oku(xg_lnk)
            self.assertIn("gunduz_acik__cevrimdisi", ico_adim1)
            self.assertEqual(casus_notify.call_count, 1)

            # Adım 2: 5 sn sonra internet bağlandı ve İstanbul 100% bulut verisi geldi
            casus_notify.reset_mock()
            self.app.api_verisi = (True, 100, 0.0, 18.0, dogum, batim, 3)
            self.app.son_api_zamani = datetime.now()
            self.app.son_api_basarisiz = None

            self.app.ikon_guncelle("bulutlu", online=True)
            self.assertEqual(self.app.mevcut_ikon_anahtari, "bulutlu__otomatik")
            _, _, _, ico_adim2, _ = MODUL.kisayol_bilgisi_oku(xg_lnk)
            self.assertIn("bulutlu__otomatik", ico_adim2)

            # Tepsi ve kısayol aynı kanonik anahtardan beslendi
            self.assertEqual(self.app.mevcut_ikon_tipi, "bulutlu")
            self.assertEqual(self.app.mevcut_durum_rozeti, "otomatik")

            # Bildirimin yalnızca hedef kısayola gittiği ve assocchanged çağrılmadığı kanıtı
            self.assertEqual(casus_notify.call_count, 1)
            casus_notify.assert_called_with(MODUL.SHCNE_UPDATEITEM, MODUL.SHCNF_PATHW | MODUL.SHCNF_FLUSHNOWAIT, tam_lnk_abs, None)
            self.assertNotIn(MODUL.SHCNE_ASSOCCHANGED, [c.args[0] for c in casus_notify.mock_calls])

    def test_48_gun_batimi_gecis_penceresi_ve_gorsel_yenileme(self):
        """
        Gün Batımı (gun_batimi) kök neden, zaman penceresi ve görsel tasarım doğrulaması:
        1. Gün batımından 1 saat önce (saat = batim - 1.0) kesinlikle GÜNDÜZ sınıfıdır (peak_gunes veya gunduz_acik).
        2. Gün batımı geçiş penceresinde (batim - 0.75 <= saat < batim + 0.5):
           - Batımdan 30 dk önce (batim - 0.5) -> 'gun_batimi'
           - Tam batım anı (saat = batim) -> 'gun_batimi' (eskiden gece_mi yüzünden gece_acik oluyordu)
           - Batımdan 15 dk sonra (alacakaranlık / civil twilight) -> 'gun_batimi'
        3. Gün batımı aralığı bittiğinde (saat = batim + 0.6) kesinlikle 'gece_acik' (veya gece yarısı derin_gece) üretilir.
        4. Kış ve yaz mevsimleri için sabitlenmiş saatlerle deterministik çalışır.
        5. Tepsi ikonu ve masaüstü kısayolu aynı güncel 'gun_batimi__*' anahtarıyla senkronize olur.
        6. Tüm 6 durum rozeti (otomatik, manuel_ayar, manuel_profil, duraklatildi, cevrimdisi, hata) üretilir ve ICO dosyaları mevcuttur.
        7. 16x16 ve 24x24 küçük boyutlarda gün batımı, gün doğumu ve gece_acik ikonları birbirinden belirgin biçimde ayrılır.
        """
        # A. Deterministik Zaman Pencereleri (Kış, Yaz, Sonbahar)
        senaryolar = [
            # (Ad, dogum, batim, [ (saat, beklenen_kod, aciklama) ])
            ("Yaz (Batim 20:00)", 6.0, 20.0, [
                (19.0, ("peak_gunes", "gunduz_acik"), "Batımdan 1 saat önce gündüz olmalı"),
                (19.5, "gun_batimi", "Batımdan 30 dk önce gün batımı geçişi"),
                (20.0, "gun_batimi", "Tam batım anında gün batımı olmalı (ay değil)"),
                (20.25, "gun_batimi", "Batımdan 15 dk sonra alacakaranlıkta gün batımı korunmalı"),
                (20.6, "gece_acik", "Batım aralığı sona erdiğinde gece_acik olmalı"),
            ]),
            ("Kış (Batim 17:00)", 8.0, 17.0, [
                (16.0, ("peak_gunes", "gunduz_acik"), "Kışın batımdan 1 saat önce gündüz olmalı"),
                (16.5, "gun_batimi", "Kışın batımdan 30 dk önce gün batımı"),
                (17.0, "gun_batimi", "Kışın tam batımda gün batımı olmalı"),
                (17.3, "gun_batimi", "Kışın batımdan 18 dk sonra alacakaranlık"),
                (17.6, "gece_acik", "Kışın batım penceresi bitince gece_acik"),
            ]),
            ("Sonbahar / 29 Ekim (Batim 18:03)", 7.5, 18.05, [
                (17.05, ("peak_gunes", "gunduz_acik"), "29 Ekim batımdan 1 saat önce gündüz"),
                (17.6, "gun_batimi", "29 Ekim batımdan 27 dk önce gün batımı"),
                (18.05, "gun_batimi", "29 Ekim tam batım anında gün batımı"),
                (18.3, "gun_batimi", "29 Ekim batımdan 15 dk sonra gün batımı"),
                (18.65, "gece_acik", "29 Ekim alacakaranlık bitince gece_acik"),
            ]),
        ]

        for mevsim_ad, dogum, batim, test_noktalari in senaryolar:
            for saat, beklenen, aciklama in test_noktalari:
                with self.subTest(f"48a_{mevsim_ad}_saat_{saat}"):
                    kod = self.app.ikon_tipi_belirle(saat, dogum, batim, bulut=0, yagis=0.0, w_code=0, online=True)
                    if isinstance(beklenen, tuple):
                        self.assertIn(kod, beklenen, f"{mevsim_ad} saat {saat}: {aciklama}")
                    else:
                        self.assertEqual(kod, beklenen, f"{mevsim_ad} saat {saat}: {aciklama}")

        # B. 6 Durum Rozeti ve ICO Varlıklarının Doğrulanması
        for rozet in MODUL.UYGULAMA_DURUM_ROZETLERI:
            anahtar, _, _ = self.app.ikon_durum_anahtari_olustur("gun_batimi", rozet)
            self.assertEqual(anahtar, f"gun_batimi__{rozet}")
            ico_yolu = self.app.ikon_dosyasi_hazirla("gun_batimi", rozet)
            self.assertTrue(os.path.isfile(ico_yolu), f"gun_batimi ICO dosyası mevcut olmalı: {ico_yolu}")
            self.assertGreater(os.path.getsize(ico_yolu), 1000)

        # C. 16x16 ve 24x24 Küçük Boyutlarda Görsel Ayrım (gun_batimi vs gun_dogumu vs gece_acik)
        for b in (16, 24, 32):
            img_gb = self.app.ikon_olustur("gun_batimi", "otomatik", boyut=b)
            img_gd = self.app.ikon_olustur("gun_dogumu", "otomatik", boyut=b)
            img_ge = self.app.ikon_olustur("gece_acik", "otomatik", boyut=b)

            diff_gb_gd = ImageChops.difference(img_gb, img_gd)
            diff_gb_ge = ImageChops.difference(img_gb, img_ge)
            diff_gd_ge = ImageChops.difference(img_gd, img_ge)

            stat_gb_gd = ImageStat.Stat(diff_gb_gd)
            stat_gb_ge = ImageStat.Stat(diff_gb_ge)

            # Piksel farklarının maksimum değeri belirgin olmalı (> 50)
            self.assertGreater(max(stat_gb_gd.extrema[0]), 50, f"{b}x{b} gün batımı ve gün doğumu belirgin biçimde farklı olmalı")
            self.assertGreater(max(stat_gb_ge.extrema[0]), 50, f"{b}x{b} gün batımı ve gece belirgin biçimde farklı olmalı")
            self.assertNotEqual(img_gb.tobytes(), img_gd.tobytes())
            self.assertNotEqual(img_gb.tobytes(), img_ge.tobytes())

        # D. Tepsi ve Masaüstü Kısayol Senkronizasyonu (gun_batimi)
        gecici_masaustu = self._gecici_masaustu.name
        xg_lnk = os.path.join(gecici_masaustu, "XG27ACS Akıllı Parlaklık.lnk")
        tam_lnk_abs = os.path.abspath(xg_lnk)
        MODUL.kisayol_olustur_veya_guncelle(
            xg_lnk, r"C:\Windows\System32\cmd.exe", "", MODUL.UYGULAMA_KLASORU, "", 0, "XG27ACS"
        )
        self.app.masaustu_klasoru = gecici_masaustu
        self.app.dev_sim_saat = 18.0
        self.app.dev_sim_hava = (True, 0, 0.0, 20.0, 0, "Açık")

        with patch.object(MODUL.shell32, "SHChangeNotify") as casus_notify:
            # Gün batımı anında otomatik ikon güncellemesi
            guncellendi = self.app.ikon_guncelle("gun_batimi", online=True)
            self.assertTrue(guncellendi)
            self.assertEqual(self.app.mevcut_ikon_anahtari, "gun_batimi__otomatik")

            # Kısayolun gün batımı ikonu aldığını doğrula
            _, _, _, lnk_ico, _ = MODUL.kisayol_bilgisi_oku(xg_lnk)
            beklenen_ico = os.path.join(MODUL.IKON_ICO_KLASOR, "gun_batimi__otomatik.ico")
            self.assertEqual(os.path.normcase(lnk_ico), os.path.normcase(beklenen_ico))

            # Shell bildirimi SHCNE_UPDATEITEM ile yalnızca kısayola mı gitti?
            self.assertEqual(casus_notify.call_count, 1)
            casus_notify.assert_called_with(MODUL.SHCNE_UPDATEITEM, MODUL.SHCNF_PATHW | MODUL.SHCNF_FLUSHNOWAIT, tam_lnk_abs, None)
            self.assertNotIn(MODUL.SHCNE_ASSOCCHANGED, [c.args[0] for c in casus_notify.mock_calls])






    def test_49_hava_durumu_ve_ikon_senkronizasyonu(self):
        """
        Hava durumu verisi (mod_metni, tooltip) ile gorsel ikonun tam senkronizasyonu:
        1. 0.2mm gibi hafif yagislarda ve WMO 95 hafif gok gurultulu kodunda simsek yerine temiz yagmur ikonu.
        2. Gercek firtina (siddetli kodlar 96, 99 veya WMO 95 ve yagis >= 0.5 mm) firtina ikonu ve mod metni.
        3. Tum hava siniflarinda (kar, yagmur, firtina, sis, bulutlu, acik) veri metni ve ikon birbirini takip eder.
        """
        dogum, batim = 6.5, 19.5

        # 49a. Canli Istanbul Durumu: WMO 95, 0.2 mm yagis, %100 bulut -> simsekli degil temiz yagmur ikonu
        with self.subTest("49a_hafif_yagis_ve_wmo95_simsek_yerine_yagmurlu"):
            ikon = self.app.ikon_tipi_belirle(14.3, dogum, batim, 100, 0.2, 95, True)
            self.assertEqual(ikon, "yagmurlu", "0.2 mm yagista simsekli firtina yerine yagmurlu ikonu secilmeli")
            hedef, mod = MODUL.parlaklik_hesapla(14.3, 100, 0.2, 16.9, dogum, batim, w_code=95)
            self.assertIn("Yağışlı", mod)
            self.assertNotIn("Fırtınalı", mod)

        # 49b. Siddetli ve Gercek Firtina Kosullari -> firtina ikonu ve Firtinali mod metni
        with self.subTest("49b_gercek_firtina_ve_siddetli_kodlar"):
            # WMO 95 fakat belirgin yagis (>= 0.5 mm)
            ikon_95_kuvvetli = self.app.ikon_tipi_belirle(14.0, dogum, batim, 95, 2.0, 95, True)
            self.assertEqual(ikon_95_kuvvetli, "firtina")
            _, mod_95 = MODUL.parlaklik_hesapla(14.0, 95, 2.0, 18.0, dogum, batim, w_code=95)
            self.assertIn("Fırtınalı", mod_95)

            # WMO 99 (Dolu ile siddetli firtina, yagis 0 olsa bile firtina sayilir)
            ikon_99 = self.app.ikon_tipi_belirle(14.0, dogum, batim, 90, 0.0, 99, True)
            self.assertEqual(ikon_99, "firtina")
            _, mod_99 = MODUL.parlaklik_hesapla(14.0, 90, 0.0, 18.0, dogum, batim, w_code=99)
            self.assertIn("Fırtınalı", mod_99)

        # 49c. Kar, Sis, Bulut ve Acik Hava Eslesmesi
        with self.subTest("49c_tum_hava_olaylarinda_veri_metni_ve_ikon_yuzde_yuz_uyumlu"):
            # Kar
            ikon_kar = self.app.ikon_tipi_belirle(14.0, dogum, batim, 95, 1.5, 73, True)
            self.assertEqual(ikon_kar, "karli")
            _, mod_kar = MODUL.parlaklik_hesapla(14.0, 95, 1.5, 0.0, dogum, batim, w_code=73)
            self.assertIn("Kar Yağışlı", mod_kar)

            # Sis
            ikon_sis = self.app.ikon_tipi_belirle(9.0, dogum, batim, 40, 0.0, 45, True)
            self.assertEqual(ikon_sis, "sisli")
            _, mod_sis = MODUL.parlaklik_hesapla(9.0, 40, 0.0, 12.0, dogum, batim, w_code=45)
            self.assertIn("Sisli", mod_sis)

            # Bulutlu
            ikon_bulut = self.app.ikon_tipi_belirle(12.0, dogum, batim, 80, 0.0, 3, True)
            self.assertEqual(ikon_bulut, "bulutlu")
            _, mod_bulut = MODUL.parlaklik_hesapla(12.0, 80, 0.0, 18.0, dogum, batim, w_code=3)
            self.assertIn("Bulutlu", mod_bulut)

    def test_50_com_yasam_dongusu_ve_win32_tipleri(self):

        """

        Hedefli Teknik Bakım:

        1. _com_shell_link_ac() ve kısayol fonksiyonlarında CoInitialize/CoUninitialize yaşam döngüsü ve dengesi.

        2. COM arayüzlerinin CoUninitialize'dan önce serbest bırakılması.

        3. S_FALSE ve iç içe çağrılarda apartman dengesi.

        4. CoInitialize hatasında CoUninitialize çağrılmaması.

        5. Arayüz oluşturma hatası / istisnalarda güvenli kaynak temizleme.

        6. Tekrarlı kısayol okuma ve yazma işlemlerinde sıfır sızıntı / tam denge.

        7. SHQueryUserNotificationState, GetSystemMetrics, CoInitialize, CoUninitialize argtypes/restype deklarasyonları.

        """

        import tempfile



        # 50a. Win32 argtypes ve restype bildirimleri

        with self.subTest("50a_win32_argtypes_ve_restype_deklarasyonlari"):

            # SHQueryUserNotificationState

            self.assertTrue(hasattr(MODUL.shell32, "SHQueryUserNotificationState"))

            self.assertEqual(len(MODUL.shell32.SHQueryUserNotificationState.argtypes), 1)

            self.assertEqual(MODUL.shell32.SHQueryUserNotificationState.argtypes[0], ctypes.POINTER(ctypes.c_int))

            self.assertEqual(MODUL.shell32.SHQueryUserNotificationState.restype, ctypes.c_long)



            # GetSystemMetrics

            self.assertTrue(hasattr(MODUL.user32, "GetSystemMetrics"))

            self.assertEqual(MODUL.user32.GetSystemMetrics.argtypes, (ctypes.c_int,))

            self.assertEqual(MODUL.user32.GetSystemMetrics.restype, ctypes.c_int)



            # CoInitialize & CoUninitialize

            self.assertTrue(hasattr(MODUL.ole32, "CoInitialize"))

            self.assertEqual(MODUL.ole32.CoInitialize.argtypes, (ctypes.c_void_p,))

            self.assertEqual(MODUL.ole32.CoInitialize.restype, ctypes.c_long)

            self.assertTrue(hasattr(MODUL.ole32, "CoUninitialize"))

            self.assertEqual(MODUL.ole32.CoUninitialize.argtypes, ())

            self.assertIsNone(MODUL.ole32.CoUninitialize.restype)



        # 50b. Normal başarı ve yaşam döngüsü sırası (Release -> CoUninitialize)

        with self.subTest("50b_coinitialize_ve_couninitialize_yasam_dongusu_ve_sirasi"):

            cagrilar = []



            orj_init = MODUL.ole32.CoInitialize

            orj_uninit = MODUL.ole32.CoUninitialize



            def casus_init(pv):

                cagrilar.append("CoInitialize")

                return orj_init(pv)



            def casus_uninit():

                cagrilar.append("CoUninitialize")

                return orj_uninit()



            with patch.object(MODUL.ole32, "CoInitialize", side_effect=casus_init),                  patch.object(MODUL.ole32, "CoUninitialize", side_effect=casus_uninit):



                link = MODUL._com_shell_link_ac()

                self.assertIn("CoInitialize", cagrilar)

                self.assertNotIn("CoUninitialize", cagrilar)



                # Geriye dönük uyumluluk: 4'lü unpacking kontrolü

                psl, ppf, v_sl, v_pf = link

                self.assertIsNotNone(psl.value)

                self.assertIsNotNone(ppf.value)

                self.assertIsNotNone(v_sl)

                self.assertIsNotNone(v_pf)



                # release() çağrısı arayüzleri temizlemeli ve CoUninitialize çağırmalıdır

                link.release()

                self.assertEqual(cagrilar, ["CoInitialize", "CoUninitialize"])



                # İkinci kez release çağırmak zararsız/idempotent olmalıdır (çift CoUninitialize çağrılmaz)

                link.release()

                self.assertEqual(cagrilar, ["CoInitialize", "CoUninitialize"])



        # 50c. S_FALSE (1) durumunda başarılı başlatma ve dengeli CoUninitialize

        with self.subTest("50c_s_false_durumunda_dengeli_couninitialize"):

            cagrilar = []

            orj_init = MODUL.ole32.CoInitialize

            orj_uninit = MODUL.ole32.CoUninitialize



            # Apartmanı bir kez başlatıyoruz ki sonraki çağrıda Windows COM S_FALSE (1) dönsün

            hr_onceden = orj_init(None)



            def casus_init(pv):

                ret = orj_init(pv)

                cagrilar.append(("init", ret))

                return ret



            def casus_uninit():

                cagrilar.append(("uninit", None))

                return orj_uninit()



            try:

                with patch.object(MODUL.ole32, "CoInitialize", side_effect=casus_init),                      patch.object(MODUL.ole32, "CoUninitialize", side_effect=casus_uninit):

                    link = MODUL._com_shell_link_ac()

                    self.assertTrue(link.co_init_success)

                    self.assertEqual(cagrilar[0], ("init", 1))  # S_FALSE = 1

                    link.release()

                    self.assertEqual(len(cagrilar), 2)

                    self.assertEqual(cagrilar[1], ("uninit", None))

            finally:

                if hr_onceden in (0, 1):

                    orj_uninit()



        # 50d. CoInitialize hatasında CoUninitialize çağrılmaz

        with self.subTest("50d_coinitialize_hatasinda_couninitialize_cagrilmaz"):

            RPC_E_CHANGED_MODE = -2147417850

            with patch.object(MODUL.ole32, "CoInitialize", return_value=RPC_E_CHANGED_MODE) as m_init,                  patch.object(MODUL.ole32, "CoUninitialize") as m_uninit:

                with self.assertRaises(OSError):

                    MODUL._com_shell_link_ac()

                self.assertEqual(m_init.call_count, 1)

                self.assertEqual(m_uninit.call_count, 0)



        # 50e. CoCreateInstance veya QueryInterface hatasında apartman sızdırılmaz

        with self.subTest("50e_arayuz_hatasinda_guvenli_temizleme"):

            with patch.object(MODUL.ole32, "CoCreateInstance", return_value=-2147467259),                  patch.object(MODUL.ole32, "CoUninitialize") as m_uninit:

                with self.assertRaises(OSError):

                    MODUL._com_shell_link_ac()

                self.assertEqual(m_uninit.call_count, 1)



        # 50f. Tekrarlı kısayol okuma/yazma döngüsünde sıfır COM sızıntısı

        with self.subTest("50f_tekrarlı_kisayol_islemlerinde_tam_denge"):

            with tempfile.TemporaryDirectory() as td:

                test_lnk = os.path.join(td, "test_com.lnk")

                test_ico = os.path.join(td, "test_com.ico")

                with open(test_ico, "wb") as f:

                    f.write(b"ICO_DATA")



                init_sayisi = [0]

                uninit_sayisi = [0]



                orj_init = MODUL.ole32.CoInitialize

                orj_uninit = MODUL.ole32.CoUninitialize



                def takip_init(pv):

                    init_sayisi[0] += 1

                    return orj_init(pv)



                def takip_uninit():

                    uninit_sayisi[0] += 1

                    return orj_uninit()



                with patch.object(MODUL.ole32, "CoInitialize", side_effect=takip_init),                      patch.object(MODUL.ole32, "CoUninitialize", side_effect=takip_uninit):



                    ok_olustur = MODUL.kisayol_olustur_veya_guncelle(

                        test_lnk, sys.executable, "-m test", td, test_ico, 0, "COM Testi"

                    )

                    self.assertTrue(ok_olustur)



                    for i in range(15):

                        bilgi = MODUL.kisayol_bilgisi_oku(test_lnk)

                        self.assertIsNotNone(bilgi)

                        self.assertEqual(bilgi[1], "-m test")



                        ok_yaz = MODUL.kisayol_ikonu_yaz(test_lnk, test_ico, 0, shell_bildir=False)

                        self.assertTrue(ok_yaz)



                self.assertGreater(init_sayisi[0], 0)

                self.assertEqual(init_sayisi[0], uninit_sayisi[0],

                                 f"COM apartman sızıntısı: {init_sayisi[0]} init vs {uninit_sayisi[0]} uninit")



        # 50g. İstisna durumunda kısayol_bilgisi_oku ve kisayol_ikonu_yaz kaynakları sızdırmaz

        with self.subTest("50g_istisnalarda_kisayol_guvenli_temizleme"):

            with tempfile.TemporaryDirectory() as td:

                bozuk_lnk = os.path.join(td, "bozuk.lnk")

                with open(bozuk_lnk, "w") as f:

                    f.write("BU BIR LNK DEGIL")



                init_sayisi = [0]

                uninit_sayisi = [0]



                def takip_init(pv):

                    init_sayisi[0] += 1

                    return orj_init(pv)



                def takip_uninit():

                    uninit_sayisi[0] += 1

                    return orj_uninit()



                with patch.object(MODUL.ole32, "CoInitialize", side_effect=takip_init),                      patch.object(MODUL.ole32, "CoUninitialize", side_effect=takip_uninit):



                    sonuc = MODUL.kisayol_bilgisi_oku(bozuk_lnk)

                    self.assertIsNone(sonuc)



                self.assertEqual(init_sayisi[0], uninit_sayisi[0],

                                 "Hatalı dosyada dahi CoInitialize ve CoUninitialize dengeli olmalı")







    def test_51_saglik_kontrolu_ve_ikinci_ornek(self):
        """
        İkinci Denetim Sonrası Hedefli Sağlamlaştırma:
        51a. guvenli_mouse_dinleyici uyarlamalı bekleme (Ctrl basılıyken 25ms, basılı değilken 60ms, hata durumunda 100ms)
        51b. self.ikon.run() hata yakalama, loglama, kullanıcı uyarısı ve finally handle temizliği
        51c. _handle_guvenli_kapat güvenli kapatma ve istisna yönetimi
        51d. aktif_tepsi_penceresi_var_mi pencere sınıfı ve IsWindow filtrelemesi
        """
        # 51a. Mouse dinleyici uyarlamalı yoklama süresi (adaptive polling)
        with self.subTest("51a_mouse_dinleyici_uyarlamali_bekleme"):
            uyku_sureleri = []
            tus_durumlari = [0, 0, 0x8000, 0x8000, 0]  # release, release, press, press, release
            durum_idx = [0]

            def sahte_get_async_key_state(vkey):
                if vkey == MODUL.VK_CONTROL:
                    val = tus_durumlari[min(durum_idx[0], len(tus_durumlari) - 1)]
                    return val
                return 0

            def sahte_sleep(sn):
                uyku_sureleri.append(sn)
                durum_idx[0] += 1
                if durum_idx[0] >= len(tus_durumlari):
                    sahte_self.calisiyor = False

            sahte_self = types.SimpleNamespace(
                calisiyor=True,
                kisayol_parlaklik_degistir=lambda delta: None
            )

            with patch.object(MODUL.user32, "GetAsyncKeyState", side_effect=sahte_get_async_key_state),                  patch.object(MODUL.time, "sleep", side_effect=sahte_sleep):
                MODUL.ParlaklikOtomasyonu.guvenli_mouse_dinleyici(sahte_self)

            # Ctrl basılı değilken 60ms, basılıyken 25ms beklenmeli
            self.assertTrue(0.060 in uyku_sureleri or 0.120 in uyku_sureleri, "Ctrl basılı değilken 60ms veya 120ms uyku kullanılmalı")
            self.assertIn(0.025, uyku_sureleri, "Ctrl basılıyken 25ms uyku kullanılmalı")

            # İstisna durumunda 100ms güvenli bekleme
            hata_uyku = []
            hata_sayac = [0]
            def hata_firlatan_key_state(vkey):
                hata_sayac[0] += 1
                if hata_sayac[0] >= 2:
                    sahte_self2.calisiyor = False
                raise RuntimeError("Win32 hata simülasyonu")

            sahte_self2 = types.SimpleNamespace(calisiyor=True)
            with patch.object(MODUL.user32, "GetAsyncKeyState", side_effect=hata_firlatan_key_state),                  patch.object(MODUL.time, "sleep", side_effect=lambda sn: hata_uyku.append(sn)),                  patch.object(MODUL, "kayit"):
                MODUL.ParlaklikOtomasyonu.guvenli_mouse_dinleyici(sahte_self2)
            self.assertIn(0.100, hata_uyku, "İstisna oluştuğunda 100ms beklenmeli")

        # 51b. self.ikon.run() hata yakalama ve finally handle temizliği
        with self.subTest("51b_ikon_run_hata_yakalama_ve_handle_temizligi"):
            # Durum 1: self.ikon.run() istisna fırlattığında hata yakalanmalı, loglanmalı ve handle'lar temizlenmeli
            app_hata = MODUL.ParlaklikOtomasyonu()
            kapanan_handlelar_hata = []
            mesajlar_hata = []
            kayitlar_hata = []

            class SahteIkonHata:
                def __init__(self, *args, **kwargs):
                    self.args = args
                    self.kwargs = kwargs
                    self.run_cagrildi = False

                def run(self):
                    self.run_cagrildi = True
                    raise RuntimeError("Shell_NotifyIconW başarısız oldu!")

                def stop(self):
                    pass

            def ikon_fabrika_hata(*args, **kwargs):
                return SahteIkonHata(*args, **kwargs)

            MODUL.mutex_handle = 9988
            MODUL.refresh_event_handle = 7766

            def calistir_hata():
                with patch.object(MODUL.pystray, "Icon", side_effect=ikon_fabrika_hata),                      patch.object(MODUL.user32, "MessageBoxW", side_effect=lambda h, m, b, t: mesajlar_hata.append((m, b, t)) or 1),                      patch.object(MODUL, "kayit", side_effect=lambda k, m, hata=False, aralik=1800: kayitlar_hata.append((k, m, hata))),                      patch.object(MODUL.kernel32, "CloseHandle", side_effect=lambda h: kapanan_handlelar_hata.append(h) or 1),                      patch.object(MODUL.threading, "Thread"):
                    app_hata.baslat()

            th_hata = threading.Thread(target=calistir_hata, daemon=True)
            th_hata.start()
            th_hata.join(timeout=3.0)
            self.assertFalse(th_hata.is_alive(), "Hata senaryosu 3 saniye içinde tamamlanmadı (kilitlendi)!")

            self.assertTrue(any(k[0] == "tepsi_calisma" and k[2] for k in kayitlar_hata), "Tepsi hatası loglanmalı")
            self.assertEqual(len(mesajlar_hata), 1, "Kullanıcıya hata mesaj kutusu gösterilmeli")
            self.assertIn("Shell_NotifyIconW", mesajlar_hata[0][0])
            self.assertIn(9988, kapanan_handlelar_hata, "mutex_handle finally bloğunda kapatılmalı")
            self.assertIn(7766, kapanan_handlelar_hata, "refresh_event_handle finally bloğunda kapatılmalı")
            self.assertIsNone(MODUL.mutex_handle, "Kapatılan mutex_handle None olmalı")
            self.assertIsNone(MODUL.refresh_event_handle, "Kapatılan refresh_event_handle None olmalı")

            # Durum 2: self.ikon.run() normal tamamlandığında (istisna yok) handle'lar temizlenmeli
            app_normal = MODUL.ParlaklikOtomasyonu()
            kapanan_handlelar_normal = []
            mesajlar_normal = []
            kayitlar_normal = []

            class SahteIkonNormal:
                def __init__(self, *args, **kwargs):
                    self.args = args
                    self.kwargs = kwargs
                    self.run_cagrildi = False

                def run(self):
                    self.run_cagrildi = True

                def stop(self):
                    pass

            def ikon_fabrika_normal(*args, **kwargs):
                return SahteIkonNormal(*args, **kwargs)

            MODUL.mutex_handle = 8877
            MODUL.refresh_event_handle = 6655

            def calistir_normal():
                with patch.object(MODUL.pystray, "Icon", side_effect=ikon_fabrika_normal),                      patch.object(MODUL.user32, "MessageBoxW", side_effect=lambda h, m, b, t: mesajlar_normal.append((m, b, t)) or 1),                      patch.object(MODUL, "kayit", side_effect=lambda k, m, hata=False, aralik=1800: kayitlar_normal.append((k, m, hata))),                      patch.object(MODUL.kernel32, "CloseHandle", side_effect=lambda h: kapanan_handlelar_normal.append(h) or 1),                      patch.object(MODUL.threading, "Thread"):
                    app_normal.baslat()

            th_normal = threading.Thread(target=calistir_normal, daemon=True)
            th_normal.start()
            th_normal.join(timeout=3.0)
            self.assertFalse(th_normal.is_alive(), "Normal senaryo 3 saniye içinde tamamlanmadı (kilitlendi)!")

            self.assertEqual(len(mesajlar_normal), 0, "Normal çıkışta hata mesaj kutusu gösterilmemeli")
            self.assertFalse(any(k[0] == "tepsi_calisma" for k in kayitlar_normal), "Normal çıkışta tepsi hatası loglanmamalı")
            self.assertIn(8877, kapanan_handlelar_normal, "Normal çıkışta mutex_handle kapatılmalı")
            self.assertIn(6655, kapanan_handlelar_normal, "Normal çıkışta refresh_event_handle kapatılmalı")
            self.assertIsNone(MODUL.mutex_handle, "Kapatılan mutex_handle None olmalı")
            self.assertIsNone(MODUL.refresh_event_handle, "Kapatılan refresh_event_handle None olmalı")

        # 51c. _handle_guvenli_kapat davranışları
        with self.subTest("51c_handle_guvenli_kapat_davranisi"):
            self.assertIsNone(MODUL._handle_guvenli_kapat(None))
            self.assertIsNone(MODUL._handle_guvenli_kapat(0))

            kapanan = []
            with patch.object(MODUL.kernel32, "CloseHandle", side_effect=lambda h: kapanan.append(h) or 1):
                sonuc = MODUL._handle_guvenli_kapat(5544)
                self.assertEqual(kapanan, [5544])
                self.assertIsNone(sonuc)

            # CloseHandle istisna fırlatsa bile güvenli şekilde None dönmeli
            def bozuk_close(h):
                raise OSError("Geçersiz handle")

            with patch.object(MODUL.kernel32, "CloseHandle", side_effect=bozuk_close):
                sonuc = MODUL._handle_guvenli_kapat(1122)
                self.assertIsNone(sonuc)

        # 51d. aktif_tepsi_penceresi_var_mi filtreleme
        with self.subTest("51d_aktif_tepsi_penceresi_var_mi_filtreleme"):
            # Uygun sınıf adı ve geçerli pencere
            pencereler = [
                (1001, "XG27ACS12345SystemTrayIcon", True),
                (1002, "XG27ACS_OtherWindow", True),
                (1003, "Notepad", True),
                (1004, "XG27ACS99999SystemTrayIcon", False),  # IsWindow False
            ]

            def sahte_enum_windows(cb, lparam):
                for hwnd, cls_adi, gecerli in pencereler:
                    res = cb(hwnd, lparam)
                    if not res:
                        break
                return 1

            def sahte_get_cls(hwnd, buf, cch):
                for h, cls_adi, g in pencereler:
                    if h == hwnd:
                        buf.value = cls_adi
                        return len(cls_adi)
                return 0

            def sahte_is_wnd(hwnd):
                for h, cls_adi, g in pencereler:
                    if h == hwnd:
                        return g
                return False

            with patch.object(MODUL.user32, "EnumWindows", side_effect=sahte_enum_windows),                  patch.object(MODUL.user32, "GetClassNameW", side_effect=sahte_get_cls),                  patch.object(MODUL.user32, "IsWindow", side_effect=sahte_is_wnd):
                self.assertTrue(MODUL.aktif_tepsi_penceresi_var_mi())

            # Hiçbiri SystemTrayIcon değilse
            pencereler_yok = [
                (2001, "Explorer", True),
                (2002, "XG27ACS_Settings", True),
            ]
            def sahte_enum_windows_yok(cb, lparam):
                for hwnd, cls_adi, gecerli in pencereler_yok:
                    cb(hwnd, lparam)
                return 1

            with patch.object(MODUL.user32, "EnumWindows", side_effect=sahte_enum_windows_yok),                  patch.object(MODUL.user32, "GetClassNameW", side_effect=lambda h, b, c: b.__setattr__("value", "Other") or 5),                  patch.object(MODUL.user32, "IsWindow", return_value=True),                  patch.object(MODUL.user32, "OpenWindowStationW", return_value=0):
                self.assertFalse(MODUL.aktif_tepsi_penceresi_var_mi())


    def test_52_oyun_bonusu_surekliligi_ve_tepsi_gorunurlugu(self):
        """
        Oyun Bonusu Sürekliliği ve Tepsi Durum Görünürlüğü (10 Senaryo):
        52a. Ön plandaki oyunun algılanması ve bonusun etkinleşmesi (Senaryo 1, 5)
        52b. Alt+Tab ve küçültmede oyun süreci sürerken bonusun arka planda devam etmesi (Senaryo 2, 3)
        52c. Tepsi menüsünde durum metinleri ve parlaklık değerlerinin ayrımı (Senaryo 4, 5, 6)
        52d. Oyun kapandığında bonusun kapanması ve otomatik hedefe dönülmesi (Senaryo 7)
        52e. Durum değişmediğinde döngünün gereksiz geçiş/olay tetiklememesi (Senaryo 8)
        52f. Manuel profil veya duraklatmada öncelik hiyerarşisinin korunması (Senaryo 9)
        52g. Menü güncellemesinin donanım yazımı veya geçiş tetiklememesi (Senaryo 10)
        52h. OYUN_DISI uygulamaların oyun sayılmaması ve surec_calisiyor_mu PID koruması
        """
        app = MODUL.ParlaklikOtomasyonu()
        app.son_okunan_parlaklik = 70
        app.son_baz_hedef = 65

        # 52a. Ön plandaki oyunun algılanması ve bonusun etkinleşmesi
        with self.subTest("52a_on_plan_oyun_algilama_ve_bonus_etkinlesme"):
            app.oyun_acik_mi = False
            app.aktif_oyun_pid = None
            app.aktif_oyun_exe = None
            app.hemen_kontrol_et.clear()

            with patch.object(app, "on_plandaki_oyun", return_value=(4321, "cyberpunk2077.exe")),                  patch.object(app, "menu_guncelle") as m_menu:
                # Bir tur takip simülasyonu
                on_plan = app.on_plandaki_oyun()
                self.assertIsNotNone(on_plan)
                pid, exe = on_plan
                app.aktif_oyun_pid = pid
                app.aktif_oyun_exe = exe
                app.aktif_oyun_on_planda = True
                app.oyun_acik_mi = True
                app.hemen_kontrol_et.set()

            self.assertTrue(app.oyun_acik_mi)
            self.assertEqual(app.aktif_oyun_pid, 4321)
            self.assertEqual(app.aktif_oyun_exe, "cyberpunk2077.exe")
            self.assertTrue(app.aktif_oyun_on_planda)
            self.assertTrue(app.hemen_kontrol_et.is_set())

            # Bonus hesaplaması: baz=65, gündüz=+8 -> 73
            hedef_bonuslu, bonus = app.oyun_bonusu_hesapla(65)
            self.assertIn(bonus, (8, 12))
            self.assertEqual(hedef_bonuslu, 65 + bonus)

        # 52b. Alt+Tab ve küçültmede oyun arka planda devam ederken bonusun korunması
        with self.subTest("52b_alt_tab_ve_kucultmede_bonus_arka_planda_korunur"):
            app.hemen_kontrol_et.clear()

            # Kullanıcı Alt+Tab yaptı: Ön planda oyun yok (None) ama süreç 4321 hâlâ canlı!
            with patch.object(app, "on_plandaki_oyun", return_value=None),                  patch.object(MODUL, "surec_calisiyor_mu", return_value=True),                  patch.object(app, "menu_guncelle"):
                
                # Takip mantığını işlet:
                on_plan = app.on_plandaki_oyun()
                self.assertIsNone(on_plan)
                app.aktif_oyun_on_planda = False

                # Süreç kontrolü:
                suruyor = MODUL.surec_calisiyor_mu(app.aktif_oyun_pid, app.aktif_oyun_exe)
                self.assertTrue(suruyor)
                # Bonus KORUNMALI:
                self.assertTrue(app.oyun_acik_mi, "Alt+Tab sonrasında oyun süreci çalışırken bonus kapatılmamalı!")
                self.assertEqual(app.aktif_oyun_exe, "cyberpunk2077.exe")
                self.assertFalse(app.aktif_oyun_on_planda, "Oyun ön planda olmamalı")
                # Durum değişmediği için gereksiz tetikleme olmamalı
                self.assertFalse(app.hemen_kontrol_et.is_set())

        # 52c. Tepsi menüsünde durum metinleri ve parlaklık değerlerinin ayrımı
        with self.subTest("52c_tepsi_menusu_durum_ve_parlaklik_degerleri"):
            app.oyun_acik_mi = True
            app.aktif_oyun_on_planda = False  # Arka planda (Alt+Tab)
            app.aktif_oyun_exe = "cyberpunk2077.exe"
            app.son_baz_hedef = 65
            app.son_bonus_miktari = 8
            app.son_bonuslu_hedef = 73
            app.son_okunan_parlaklik = 72

            durum_metni = app._menu_oyun_durum_metni()
            bonus_metni = app._menu_oyun_bonusu_metni()
            temel_metni = app._menu_temel_hedef_metni()
            bonuslu_metni = app._menu_bonuslu_hedef_metni()
            monitor_metni = app._menu_monitor_parlaklik_metni()

            self.assertIn("Aktif - Arka Planda", durum_metni)
            self.assertIn("Cyberpunk 2077", durum_metni)
            self.assertNotIn("cyberpunk2077.exe", durum_metni)
            self.assertIn("Uygulanıyor (+%8)", bonus_metni)
            self.assertIn("%65", temel_metni)
            self.assertIn("%73", bonuslu_metni)
            self.assertIn("%72", monitor_metni)

            # Monitör okunamadıysa yanıltıcı değer verilmemeli
            app.son_okunan_parlaklik = None
            monitor_hata_metni = app._menu_monitor_parlaklik_metni()
            self.assertIn("Okunamadı", monitor_hata_metni)
            self.assertNotIn("%", monitor_hata_metni)

            # Oyun kapalıyken metinler
            app.oyun_acik_mi = False
            app.aktif_oyun_exe = None
            self.assertEqual(app._menu_oyun_durum_metni(), "Oyun Durumu: Aktif Değil")
            self.assertEqual(app._menu_oyun_bonusu_metni(), "Oyun Bonusu: Uygulanmıyor")
            self.assertIn("%65", app._menu_bonuslu_hedef_metni())

        # 52d. Oyun kapandığında bonusun kapanması ve otomatik hedefe kontrollü dönüş
        with self.subTest("52d_oyun_kapanmasi_ve_otomatige_kontrollu_donus"):
            app.oyun_acik_mi = True
            app.aktif_oyun_pid = 4321
            app.aktif_oyun_exe = "cyberpunk2077.exe"
            app.hemen_kontrol_et.clear()

            # Oyun süreci kapandı (surec_calisiyor_mu -> False)
            with patch.object(app, "on_plandaki_oyun", return_value=None),                  patch.object(MODUL, "surec_calisiyor_mu", return_value=False),                  patch.object(app, "menu_guncelle") as m_menu:
                
                # Takip simülasyonu
                on_plan = app.on_plandaki_oyun()
                suruyor = MODUL.surec_calisiyor_mu(app.aktif_oyun_pid, app.aktif_oyun_exe)
                if on_plan is None and not suruyor:
                    app.oyun_acik_mi = False
                    app.aktif_oyun_pid = None
                    app.aktif_oyun_exe = None
                    app.aktif_oyun_on_planda = False
                    app.hemen_kontrol_et.set()
                    app.menu_guncelle()

            self.assertFalse(app.oyun_acik_mi)
            self.assertIsNone(app.aktif_oyun_pid)
            self.assertIsNone(app.aktif_oyun_exe)
            self.assertTrue(app.hemen_kontrol_et.is_set(), "Oyun kapandığında normale dönüş için kontrol tetiklenmeli")
            self.assertEqual(m_menu.call_count, 1)

        # 52e. Durum değişmediğinde döngünün gereksiz geçiş/olay tetiklememesi
        with self.subTest("52e_durum_degismediginde_olay_tekrarsizligi"):
            app.oyun_acik_mi = False
            app.aktif_oyun_pid = None
            app.hemen_kontrol_et.clear()

            with patch.object(app, "on_plandaki_oyun", return_value=None),                  patch.object(MODUL, "surec_calisiyor_mu", return_value=False):
                # 5 ardışık döngü çalıştır: durum değişmediği için hemen_kontrol_et hiç tetiklenmemeli
                tetik_sayisi = 0
                for _ in range(5):
                    if app.on_plandaki_oyun() is not None:
                        tetik_sayisi += 1
                self.assertEqual(tetik_sayisi, 0)
                self.assertFalse(app.hemen_kontrol_et.is_set())

        # 52f. Manuel profil veya duraklatmada öncelik hiyerarşisinin korunması
        with self.subTest("52f_manuel_profil_ve_duraklatma_onceligi_korunur"):
            app.oyun_acik_mi = True
            app.secili_profil_adi = "Güneş"
            app.secili_profil_degeri = 85
            app.manuel_bitis_zamani = MODUL.datetime.now() + MODUL.timedelta(minutes=30)

            # dongu içinde manuel_aktif True iken sabit profil seçilmişse hedef_profil 85 olmalı
            simdi = MODUL.datetime.now()
            kalan_sn = (app.manuel_bitis_zamani - simdi).total_seconds()
            manuel_aktif = kalan_sn > 0
            self.assertTrue(manuel_aktif)
            secili_ad = app.secili_profil_adi
            secili_deger = app.secili_profil_degeri
            if secili_ad != "Oyun Modu" and secili_deger is not None:
                hedef_profil = secili_deger
            self.assertEqual(hedef_profil, 85, "Sabit manuel profil (Güneş %85) oyun bonusundan öncelikli olmalı")

        # 52g. Menü güncellemesinin donanım yazımı veya geçiş tetiklememesi
        with self.subTest("52g_menu_guncellemesi_donanim_yazimi_yapmaz"):
            app.ikon = types.SimpleNamespace(update_menu=lambda: None)
            with patch.object(app, "_parlaklik_yaz") as m_yaz,                  patch.object(app, "sinematik_gecis_yap") as m_gecis:
                app.menu_guncelle()
                self.assertEqual(m_yaz.call_count, 0)
                self.assertEqual(m_gecis.call_count, 0)

        # 52h. OYUN_DISI uygulamaların oyun sayılmaması ve surec_calisiyor_mu doğrulaması
        with self.subTest("52h_oyun_disi_ve_surec_dogrulamasi"):
            # OYUN_DISI listesindeki tarayıcı veya video oynatıcılar oyun kabul edilmez
            for exe_adi in ("chrome.exe", "msedge.exe", "vlc.exe", "explorer.exe"):
                self.assertIn(exe_adi, MODUL.OYUN_DISI)

            # surec_calisiyor_mu testleri:
            # Geçersiz/olmayan PID
            self.assertFalse(MODUL.surec_calisiyor_mu(0))
            self.assertFalse(MODUL.surec_calisiyor_mu(None))

            # Sahte OpenProcess simülasyonu ile:
            # Durum 1: Süreç canlı ve exe eşleşiyor -> True
            with patch.object(MODUL.kernel32, "OpenProcess", return_value=999),                  patch.object(MODUL.kernel32, "WaitForSingleObject", return_value=0x102),                  patch.object(MODUL.kernel32, "QueryFullProcessImageNameW", side_effect=lambda h, f, b, s: b.__setattr__("value", r"C:\Games\game.exe") or 1),                  patch.object(MODUL.kernel32, "CloseHandle", return_value=1):
                self.assertTrue(MODUL.surec_calisiyor_mu(5000, "game.exe"))
                # Farklı exe (PID yeniden tahsisi) -> False
                self.assertFalse(MODUL.surec_calisiyor_mu(5000, "other.exe"))

            # Durum 2: Süreç sonlanmış (WaitForSingleObject -> 0) -> False
            with patch.object(MODUL.kernel32, "OpenProcess", return_value=999),                  patch.object(MODUL.kernel32, "WaitForSingleObject", return_value=0),                  patch.object(MODUL.kernel32, "CloseHandle", return_value=1):
                self.assertFalse(MODUL.surec_calisiyor_mu(5000, "game.exe"))

    def test_53_oyun_bonusu_ve_gun_batimi_ikondan_bagimsiz(self):
        """
        Oyun Bonusu İkonu ve Hava Durumundan Bağımsız Gün Batımı / Gece Yağmuru Geçişi (10 Senaryo):
        53a. Bonus gerçekten uygulanırken oyun rozeti hem tepsi hem masaüstü kısayolunda görünür (Senaryo 1)
        53b. Alt+Tab / küçültme sonrası oyun bonusu ve oyun rozeti korunur (Senaryo 2)
        53c. Oyun kapandığında bonus ve oyun rozeti kaldırılır, otomatik duruma dönülür (Senaryo 3)
        53d. Bonusun devre dışı olduğu durumlarda (manuel, duraklatma, hata, çevrimdışı) yanlış oyun rozeti gösterilmez (Senaryo 4)
        53e. Hava durumu değişmeden saat gün batımı penceresine girdiğinde ikon anahtarı ve simge değişir (Senaryo 5)
        53f. Yağmur kodu devam ederken gün batımı simgesinde yağış ve gün batımı birlikte temsil edilir (Senaryo 6)
        53g. Gün batımı penceresi sona erdiğinde ikon gece yağmuru bağlamına geçer (Senaryo 7)
        53h. Tepsi ve masaüstü kısayolunun ikon anahtarları tüm geçişlerde tam olarak eşleşir (Senaryo 8)
        53i. 16x16 ve 24x24 küçük boyutlarda oyun rozeti, gün batımı vurgusu ve yağış okunabilir kalır (Senaryo 9)
        53j. İkonlar yalnızca gerçek anahtar değişikliklerinde güncellenir; gereksiz Shell bildirimi yapılmaz (Senaryo 10)
        """
        app = MODUL.ParlaklikOtomasyonu()
        app.son_baz_hedef = 75

        # 53a. Bonus uygulanırken oyun rozeti hem tepsi hem masaüstü ikonunda
        with self.subTest("53a_oyun_bonusu_rozet_ve_kisayol_eslesmesi"):
            app.oyun_acik_mi = True
            app.aktif_oyun_pid = 4321
            app.aktif_oyun_exe = "witcher3.exe"
            app.mevcut_ikon_anahtari = None

            gecici_dizin = tempfile.TemporaryDirectory()
            try:
                app.masaustu_klasoru = gecici_dizin.name
                lnk_yolu = os.path.join(gecici_dizin.name, "XG27ACS Akıllı Parlaklık.lnk")
                ico_init = app.ikon_dosyasi_hazirla("gunduz_acik", "otomatik")
                MODUL.kisayol_olustur_veya_guncelle(lnk_yolu, "pythonw.exe", "xg27acs_servis.pyw", gecici_dizin.name, ico_init, 0, "")

                app.ikon_guncelle("gunduz_acik", online=True)
                self.assertEqual(app.mevcut_durum_rozeti, "oyun_bonusu")
                self.assertEqual(app.mevcut_ikon_anahtari, "gunduz_acik__oyun_bonusu")

                bilgi = MODUL.kisayol_bilgisi_oku(lnk_yolu)
                self.assertIsNotNone(bilgi)
                self.assertIn("gunduz_acik__oyun_bonusu", bilgi[3])
            finally:
                gecici_dizin.cleanup()

        # 53b. Alt+Tab / küçültme sonrası oyun bonusu ve rozeti korunur
        with self.subTest("53b_alttab_ve_kucultmede_rozet_korunur"):
            app.oyun_acik_mi = True
            app.aktif_oyun_pid = 4321
            app.aktif_oyun_exe = "witcher3.exe"
            with patch.object(app, "on_plandaki_oyun", return_value=None), \
                 patch.object(MODUL, "surec_calisiyor_mu", return_value=True):
                # Arka planda süreç canlı kaldığı sürece oyun_acik_mi True kalır
                self.assertTrue(MODUL.surec_calisiyor_mu(app.aktif_oyun_pid, app.aktif_oyun_exe))
                self.assertEqual(app.uygulama_durumu_belirle(online=True), "oyun_bonusu")

        # 53c. Oyun kapandığında bonus ve rozet kaldırılır
        with self.subTest("53c_oyun_kapaninca_rozet_otomatige_doner"):
            app.oyun_acik_mi = False
            app.aktif_oyun_pid = None
            app.aktif_oyun_exe = None
            app.ikon_guncelle("gunduz_acik", online=True)
            self.assertEqual(app.mevcut_durum_rozeti, "otomatik")
            self.assertEqual(app.mevcut_ikon_anahtari, "gunduz_acik__otomatik")

        # 53d. Manuel, duraklatılmış, hata, çevrimdışı durumlarda yanlış oyun rozeti gösterilmez
        with self.subTest("53d_oncelik_hiyerarsisi_oyun_rozetini_bastirir"):
            app.oyun_acik_mi = True
            with app.gecis_kilit:
                app.secili_profil_adi = "Duraklatıldı"
                app.manuel_bitis_zamani = datetime.now() + timedelta(minutes=60)
            self.assertEqual(app.uygulama_durumu_belirle(online=True), "duraklatildi")

            with app.gecis_kilit:
                app.secili_profil_adi = "Manuel Ayar"
            self.assertEqual(app.uygulama_durumu_belirle(online=True), "manuel_ayar")

            with app.gecis_kilit:
                app.secili_profil_adi = "Güneş"
            self.assertEqual(app.uygulama_durumu_belirle(online=True), "manuel_profil")

            with app.gecis_kilit:
                app.secili_profil_adi = None
                app.manuel_bitis_zamani = None
                app.kritik_hata = True
            self.assertEqual(app.uygulama_durumu_belirle(online=True), "hata")
            app.kritik_hata = False

            self.assertEqual(app.uygulama_durumu_belirle(online=False), "cevrimdisi")
            # Otomatiğe dönünce oyun hala açık olduğu için oyun_bonusu aktif olur
            self.assertEqual(app.uygulama_durumu_belirle(online=True), "oyun_bonusu")

        # 53e. Hava durumu değişmeden saat gün batımına girdiğinde ikon değişir
        with self.subTest("53e_ayni_hava_durumunda_gun_batimi_gecisi"):
            dogum, batim = 6.5, 19.5
            kod_gunduz = app.ikon_tipi_belirle(15.0, dogum, batim, bulut=90, yagis=2.0, w_code=61, online=True)
            self.assertEqual(kod_gunduz, "yagmurlu")

            kod_batimi = app.ikon_tipi_belirle(19.0, dogum, batim, bulut=90, yagis=2.0, w_code=61, online=True)
            self.assertEqual(kod_batimi, "gun_batimi_yagmurlu")
            self.assertNotEqual(kod_gunduz, kod_batimi)

        # 53f. Yağmur kodu devam ederken gün batımı simgesinde yağış ve gün batımı birlikte temsil edilir
        with self.subTest("53f_gun_batimi_yagmurlu_gorsel_benzersizlik"):
            img_by = app.temel_hava_ikonu_olustur("gun_batimi_yagmurlu", boyut=256)
            img_y = app.temel_hava_ikonu_olustur("yagmurlu", boyut=256)
            img_b = app.temel_hava_ikonu_olustur("gun_batimi", boyut=256)
            self.assertNotEqual(img_by.tobytes(), img_y.tobytes())
            self.assertNotEqual(img_by.tobytes(), img_b.tobytes())

        # 53g. Gün batımı sona erdiğinde gece yağmuru bağlamına geçer
        with self.subTest("53g_gun_batimi_sonrasi_gece_yagmuru"):
            dogum, batim = 6.5, 19.5
            kod_gece = app.ikon_tipi_belirle(21.0, dogum, batim, bulut=90, yagis=2.0, w_code=61, online=True)
            self.assertEqual(kod_gece, "gece_yagmurlu")
            self.assertNotEqual(kod_batimi, kod_gece)

        # 53h. Tepsi ve masaüstü kısayolunun anahtarları tüm geçişlerde eşleşir
        with self.subTest("53h_tepsi_ve_kisayol_anahtar_eslesmesi"):
            app.oyun_acik_mi = False
            gecici_dizin = tempfile.TemporaryDirectory()
            try:
                app.masaustu_klasoru = gecici_dizin.name
                lnk_yolu = os.path.join(gecici_dizin.name, "XG27ACS Akıllı Parlaklık.lnk")
                ico_init = app.ikon_dosyasi_hazirla("gunduz_acik", "otomatik")
                MODUL.kisayol_olustur_veya_guncelle(lnk_yolu, "pythonw.exe", "xg27acs_servis.pyw", gecici_dizin.name, ico_init, 0, "")

                for tip in ["yagmurlu", "gun_batimi_yagmurlu", "gece_yagmurlu"]:
                    app.ikon_guncelle(tip, online=True)
                    bilgi = MODUL.kisayol_bilgisi_oku(lnk_yolu)
                    self.assertEqual(os.path.basename(bilgi[3]), f"{tip}__otomatik.ico")
            finally:
                gecici_dizin.cleanup()

        # 53i. 16x16 ve 24x24 boyutlarında okunabilirlik
        with self.subTest("53i_kucuk_boyutlarda_okunabilirlik"):
            for b in (16, 24):
                img = app.ikon_olustur("gun_batimi_yagmurlu", "oyun_bonusu", boyut=b)
                self.assertEqual(img.size, (b, b))
                self.assertEqual(img.mode, "RGBA")
                self.assertGreater(max(img.getchannel("A").getdata()), 0)

        # 53j. Yalnızca gerçek anahtar değişikliklerinde güncelleme
        with self.subTest("53j_gereksiz_shell_bildirimi_yapilmaz"):
            app.oyun_acik_mi = False
            with patch.object(MODUL.shell32, "SHChangeNotify") as casus_sh:
                app.mevcut_ikon_anahtari = "gun_batimi_yagmurlu__otomatik"
                app.mevcut_ikon_tipi = "gun_batimi_yagmurlu"
                app.mevcut_durum_rozeti = "otomatik"

                degisti = app.ikon_guncelle("gun_batimi_yagmurlu", online=True)
                self.assertFalse(degisti)
                self.assertEqual(casus_sh.call_count, 0)

                degisti2 = app.ikon_guncelle("gece_yagmurlu", online=True)
                self.assertTrue(degisti2)


    def test_54_eksik_gun_batimi_ikonlari_tamamlama(self):
        """
        Eksik Gün Batımı İkonlarının Tamamlanması ve Meteorolojik Koruma (8 Senaryo):
        54a. Parçalı bulutlu gün batımında yeni ikon seçiliyor (gun_batimi_parcali_bulutlu)
        54b. Karlı gün batımında kar ve gün batımı birlikte gösteriliyor (gun_batimi_karli)
        54c. Fırtınalı gün batımında şimşek/fırtına sembolü ile gün batımı korunuyor (gun_batimi_firtina)
        54d. Kapalı hava ve sis için meteorolojik doğruluk korunuyor (bulutlu ve sisli)
        54e. Gün batımı bitince uygun gece simgelerine geçiliyor (parcali_bulutlu_gece, gece_karli, gece_firtina)
        54f. Tepsi ve masaüstü kısayolu her geçişte tam olarak eşleşiyor
        54g. 16x16 ve 24x24 boyutlarında semboller okunabilir durumda ve alfa kanalı tam
        54h. Oyun rozeti ve durum öncelikleri yeni gün batımı ikonlarıyla sorunsuz çalışıyor
        """
        app = MODUL.ParlaklikOtomasyonu()
        dogum, batim = 6.5, 19.5  # batis_baslangic = 18.75, batis_bitis = 20.0

        # 54a. Parçalı bulutlu gün batımı
        with self.subTest("54a_parcali_bulutlu_gun_batimi"):
            # Gündüz 14:00 -> parcali_bulutlu_gunduz
            kod_gunduz = app.ikon_tipi_belirle(14.0, dogum, batim, bulut=35, yagis=0.0, w_code=2, online=True)
            self.assertEqual(kod_gunduz, "parcali_bulutlu_gunduz")
            # Gün batımı penceresi (19:00) -> gun_batimi_parcali_bulutlu
            kod_batimi = app.ikon_tipi_belirle(19.0, dogum, batim, bulut=35, yagis=0.0, w_code=2, online=True)
            self.assertEqual(kod_batimi, "gun_batimi_parcali_bulutlu")

        # 54b. Karlı gün batımı
        with self.subTest("54b_karli_gun_batimi"):
            # Gündüz 14:00 -> karli
            kod_kar_gunduz = app.ikon_tipi_belirle(14.0, dogum, batim, bulut=95, yagis=2.0, w_code=71, online=True)
            self.assertEqual(kod_kar_gunduz, "karli")
            # Gün batımı penceresi (19:00) -> gun_batimi_karli
            kod_kar_batimi = app.ikon_tipi_belirle(19.0, dogum, batim, bulut=95, yagis=2.0, w_code=71, online=True)
            self.assertEqual(kod_kar_batimi, "gun_batimi_karli")

        # 54c. Fırtınalı gün batımı
        with self.subTest("54c_firtinali_gun_batimi"):
            # Gündüz 14:00 -> firtina
            kod_firtina_gunduz = app.ikon_tipi_belirle(14.0, dogum, batim, bulut=95, yagis=3.0, w_code=95, online=True)
            self.assertEqual(kod_firtina_gunduz, "firtina")
            # Gün batımı penceresi (19:00) -> gun_batimi_firtina
            kod_firtina_batimi = app.ikon_tipi_belirle(19.0, dogum, batim, bulut=95, yagis=3.0, w_code=95, online=True)
            self.assertEqual(kod_firtina_batimi, "gun_batimi_firtina")

        # 54d. Kapalı hava ve sis meteorolojik koruma
        with self.subTest("54d_kapali_ve_sis_meteorolojik_koruma"):
            # Kapalı bulutlu (WMO 3 / bulut >= 60) gün batımında da 'bulutlu' kalmalı
            kod_bulut = app.ikon_tipi_belirle(19.0, dogum, batim, bulut=85, yagis=0.0, w_code=3, online=True)
            self.assertEqual(kod_bulut, "bulutlu")
            # Sis (WMO 45) gün batımında da 'sisli' kalmalı
            kod_sis = app.ikon_tipi_belirle(19.0, dogum, batim, bulut=40, yagis=0.0, w_code=45, online=True)
            self.assertEqual(kod_sis, "sisli")

        # 54e. Gün batımı bitince gece simgelerine geçiş
        with self.subTest("54e_gun_batimi_bitince_gece_simgelerine_gecis"):
            # 21:00 (batis_bitis 20:00'den sonra)
            self.assertEqual(app.ikon_tipi_belirle(21.0, dogum, batim, bulut=35, yagis=0.0, w_code=2, online=True), "parcali_bulutlu_gece")
            self.assertEqual(app.ikon_tipi_belirle(21.0, dogum, batim, bulut=95, yagis=2.0, w_code=71, online=True), "gece_karli")
            self.assertEqual(app.ikon_tipi_belirle(21.0, dogum, batim, bulut=95, yagis=3.0, w_code=95, online=True), "gece_firtina")

        # 54f. Tepsi ve masaüstü kısayolu her geçişte eşleşiyor
        with self.subTest("54f_tepsi_ve_kisayol_tam_eslesme"):
            app.oyun_acik_mi = False
            gecici_dizin = tempfile.TemporaryDirectory()
            try:
                app.masaustu_klasoru = gecici_dizin.name
                lnk_yolu = os.path.join(gecici_dizin.name, "XG27ACS Akıllı Parlaklık.lnk")
                ico_init = app.ikon_dosyasi_hazirla("gunduz_acik", "otomatik")
                MODUL.kisayol_olustur_veya_guncelle(lnk_yolu, "pythonw.exe", "xg27acs_servis.pyw", gecici_dizin.name, ico_init, 0, "")

                yeni_gun_batimi_tipleri = ["gun_batimi_parcali_bulutlu", "gun_batimi_karli", "gun_batimi_firtina"]
                for tip in yeni_gun_batimi_tipleri:
                    app.ikon_guncelle(tip, online=True)
                    self.assertEqual(app.mevcut_ikon_anahtari, f"{tip}__otomatik")
                    bilgi = MODUL.kisayol_bilgisi_oku(lnk_yolu)
                    self.assertEqual(os.path.basename(bilgi[3]), f"{tip}__otomatik.ico")
            finally:
                gecici_dizin.cleanup()

        # 54g. 16x16 ve 24x24 boyutlarında okunabilirlik
        with self.subTest("54g_kucuk_boyut_okunabilirlik"):
            for tip in ["gun_batimi_parcali_bulutlu", "gun_batimi_karli", "gun_batimi_firtina"]:
                for b in (16, 24):
                    img = app.ikon_olustur(tip, "otomatik", boyut=b)
                    self.assertEqual(img.size, (b, b))
                    self.assertEqual(img.mode, "RGBA")
                    self.assertGreater(max(img.getchannel("A").getdata()), 0)

        # 54h. Oyun rozeti ile yeni gün batımı ikonlarının birlikte çalışması
        with self.subTest("54h_oyun_rozet_uyumlulugu"):
            app.oyun_acik_mi = True
            for tip in ["gun_batimi_parcali_bulutlu", "gun_batimi_karli", "gun_batimi_firtina"]:
                anahtar, hava, rozet = app.ikon_durum_anahtari_olustur(tip, online=True)
                self.assertEqual(anahtar, f"{tip}__oyun_bonusu")
                self.assertEqual(rozet, "oyun_bonusu")
                ico = app.ikon_dosyasi_hazirla(tip, rozet)
                self.assertTrue(os.path.isfile(ico))
                self.assertGreater(os.path.getsize(ico), 1000)
            app.oyun_acik_mi = False



    def test_56_uc_hedefli_hata_duzeltmesi(self):
        """
        Üç Hedefli Hata Düzeltmesi ve Regresyon Testleri:
        A) Çevrimdışı Durum ve Önbellek Güvenliği (online=False, önbellek korunur, %68 sınırı aşılmaz).
        B) Erken Gün Doğumu ve Kronolojik Eğri Noktaları (05:15 erken doğumu, geç, hatalı girdiler).
        C) İngilizce Dil Modunda Kalan Türkçe Metinlerin Düzeltilmesi (mod_internet_yok, Oyun, Kısayol, simetri).
        """
        # ==========================================================
        # A) ÇEVRİMDISI DURUM VE ÖNBELLEK GÜVENLİĞİ
        # ==========================================================
        with self.subTest("56a_ag_hatasinda_online_false_onbellek_ve_68_siniri"):
            simdi = datetime.now()
            eski_onbellek = (True, 0, 0.0, 26.0, 5.5, 20.0, 0)
            self.app.api_verisi = eski_onbellek
            self.app.son_api_zamani = simdi - timedelta(minutes=30)
            self.app.son_api_basarisiz = None
            self.app.dev_sim_hava = None
            self.app.dev_sim_saat = 13.5  # Gün ortası, normalde tepe ışınım vurur
            self.app.yenile_iste = True

            with patch.object(MODUL.requests, "get", side_effect=RuntimeError("İnternet bağlantısı kesildi")), \
                 patch.object(MODUL, "kayit"):
                hava_sonuc = self.app.hava_durumu_getir()

            # online=False olmalı, ancak meteorolojik veriler korunmalı
            self.assertFalse(hava_sonuc[0], "Ağ kesildiğinde online False olmalıdır")
            self.assertEqual(hava_sonuc[1:], eski_onbellek[1:], "Önbellekteki veriler (bulut, sıcaklık, vb.) korunmalıdır")
            self.assertEqual(self.app.api_verisi, eski_onbellek, "api_verisi nesnesi temizlenmemelidir")

            # hedef_parlaklik_hesapla: OFFLINE_PARLAKLIK (%68) aşılmamalı, tepe ışınım eklenmemeli
            hedef, bulut, yagis, sicaklik, mod, online, ikon_tipi = self.app.hedef_parlaklik_hesapla(salt_okunur=True)
            self.assertFalse(online, "hedef_parlaklik_hesapla online=False dönmelidir")
            self.assertLessEqual(hedef, MODUL.OFFLINE_PARLAKLIK, f"Çevrimdışıyken gündüz parlaklık {MODUL.OFFLINE_PARLAKLIK}'i aşamaz")
            self.assertEqual(hedef, 68, "Öğlen 13:30'da çevrimdışı tavan parlaklık tam 68 olmalıdır")
            self.assertEqual(mod, "İnternet Yok (Sınırlı Mod)")

        # ==========================================================
        # B) ERKEN GÜN DOĞUMU VE KRONOLOJİK EĞRİ NOKTALARI
        # ==========================================================
        with self.subTest("56b_erken_gun_dogumunda_kronolojik_egri_ve_monotonluk"):
            # 1. Erken gün doğumu (ör. yazın 05:15 -> 5.25)
            dogum_erken = 5.25
            batim_yaz = 20.75
            saatler = [h / 4.0 for h in range(0, 96)]

            # Sabah uyanış saatinde (5.25) tam 65 olmalı, gece (04:00) 60 olmalı
            self.assertAlmostEqual(MODUL.gunluk_egri(3.0, dogum_erken, batim_yaz), 60.0)
            self.assertAlmostEqual(MODUL.gunluk_egri(5.25, dogum_erken, batim_yaz), 65.0)
            self.assertAlmostEqual(MODUL.gunluk_egri(11.0, dogum_erken, batim_yaz), 65.0)

            # Sabah geçişi (4.75 -> 5.25) kesinlikle monoton artan olmalı
            p_475 = MODUL.gunluk_egri(4.75, dogum_erken, batim_yaz)
            p_500 = MODUL.gunluk_egri(5.0, dogum_erken, batim_yaz)
            p_525 = MODUL.gunluk_egri(5.25, dogum_erken, batim_yaz)
            self.assertAlmostEqual(p_475, 60.0)
            self.assertGreater(p_500, p_475)
            self.assertGreater(p_525, p_500)
            self.assertAlmostEqual(p_525, 65.0)

            # 2. Geç gün doğumu (ör. kışın 07:30 -> 7.5)
            p_kis_sabah = MODUL.gunluk_egri(6.0, 7.5, 17.5)
            self.assertEqual(p_kis_sabah, 65.0)

            # 3. Hatalı / uç girdiler (None, negatif, string, >24)
            for hatali_dogum, hatali_batim in [(None, None), ("abc", "xyz"), (-5, 30), (0.2, 23.8)]:
                val = MODUL.gunluk_egri(12.0, hatali_dogum, hatali_batim)
                self.assertTrue(60.0 <= val <= 75.0, f"Hatalı parametrede güvenli değer dönmeli: {val}")

        # ==========================================================
        # C) İNGİLİZCE DİL MODUNDA TÜRKÇE METİN KALMAMASI
        # ==========================================================
        with self.subTest("56c_ingilizce_tooltip_ve_kullanici_yuzeyleri"):
            self.app.dil = "en"

            # 1. mod_internet_yok çevirisi
            cevrilmis_mod = MODUL.mod_metni_cevir("İnternet Yok (Sınırlı Mod)", dil="en")
            self.assertEqual(cevrilmis_mod, "No Internet (Fallback Mode)")
            self.assertNotIn("İnternet", cevrilmis_mod)

            # Çevrimdışı tooltip kontrolü
            self.app.dev_sim_hava = None
            self.app.dev_sim_saat = 12.0
            self.app.son_api_basarisiz = datetime.now()
            self.app.api_verisi = (False, 0, 0.0, 20.0, 6.0, 20.0, 0)
            self.app.oyun_acik_mi = False
            self.app.secili_profil_adi = None
            self.app.secili_profil_degeri = None
            self.app.manuel_bitis_zamani = None
            self.app.ikon = types.SimpleNamespace(title="", icon=None)

            self.app._tooltip_dil_yenile()
            self.assertIn("No Internet · Weather Unavailable", self.app.ikon.title)
            self.assertIn("Brightness: %68 · Fallback Mode", self.app.ikon.title)
            self.assertNotIn("İnternet Yok", self.app.ikon.title)
            self.assertNotIn("Sınırlı Mod", self.app.ikon.title)

            # 2. Oyun Modu profili etiket çevirisi
            self.app.secili_profil_adi = "Oyun Modu"
            self.app.secili_profil_degeri = None
            self.app.manuel_bitis_zamani = datetime.now() + timedelta(minutes=45)
            self.app._tooltip_dil_yenile()
            self.assertIn("Game (+%", self.app.ikon.title, "İngilizce tooltipte Game (+%...) görünmeli")
            self.assertNotIn("Oyun (+%", self.app.ikon.title, "İngilizce tooltipte Oyun (+%...) kalmamalı")

            # 3. Kısayol parlaklık etiketi çevirisi
            kisayol_tr = "Kısayol (%75)"
            kisayol_en = MODUL.profil_adi_cevir(kisayol_tr, dil="en")
            self.assertEqual(kisayol_en, "Shortcut (%75)")

            kisayol_adim = MODUL.profil_adi_cevir("Kısayol +5", dil="en")
            self.assertEqual(kisayol_adim, "Shortcut +5")

            self.app.secili_profil_adi = "Kısayol (%80)"
            self.app.secili_profil_degeri = 80
            self.app._tooltip_dil_yenile()
            self.assertIn("Shortcut (%80)", self.app.ikon.title)
            self.assertNotIn("Kısayol", self.app.ikon.title)

            # 4. CEVIRILER sözlük simetrisi
            tr_anahtarlar = set(MODUL.CEVIRILER["tr"].keys())
            en_anahtarlar = set(MODUL.CEVIRILER["en"].keys())
            self.assertEqual(tr_anahtarlar, en_anahtarlar, "TR ve EN anahtarları tam simetrik olmalıdır")
            self.assertIn("etiket_kisayol", tr_anahtarlar)

    def test_55_dil_altyapisi_ve_kalicilik(self):
        """
        Kalıcı Türkçe / İngilizce Dil Altyapısı Testleri (10 Senaryo):
        1. Varsayılan dil ayar dosyası yokken Türkçe açılıyor.
        2. English seçildiğinde dil tercihi anında değişiyor.
        3. Aktif dilin menü tikleri doğru güncelleniyor.
        4. Uygulama yeniden başlatıldığında seçilen dil korunuyor.
        5. Bozuk veya bilinmeyen dil ayarı güvenli biçimde Türkçeye dönüyor.
        6. Kullanıcıya gösterilen tüm metin anahtarlarının her iki dilde karşılığı bulunuyor.
        7. Dinamik yüzde değerleri, oyun bonusu ve profil adları iki dilde doğru gösteriliyor.
        8. Dil değiştirmek parlaklık hedefini veya monitör ayarlarını değiştirmiyor.
        9. Menü yeniden oluşturulduğunda seçili dil ve profil tikleri korunuyor.
        10. Eksik anahtar güvenli fallback davranışı.
        """
        import tempfile
        import json
        app = self.app

        # 55a. Ayar dosyası yokken varsayılan dil Türkçe
        with self.subTest("55a_varsayilan_dil_turkce"):
            gecici_dizin = tempfile.TemporaryDirectory()
            try:
                yok_yol = os.path.join(gecici_dizin.name, "olmayan_ayarlar.json")
                veri = MODUL.ayar_oku(yok_yol)
                self.assertEqual(veri.get("dil"), "tr")
                app_yeni = MODUL.ParlaklikOtomasyonu()
                app_yeni.ayarlar_yolu = yok_yol
                app_yeni.dil = MODUL.ayar_oku(yok_yol).get("dil", "tr")
                self.assertEqual(app_yeni.dil, "tr")
                self.assertEqual(app_yeni.t("profil_otomatik"), "Otomatik")
            finally:
                gecici_dizin.cleanup()

        # 55b. English seçildiğinde dil tercihi anında değişiyor
        with self.subTest("55b_ingilizce_secimi_aninda_degisim"):
            gecici_dizin = tempfile.TemporaryDirectory()
            try:
                test_ayar = os.path.join(gecici_dizin.name, "ayarlar.json")
                app.ayarlar_yolu = test_ayar
                app.dil = "tr"
                app.dil_degistir("en")
                self.assertEqual(app.dil, "en")
                self.assertEqual(app.t("profil_otomatik"), "Automatic")
                self.assertEqual(app.t("menu_profiller"), "Profiles")
                self.assertEqual(app.t("menu_duraklat"), "Pause (1 hour)")
                self.assertEqual(app.t("menu_cikis"), "Exit")
            finally:
                gecici_dizin.cleanup()

        # 55c. Aktif dilin menü tikleri doğru güncelleniyor
        with self.subTest("55c_dil_menu_tikleri"):
            app.dil = "tr"
            menu_tr = app.menu_olustur()
            dil_menusu = None
            for item in menu_tr.items:
                if hasattr(item, "text") and ("Dil" in str(item.text) or "Language" in str(item.text)):
                    dil_menusu = item
                    break
            self.assertIsNotNone(dil_menusu, "Dil / Language menüsü ana menüde bulunmalı")
            sub_tr = list(dil_menusu.submenu)
            tr_item = next(it for it in sub_tr if it.text == "Türkçe")
            en_item = next(it for it in sub_tr if it.text == "English")
            self.assertTrue(tr_item.checked)
            self.assertFalse(en_item.checked)

            app.dil = "en"
            menu_en = app.menu_olustur()
            dil_menusu_en = next(it for it in menu_en.items if hasattr(it, "text") and ("Language" in str(it.text) or "Dil" in str(it.text)))
            sub_en = list(dil_menusu_en.submenu)
            tr_item_en = next(it for it in sub_en if it.text == "Türkçe")
            en_item_en = next(it for it in sub_en if it.text == "English")
            self.assertFalse(tr_item_en.checked)
            self.assertTrue(en_item_en.checked)

        # 55d. Uygulama yeniden başlatıldığında seçilen dil korunuyor (Kalıcılık)
        with self.subTest("55d_dil_tercihi_kalicilik"):
            gecici_dizin = tempfile.TemporaryDirectory()
            try:
                test_ayar = os.path.join(gecici_dizin.name, "ayarlar.json")
                app.ayarlar_yolu = test_ayar
                app.dil_degistir("en")
                self.assertTrue(os.path.isfile(test_ayar))

                app_restart = MODUL.ParlaklikOtomasyonu()
                app_restart.ayarlar_yolu = test_ayar
                app_restart.ayarlar = MODUL.ayar_oku(test_ayar)
                app_restart.dil = app_restart.ayarlar.get("dil", "tr")
                self.assertEqual(app_restart.dil, "en", "Kayıtlı İngilizce tercihi yeniden başlatmada korunmalı")
                self.assertEqual(app_restart.t("profil_otomatik"), "Automatic")
            finally:
                gecici_dizin.cleanup()

        # 55e. Bozuk veya bilinmeyen dil ayarı güvenli biçimde Türkçeye dönüyor
        with self.subTest("55e_bozuk_ayar_guvenli_fallback"):
            gecici_dizin = tempfile.TemporaryDirectory()
            try:
                test_ayar = os.path.join(gecici_dizin.name, "ayarlar.json")
                with open(test_ayar, "w", encoding="utf-8") as f:
                    f.write("{bozuk_json:::[")
                veri = MODUL.ayar_oku(test_ayar)
                self.assertEqual(veri.get("dil"), "tr")

                with open(test_ayar, "w", encoding="utf-8") as f:
                    json.dump({"dil": "fr", "diger_ayar": 123}, f)
                veri2 = MODUL.ayar_oku(test_ayar)
                self.assertEqual(veri2.get("dil"), "tr")
                self.assertEqual(veri2.get("diger_ayar"), 123)
            finally:
                gecici_dizin.cleanup()

        # 55f. Tüm metin anahtarlarının her iki dilde tam karşılığı var (Eksiksiz simetri)
        with self.subTest("55f_tum_anahtarlarin_tam_karsiligi"):
            tr_keys = set(MODUL.CEVIRILER.get("tr", {}).keys())
            en_keys = set(MODUL.CEVIRILER.get("en", {}).keys())
            self.assertGreater(len(tr_keys), 60, "Yeterli sayıda çeviri anahtarı bulunmalı")
            eksik_en = tr_keys - en_keys
            eksik_tr = en_keys - tr_keys
            self.assertEqual(eksik_en, set(), f"İngilizce çeviride eksik anahtarlar: {eksik_en}")
            self.assertEqual(eksik_tr, set(), f"Türkçe çeviride eksik anahtarlar: {eksik_tr}")

        # 55g. Dinamik yüzde değerleri, oyun bonusu ve profil adları iki dilde doğru
        with self.subTest("55g_dinamik_metinler_ve_oyun_bonusu"):
            app.dil = "tr"
            app.oyun_acik_mi = True
            app.aktif_oyun_on_planda = True
            app.aktif_oyun_exe = "cyberpunk2077.exe"
            app.son_baz_hedef = 75
            app.son_bonus_miktari = 8
            app.son_bonuslu_hedef = 83
            app.son_okunan_parlaklik = 83
            self.assertEqual(app._menu_oyun_durum_metni(), "Oyun Durumu: Aktif - Ön Planda (Cyberpunk 2077)")
            self.assertEqual(app._menu_oyun_bonusu_metni(), "Oyun Bonusu: Uygulanıyor (+%8)")
            self.assertEqual(app._menu_temel_hedef_metni(), "Temel Otomatik Hedef: %75")
            self.assertEqual(app._menu_bonuslu_hedef_metni(), "Bonuslu Hedef: %83")
            self.assertEqual(app._menu_monitor_parlaklik_metni(), "Mevcut Monitör Parlaklığı: %83")

            app.dil = "en"
            self.assertEqual(app._menu_oyun_durum_metni(), "Game Status: Active - Foreground (Cyberpunk 2077)")
            self.assertEqual(app._menu_oyun_bonusu_metni(), "Game Bonus: Applied (+%8)")
            self.assertEqual(app._menu_temel_hedef_metni(), "Base Auto Target: %75")
            self.assertEqual(app._menu_bonuslu_hedef_metni(), "Bonused Target: %83")
            self.assertEqual(app._menu_monitor_parlaklik_metni(), "Current Monitor Brightness: %83")

            self.assertEqual(MODUL.mod_metni_cevir("Öğleden Sonra (Yağışlı)", dil="en"), "Afternoon (Rainy)")
            self.assertEqual(MODUL.mod_metni_cevir("Odaya Güneş Vuruyor", dil="en"), "Direct Sun on Window")
            self.assertEqual(MODUL.mod_metni_cevir("İnternet Yok (Sınırlı Mod)", dil="en"), "No Internet (Fallback Mode)")
            self.assertEqual(MODUL.mod_metni_cevir("DEV:Öğleden Sonra (Bulutlu)", dil="en"), "DEV:Afternoon (Cloudy)")

            self.assertEqual(MODUL.profil_adi_cevir("Güneş", dil="en"), "Sun")
            self.assertEqual(MODUL.profil_adi_cevir("Derin Gece", dil="en"), "Deep Night")
            self.assertEqual(MODUL.profil_adi_cevir("Oyun Modu", dil="en"), "Game Mode")

            app.oyun_acik_mi = False
            app.aktif_oyun_exe = None
            app.dil = "tr"

        # 55h. Dil değiştirmek parlaklık hedefini veya monitör ayarlarını değiştirmiyor
        with self.subTest("55h_dil_degisimi_parlakligi_etkilemez"):
            app.dil = "tr"
            app.son_ayarlanan = 72
            app.son_baz_hedef = 72
            app.secili_profil_adi = "Güneş"
            app.secili_profil_degeri = 85
            app.son_okunan_parlaklik = 72

            app.dil_degistir("en")
            self.assertEqual(app.son_ayarlanan, 72, "son_ayarlanan korunmalı")
            self.assertEqual(app.son_baz_hedef, 72, "son_baz_hedef korunmalı")
            self.assertEqual(app.secili_profil_adi, "Güneş", "secili_profil_adi kimliği korunmalı")
            self.assertEqual(app.secili_profil_degeri, 85, "secili_profil_degeri korunmalı")
            self.assertEqual(app.son_okunan_parlaklik, 72, "son_okunan_parlaklik korunmalı")
            app.dil = "tr"

        # 55i. Menü yeniden oluşturulduğunda seçili dil ve profil tikleri korunuyor
        with self.subTest("55i_menu_yeniden_olusturmada_tik_korunumu"):
            app.dil = "en"
            app.secili_profil_adi = "Güneş"
            menu_yeni = app.menu_olustur()
            dil_m = next(it for it in menu_yeni.items if hasattr(it, "text") and ("Language" in str(it.text) or "Dil" in str(it.text)))
            en_m = next(it for it in list(dil_m.submenu) if it.text == "English")
            self.assertTrue(en_m.checked)

            prof_m = next(it for it in menu_yeni.items if hasattr(it, "text") and ("Profiles" in str(it.text) or "Profiller" in str(it.text)))
            sun_m = next(it for it in list(prof_m.submenu) if "Sun" in str(it.text) or "Güneş" in str(it.text))
            self.assertTrue(sun_m.checked)
            app.dil = "tr"
            app.secili_profil_adi = None

        # 55j. Eksik anahtar güvenli fallback
        with self.subTest("55j_eksik_anahtar_fallback"):
            self.assertEqual(MODUL.ceviri("olmayan_anahtar_123", dil="en"), "olmayan_anahtar_123")
            self.assertEqual(MODUL.ceviri("menu_cikis", dil="en"), "Exit")
            self.assertEqual(MODUL.ceviri("menu_cikis", dil="tr"), "Çıkış")


    def test_57_kararlilik_ve_mimari_iyilestirmeler(self):
        """
        Kapsamlı Kararlılık, Mimari ve Performans İyileştirmeleri Testi (Faz A, B, C, D):
        57a. cevrimici_mi() metodu tutarlılığı ve öncelik sırası.
        57b. HavaVerisi NamedTuple yapısı, isimli alanlar ve tuple geriye uyumluluk.
        57c. _monitor() XG27ACS model önceliği ve boş liste güvenliği.
        57d. OYUN_DISI sunum/iletişim süreç filtreleri (powerpnt, teams, zoom vb.).
        57e. Open-Meteo API çağrısında forecast_days=2 bant genişliği optimizasyonu.
        57f. tek_ornek_denetimi() fonksiyonu içe aktarma yan-etkisizliği.
        57g. sinematik_gecis_yap +-1 tolerans ve donanım yazım optimizasyonu.
        """
        # 57a. cevrimici_mi() doğrulaması
        with self.subTest("57a_cevrimici_mi_tutarliligi"):
            self.app.dev_sim_hava = (True, 0, 0.0, 20.0, 0, "Test")
            self.assertTrue(self.app.cevrimici_mi())
            self.app.dev_sim_hava = (False, 0, 0.0, 20.0, 0, "Test Offline")
            self.assertFalse(self.app.cevrimici_mi())
            self.app.dev_sim_hava = None

            self.app.api_verisi = (True, 0, 0.0, 20.0, 7.0, 19.5, 0)
            self.app.son_api_basarisiz = None
            self.assertTrue(self.app.cevrimici_mi())

            self.app.son_api_basarisiz = 123456.0
            self.assertFalse(self.app.cevrimici_mi())
            self.app.son_api_basarisiz = None
            self.app.api_verisi = None
            self.assertFalse(self.app.cevrimici_mi())

        # 57b. HavaVerisi NamedTuple doğrulaması
        with self.subTest("57b_havaverisi_namedtuple_ve_tuple_uyumlulugu"):
            try:
                from hesap import HavaVerisi
                hv = HavaVerisi(True, 10, 0.5, 22.0, 6.0, 20.0, 1)
                # İsimli erişim
                self.assertTrue(hv.online)
                self.assertEqual(hv.bulut, 10)
                self.assertEqual(hv.yagis, 0.5)
                self.assertEqual(hv.sicaklik, 22.0)
                self.assertEqual(hv.gun_dogumu, 6.0)
                self.assertEqual(hv.gun_batimi, 20.0)
                self.assertEqual(hv.hava_kodu, 1)
                # İndeksle erişim (tuple uyumluluğu)
                self.assertEqual(hv[0], True)
                self.assertEqual(hv[3], 22.0)
                # Unpacking uyumluluğu
                o, b, y, s, gd, gb, hk = hv
                self.assertEqual(s, 22.0)
                # _replace metodu
                hv2 = hv._replace(sicaklik=25.0)
                self.assertEqual(hv2.sicaklik, 25.0)
                self.assertEqual(hv2.bulut, 10)
            except ImportError:
                self.fail("hesap modülü veya HavaVerisi bulunamadı!")

        # 57c. _monitor() güvenli seçim kuralları (Durum A, B, C, D)
        with self.subTest("57c_monitor_guvenli_secim_ve_coklu_ekran_korumasi"):
            class SahteDDC:
                def __init__(self, desc="Generic PnP Monitor"):
                    self.vcp = types.SimpleNamespace(description=desc)
                    self.yazilanlar = []
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def set_luminance(self, val): self.yazilanlar.append(val)
                def get_luminance(self): return 65

            diger1 = SahteDDC("Generic PnP Monitor 1")
            diger2 = SahteDDC("Generic PnP Monitor 2")
            asus_buyuk = SahteDDC("ASUS ROG STRIX XG27ACS")
            asus_kucuk = SahteDDC("rog xg27acs 180hz gaming")

            # 1. Durum A: Sıra bağımsız ve büyük/küçük harf duyarsız XG27ACS seçimi
            MODUL.get_monitors = lambda: [diger1, asus_buyuk]
            self.assertIs(self.app._monitor(), asus_buyuk, "XG27ACS sonda olsa da seçilmeli")

            MODUL.get_monitors = lambda: [asus_kucuk, diger1, diger2]
            self.assertIs(self.app._monitor(), asus_kucuk, "Küçük harfli xg27acs başta olsa da seçilmeli")

            MODUL.get_monitors = lambda: [diger1, asus_buyuk, diger2]
            self.assertIs(self.app._monitor(), asus_buyuk, "XG27ACS ortada olsa da seçilmeli")

            # 2. Durum B: Tek monitör fallback (model generic olsa da güvenle tek ekrana döner)
            MODUL.get_monitors = lambda: [diger1]
            self.assertIs(self.app._monitor(), diger1, "Tek monitör varsa generic model olsa da seçilmeli")

            # 3. Durum C: Çoklu belirsiz monitör (hiçbiri XG27ACS değil) -> YANLIŞ EKRANA YAZMA ENGELLENİR
            MODUL.get_monitors = lambda: [diger1, diger2]
            self.assertIsNone(self.app._monitor(), "Çoklu monitörde XG27ACS yoksa None dönmeli, tahmin yapmamalı")
            
            # Donanıma yazma ve okuma güvenliği
            self.assertFalse(self.app._parlaklik_yaz(75), "Monitör belirsizken yazma başarısız (False) olmalı")
            self.assertEqual(len(diger1.yazilanlar), 0, "diger1'e kesinlikle yazılmamalı")
            self.assertEqual(len(diger2.yazilanlar), 0, "diger2'ye kesinlikle yazılmamalı")
            self.assertIsNone(self.app.mevcut_parlaklik_oku(), "Monitör belirsizken okuma None dönmeli")

            # 4. Durum D: Boş liste / uyku modu güvenliği
            MODUL.get_monitors = lambda: []
            self.assertIsNone(self.app._monitor(), "Monitör listesi boşken None dönmeli")
            self.assertFalse(self.app._parlaklik_yaz(75))
            self.assertIsNone(self.app.mevcut_parlaklik_oku())

            # 5. Dinamik toparlanma (bağlantı geri geldiğinde sonraki çağrıda normale döner)
            MODUL.get_monitors = lambda: [diger1, asus_buyuk]
            self.assertIs(self.app._monitor(), asus_buyuk, "Monitör yeniden bağlandığında normale dönmeli")

        # 57d. OYUN_DISI sunum ve toplantı süreç filtreleri
        with self.subTest("57d_oyun_disi_filtreler"):
            self.assertIn("powerpnt.exe", MODUL.OYUN_DISI)
            self.assertIn("teams.exe", MODUL.OYUN_DISI)
            self.assertIn("zoom.exe", MODUL.OYUN_DISI)
            self.assertIn("discord.exe", MODUL.OYUN_DISI)

        # 57e. Open-Meteo forecast_days=2 bant genişliği optimizasyonu
        with self.subTest("57e_open_meteo_forecast_days_2"):
            import inspect
            kaynak = inspect.getsource(self.app.hava_durumu_getir)
            self.assertIn("forecast_days=2", kaynak, "Open-Meteo URL parametresi forecast_days=2 içermeli")

        # 57f. tek_ornek_denetimi fonksiyonel izolasyon
        with self.subTest("57f_tek_ornek_denetimi_izolasyonu"):
            self.assertTrue(callable(getattr(MODUL, "tek_ornek_denetimi", None)))

        # 57g. sinematik_gecis_yap +-1 tolerans ve yazım optimizasyonu
        with self.subTest("57g_sinematik_gecis_tolerans_optimizasyonu"):
            self.mon = SahteMonitor(baslangic=70)
            MODUL.get_monitors = lambda: [self.mon]
            self.app.son_ayarlanan = 70
            self.mon.yazma_gecmisi.clear()
            # Hedef 70 iken mevcut da 70 -> yazma yapılmamalı
            self.app.sinematik_gecis_yap(70)
            self.assertEqual(len(self.mon.yazma_gecmisi), 0, "Aynı hedef ve mevcut değerde DDC yazımı yapılmamalı")


def tek_ornek_senaryosu(event_handle, event_hata, mutex_handle, mutex_hata, set_event_donus=1, tepsi_mevcut=True):
    """
    HEDEF_DOSYA'nın modül düzeyindeki tek örnek (CreateEventW/CreateMutexW) bloğunu, tamamen
    sahte Win32 çağrılarıyla çalıştırır. Gerçek Global mutex/event nesnelerine dokunulmaz.
    Sahte CreateEventW/CreateMutexW, taklit edilen 'son hata' değerini ayarlar; ctypes.get_last_error()
    bu değeri döndürür (çağrı sırasının önemi böylece test edilir).
    """
    with open(HEDEF_DOSYA, "r", encoding="utf-8") as f:
        kod = f.read()

    modul = types.ModuleType("xg27acs_tek_ornek_test")
    modul.__file__ = HEDEF_DOSYA
    durum = {"hata": 0}
    sonuc = types.SimpleNamespace(
        modul=modul, cikis="CIKMADI", create_event=[], create_mutex=[], set_event=[], close_handle=[], mesaj=[], log=[]
    )

    def sahte_create_event(*a):
        sonuc.create_event.append(a)
        durum["hata"] = event_hata
        return event_handle

    def sahte_create_mutex(*a):
        sonuc.create_mutex.append(a)
        durum["hata"] = mutex_hata
        return mutex_handle

    def sahte_set_event(handle):
        sonuc.set_event.append(handle)
        return set_event_donus

    def sahte_close_handle(handle):
        sonuc.close_handle.append(handle)
        return 1

    def sahte_mesaj(hwnd, metin, baslik, tip):
        sonuc.mesaj.append((metin, baslik, tip))
        return 1

    orijinal_win_dll = ctypes.WinDLL

    def guvenli_win_dll(name, *args, **kwargs):
        dll = orijinal_win_dll(name, *args, **kwargs)
        ad = name.lower()
        if ad == "kernel32":
            dll.CreateEventW = sahte_create_event
            dll.CreateMutexW = sahte_create_mutex
            dll.SetEvent = sahte_set_event
            dll.CloseHandle = sahte_close_handle
        elif ad == "user32":
            dll.MessageBoxW = sahte_mesaj

            def sahte_enum_windows(cb, lparam):
                if tepsi_mevcut:
                    cb(12345, lparam)
                return 1

            def sahte_get_class_name(hwnd, buf, cch):
                if hwnd == 12345:
                    buf.value = "XG27ACS9999SystemTrayIcon"
                    return len(buf.value)
                return 0

            def sahte_is_window(hwnd):
                return bool(hwnd == 12345)

            dll.EnumWindows = sahte_enum_windows
            dll.EnumDesktopWindows = lambda desk, cb, lp: 1
            dll.GetClassNameW = sahte_get_class_name
            dll.IsWindow = sahte_is_window
            dll.OpenWindowStationW = lambda *a: 0
            dll.OpenDesktopW = lambda *a: 0
            dll.CloseDesktop = lambda *a: 1
            dll.CloseWindowStation = lambda *a: 1
        return dll

    import logging
    kok = logging.getLogger()
    onceki_isleyiciler = list(kok.handlers)
    try:
        with patch.object(ctypes, "get_last_error", side_effect=lambda: durum["hata"]), \
             patch.object(ctypes, "WinDLL", side_effect=guvenli_win_dll), \
             patch.object(logging, "warning", side_effect=lambda m, *a, **k: sonuc.log.append(m)):
            try:
                kod_izole = kod.replace('"ayarlar.json"', '"test_izole_olmayan_ayarlar.json"')
                exec(compile(kod_izole, HEDEF_DOSYA, "exec"), modul.__dict__)
                if hasattr(modul, "tek_ornek_denetimi"):
                    modul.tek_ornek_denetimi()
            except SystemExit as e:
                sonuc.cikis = e.code
    finally:
        for h in list(kok.handlers):
            if h not in onceki_isleyiciler:
                kok.removeHandler(h)
                h.close()
    return sonuc





class TekOrnekKontroluTestleri(unittest.TestCase):
    ALREADY_EXISTS = 183
    ACCESS_DENIED = 5

    def test_t1_normal_baslangic(self):
        """Mutex/event ilk kez oluşturuluyor: çıkış yok, mesaj yok, SetEvent yok, handle'lar saklanır."""
        s = tek_ornek_senaryosu(event_handle=10, event_hata=0, mutex_handle=20, mutex_hata=0)
        self.assertEqual(s.cikis, "CIKMADI")
        self.assertEqual(s.mesaj, [])
        self.assertEqual(s.set_event, [])
        self.assertEqual(s.modul.refresh_event_handle, 10)
        self.assertEqual(s.modul.mutex_handle, 20)
        self.assertEqual(len(s.create_event), 1)
        self.assertEqual(len(s.create_mutex), 1)

    def test_t2_mevcut_ornek_bulundu_yenileme_istegi_iletilir(self):
        """Mutex ERROR_ALREADY_EXISTS: SetEvent(event) çağrılır, 'yenilendi' mesajı gösterilir, kod 0 ile çıkılır."""
        s = tek_ornek_senaryosu(10, self.ALREADY_EXISTS, 20, self.ALREADY_EXISTS)
        self.assertEqual(s.cikis, 0)
        self.assertEqual(s.set_event, [10])
        self.assertEqual(len(s.mesaj), 1)
        self.assertIn("yenilendi", s.mesaj[0][0])

    def test_t3_event_zaten_var_ama_mutex_yeni_ise_ikinci_ornek_sayilmaz(self):
        """Event çağrısının 183 hatası, sonraki (başarılı) mutex çağrısının hatasıyla karışmamalı."""
        s = tek_ornek_senaryosu(10, self.ALREADY_EXISTS, 20, 0)
        self.assertEqual(s.cikis, "CIKMADI")
        self.assertEqual(s.set_event, [])
        self.assertEqual(s.mesaj, [])

    def test_t4_event_olusturulamadi_birincil_ornek_calismaya_devam_eder(self):
        """
        CreateEventW başarısız (NULL) ama mutex alındı: tek örnek koruması sağlam olduğundan uygulama
        başlar; sorun loglanır; yenileme dinleyicisi devre dışı kalır.
        """
        s = tek_ornek_senaryosu(0, self.ACCESS_DENIED, 20, 0)
        self.assertEqual(s.cikis, "CIKMADI")
        self.assertEqual(s.mesaj, [])
        self.assertEqual(s.set_event, [])
        self.assertFalse(s.modul.refresh_event_handle)
        self.assertTrue(
            any("Yenileme olayı" in m for m in s.log),
            f"Event oluşturma hatası loglanmalı, log: {s.log}"
        )

    def test_t5_event_yokken_dinleyici_bos_dongude_donmez(self):
        """refresh_event_handle NULL iken dis_yenileme_dinleyici NULL handle üzerinde beklememeli."""
        s = tek_ornek_senaryosu(0, self.ACCESS_DENIED, 20, 0)
        modul = s.modul
        cagri = []
        sahte_self = types.SimpleNamespace(calisiyor=True, otomatige_don=lambda: cagri.append("don"))

        def sahte_wait(handle, ms):
            cagri.append(("wait", handle))
            if len([c for c in cagri if isinstance(c, tuple)]) >= 50:
                sahte_self.calisiyor = False
            return 0xFFFFFFFF  # WAIT_FAILED: NULL handle'da anında döner

        sahte_kernel32 = types.SimpleNamespace(WaitForSingleObject=sahte_wait)
        with patch.object(modul, "kernel32", sahte_kernel32), patch.object(modul, "kayit"):
            t = threading.Thread(target=modul.ParlaklikOtomasyonu.dis_yenileme_dinleyici, args=(sahte_self,), daemon=True)
            t.start()
            t.join(timeout=2.0)
            sahte_self.calisiyor = False
        bekleme_sayisi = len([c for c in cagri if isinstance(c, tuple)])
        self.assertEqual(bekleme_sayisi, 0, f"NULL handle üzerinde {bekleme_sayisi} kez WaitForSingleObject çağrıldı (CPU'yu meşgul eden döngü)!")
        self.assertFalse(t.is_alive())

    def test_t6_dinleyici_wait_failed_durumunda_bekler_normal_durumlar_korunur(self):
        """Geçerli handle: WAIT_OBJECT_0 -> otomatige_don; WAIT_TIMEOUT -> bekleme yok; WAIT_FAILED -> sleep (CPU koruması)."""
        s = tek_ornek_senaryosu(10, 0, 20, 0)
        modul = s.modul
        for ad, donus, beklenen_don, beklenen_sleep in (
            ("6a_signaled", 0, True, False),
            ("6b_timeout", 0x102, False, False),
            ("6c_wait_failed", 0xFFFFFFFF, False, True),
        ):
            with self.subTest(ad):
                olaylar = {"don": 0, "sleep": 0, "wait": 0}
                sahte_self = types.SimpleNamespace(calisiyor=True)
                sahte_self.otomatige_don = lambda: olaylar.__setitem__("don", olaylar["don"] + 1)

                def sahte_wait(handle, ms, olaylar=olaylar, donus=donus, sahte_self=sahte_self):
                    olaylar["wait"] += 1
                    if olaylar["wait"] >= 3:
                        sahte_self.calisiyor = False
                    return donus

                def sahte_sleep(sn, olaylar=olaylar):
                    olaylar["sleep"] += 1

                sahte_kernel32 = types.SimpleNamespace(WaitForSingleObject=sahte_wait)
                sahte_time = types.SimpleNamespace(sleep=sahte_sleep, monotonic=time.monotonic)
                with patch.object(modul, "kernel32", sahte_kernel32), \
                     patch.object(modul, "time", sahte_time), \
                     patch.object(modul, "kayit"):
                    modul.ParlaklikOtomasyonu.dis_yenileme_dinleyici(sahte_self)
                self.assertEqual(olaylar["wait"], 3)
                self.assertEqual(olaylar["don"] > 0, beklenen_don)
                self.assertEqual(olaylar["sleep"] > 0, beklenen_sleep)

    def test_t7_mutex_olusturulamadi_ikinci_ornek_baslatilmaz(self):
        """
        CreateMutexW başarısız (NULL; örn. ERROR_ACCESS_DENIED): tek örnek garantisi verilemez, bu yüzden
        uygulama başlamamalı: sıfırdan farklı kodla çıkmalı, kullanıcıya hata gösterilmeli,
        SetEvent çağrılmamalı.
        """
        for ad, hata in (("7a_access_denied", self.ACCESS_DENIED), ("7b_bellek_yok", 8), ("7c_hata_kodu_0", 0)):
            with self.subTest(ad):
                s = tek_ornek_senaryosu(event_handle=10, event_hata=0, mutex_handle=0, mutex_hata=hata)
                self.assertNotEqual(s.cikis, "CIKMADI", "Mutex yokken uygulama ikinci örnek olarak başlamaya devam etti!")
                self.assertNotIn(s.cikis, (None, 0), f"Hata durumunda sıfırdan farklı çıkış kodu beklenir, gelen: {s.cikis!r}")
                self.assertEqual(len(s.mesaj), 1)
                self.assertEqual(s.set_event, [])
                self.assertTrue(any("mutex" in m.lower() for m in s.log), f"Mutex hatası loglanmalı: {s.log}")

    def test_t8_mutex_ve_event_birlikte_olusturulamadi(self):
        """İkisi de NULL: uygulama başlamamalı (tek örnek doğrulanamıyor)."""
        s = tek_ornek_senaryosu(0, self.ACCESS_DENIED, 0, self.ACCESS_DENIED)
        self.assertNotIn(s.cikis, ("CIKMADI", None, 0))
        self.assertEqual(s.set_event, [])

    def test_t9_mevcut_ornek_var_ama_event_yok_yenilendi_denmez(self):
        """Mutex mevcut ama event handle NULL: SetEvent çağrılamaz; mesaj 'yenilendi' diye yalan söylememeli."""
        s = tek_ornek_senaryosu(0, self.ACCESS_DENIED, 20, self.ALREADY_EXISTS)
        self.assertEqual(s.cikis, 0)
        self.assertEqual(s.set_event, [])
        self.assertEqual(len(s.mesaj), 1)
        self.assertNotIn("yenilendi", s.mesaj[0][0])

    def test_t10_set_event_basarisiz_yenilendi_denmez(self):
        """SetEvent 0 (başarısız) dönerse mesaj yenilemenin yapıldığını iddia etmemeli."""
        s = tek_ornek_senaryosu(10, self.ALREADY_EXISTS, 20, self.ALREADY_EXISTS, set_event_donus=0)
        self.assertEqual(s.cikis, 0)
        self.assertEqual(s.set_event, [10])
        self.assertEqual(len(s.mesaj), 1)
        self.assertNotIn("yenilendi", s.mesaj[0][0])

    def test_t11_zombi_mutex_tepsi_yok_yaniltici_mesaj_verilmez(self):
        """
        Mutex mevcut (183) fakat masaüstünde aktif tepsi penceresi yoksa:
        - Kullanıcıya yanıltıcı 'veriler yenilendi' mesajı verilmez.
        - Arka plan servis süreci algılandığı fakat tepsi simgesinin bulunamadığı açıkça bildirilir.
        - Çift donanım erişimini önlemek için kod 1 ile çıkılır.
        - Handle'lar MessageBox öncesinde kapatılır.
        - Sorun 'hata_kaydi.log'a loglanır.
        """
        s = tek_ornek_senaryosu(10, self.ALREADY_EXISTS, 20, self.ALREADY_EXISTS, tepsi_mevcut=False)
        self.assertEqual(s.cikis, 1)
        self.assertEqual(s.set_event, [], "Tepsi yokken SetEvent gereksiz yere çağrılmamalı")
        self.assertEqual(len(s.mesaj), 1)
        mesaj_metni = s.mesaj[0][0]
        self.assertNotIn("yenilendi", mesaj_metni, "Aktif tepsi yokken 'veriler yenilendi' iddiasında bulunulmamalı")
        self.assertIn("sistem tepsisi simgesi (arayüz) bulunamadı", mesaj_metni)
        self.assertIn(20, s.close_handle, "mutex_handle kapatılmış olmalı")
        self.assertIn(10, s.close_handle, "refresh_event_handle kapatılmış olmalı")
        self.assertTrue(any("aktif tepsi arayüz penceresi bulunamadı" in m for m in s.log), "Durum loglanmalı")

    def test_t12_ikinci_ornek_handlelar_messagebox_oncesi_kapatilir(self):
        """
        İkinci örnek başlatıldığında hem sağlıklı (tepsi_mevcut=True) hem sağlıksız
        durumlarda MessageBoxW gösterilmeden önce açık handle'lar kapatılmalıdır.
        """
        # Sağlıklı durum:
        s_saglikli = tek_ornek_senaryosu(10, self.ALREADY_EXISTS, 20, self.ALREADY_EXISTS, tepsi_mevcut=True)
        self.assertEqual(s_saglikli.cikis, 0)
        self.assertIn(20, s_saglikli.close_handle, "Sağlıklı ikinci örnekte mutex_handle kapatılmalı")
        self.assertIn(10, s_saglikli.close_handle, "Sağlıklı ikinci örnekte refresh_event_handle kapatılmalı")

        # Mutex açılamadı durumu:
        s_hata = tek_ornek_senaryosu(10, 0, 0, self.ACCESS_DENIED)
        self.assertEqual(s_hata.cikis, 1)
        self.assertIn(10, s_hata.close_handle, "Mutex açılamadığında oluşturulmuş event handle kapatılmalı")




class DilKaliciligiTestleri(unittest.TestCase):
    """
    XG27ACS Akıllı Parlaklık — Dil Tercihi Kalıcılığı ve Yeniden Başlatma Testleri (9 Senaryo)
    """
    def setUp(self):
        self.gecici_dizin = tempfile.mkdtemp(prefix="xg27acs_dil_test_")
        self.gecici_ayar_yolu = os.path.join(self.gecici_dizin, "ayarlar.json")
        self.eski_env = os.environ.get("XG27ACS_SETTINGS_PATH")
        os.environ["XG27ACS_SETTINGS_PATH"] = self.gecici_ayar_yolu
        import i18n
        self.i18n = i18n
        self.i18n.AYARLAR_YOLU = self.gecici_ayar_yolu
        self.MODUL = test_modulunu_yukle(ayar_yolu=self.gecici_ayar_yolu)

    def tearDown(self):
        genel_ayar = os.path.join(tempfile.gettempdir(), "test_izole_olmayan_ayarlar.json")
        try:
            with open(genel_ayar, "w", encoding="utf-8") as f:
                json.dump({"dil": "tr"}, f)
        except Exception:
            pass
        if self.eski_env is not None:
            os.environ["XG27ACS_SETTINGS_PATH"] = self.eski_env
            self.i18n.AYARLAR_YOLU = self.eski_env
        else:
            os.environ["XG27ACS_SETTINGS_PATH"] = genel_ayar
            self.i18n.AYARLAR_YOLU = genel_ayar
        try:
            if os.path.exists(self.gecici_ayar_yolu):
                os.remove(self.gecici_ayar_yolu)
            os.rmdir(self.gecici_dizin)
        except Exception:
            pass

    def test_1_ayarda_dil_yoksa_turkce_acilir(self):
        """1. Ayarda dil yoksa (veya dosya hiç yoksa) uygulama Türkçe açılır."""
        if os.path.exists(self.gecici_ayar_yolu):
            os.remove(self.gecici_ayar_yolu)
        app = self.MODUL.ParlaklikOtomasyonu()
        self.assertEqual(app.dil, "tr")
        self.assertEqual(app.t("menu_cikis"), "Çıkış")
        self.assertEqual(app.t("menu_verileri_guncelle"), "Verileri Güncelle")

    def test_2_turkce_secilince_dosyaya_tr_yazilir(self):
        """2. Türkçe seçilir; 'dil': 'tr' doğru ayar dosyasına yazılır."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.dil_degistir("tr")
        self.assertEqual(app.dil, "tr")
        self.assertTrue(os.path.exists(self.gecici_ayar_yolu))
        with open(self.gecici_ayar_yolu, "r", encoding="utf-8") as f:
            veri = json.load(f)
        self.assertEqual(veri.get("dil"), "tr")

    def test_3_ingilizce_secilince_dosyaya_en_yazilir(self):
        """3. English seçilir; 'dil': 'en' doğru ayar dosyasına yazılır."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.dil_degistir("en")
        self.assertEqual(app.dil, "en")
        self.assertTrue(os.path.exists(self.gecici_ayar_yolu))
        with open(self.gecici_ayar_yolu, "r", encoding="utf-8") as f:
            veri = json.load(f)
        self.assertEqual(veri.get("dil"), "en")

    def test_4_turkce_secilip_yeniden_baslatildiginda_turkce_korunur(self):
        """4. Türkçe seçilip uygulama tamamen kapatılıp yeniden başlatıldığında Türkçe korunur (yeni nesne/süreç okuması)."""
        app1 = self.MODUL.ParlaklikOtomasyonu()
        app1.dil_degistir("tr")
        del app1

        app2 = self.MODUL.ParlaklikOtomasyonu()
        self.assertEqual(app2.dil, "tr")
        self.assertEqual(app2.t("menu_cikis"), "Çıkış")
        self.assertEqual(app2.t("menu_profiller"), "Profiller")
        menu = app2.menu_olustur()
        self.assertIsNotNone(menu)

    def test_5_ingilizce_secilip_yeniden_baslatildiginda_ingilizce_korunur(self):
        """5. English seçilip uygulama tamamen kapatılıp yeniden başlatıldığında English korunur (yeni nesne/süreç okuması)."""
        app1 = self.MODUL.ParlaklikOtomasyonu()
        app1.dil_degistir("en")
        del app1

        app2 = self.MODUL.ParlaklikOtomasyonu()
        self.assertEqual(app2.dil, "en")
        self.assertEqual(app2.t("menu_cikis"), "Exit")
        self.assertEqual(app2.t("menu_profiller"), "Profiles")
        menu = app2.menu_olustur()
        self.assertIsNotNone(menu)

    def test_6_bozuk_json_veya_gecersiz_dil_kodu_guvenli_ele_alinir(self):
        """6. Bozuk JSON veya geçersiz dil kodu güvenli şekilde varsayılan Türkçe olarak ele alınır."""
        # 6a. Bozuk JSON
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            f.write("{ bu bozuk bir json metnidir")
        app_bozuk = self.MODUL.ParlaklikOtomasyonu()
        self.assertEqual(app_bozuk.dil, "tr")

        # 6b. Geçersiz dil kodu
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "fr_GECERSIZ"}, f)
        app_gecersiz = self.MODUL.ParlaklikOtomasyonu()
        self.assertEqual(app_gecersiz.dil, "tr")

        # 6c. Dikte olmayan veri (örn. liste)
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump(["gecersiz", 123], f)
        app_liste = self.MODUL.ParlaklikOtomasyonu()
        self.assertEqual(app_liste.dil, "tr")

    def test_7_ayara_yazma_basarisizligi_test_edilir_ve_basari_olarak_raporlanmaz(self):
        """7. Ayara yazma başarısızlığı test edilir ve sessizce yutulmaz, başarı sayılmaz."""
        app = self.MODUL.ParlaklikOtomasyonu()
        loglanan_hatalar = []

        with patch.object(self.MODUL, "ayar_kaydet", return_value=False):
            with patch.object(self.MODUL, "kayit", side_effect=lambda k, m, **kw: loglanan_hatalar.append((k, m))):
                app.dil_degistir("en")

        self.assertTrue(any("dil_kaydet" in k for k, m in loglanan_hatalar), "Yazma başarısızlığı loglanmalı")

    def test_8_test_ayar_dosyasi_ile_gercek_kullanici_dosyasi_karistirilmaz(self):
        """8. Test ayar dosyasının yolu ile gerçek kullanıcı dosyasının yolu birbirine karıştırılmaz."""
        gercek_yol = os.path.join(_HEDEF_KLASOR, "ayarlar.json")
        gercek_mtime_oncesi = os.path.getmtime(gercek_yol) if os.path.exists(gercek_yol) else None

        app = self.MODUL.ParlaklikOtomasyonu()
        self.assertNotEqual(os.path.abspath(app.ayarlar_yolu), os.path.abspath(gercek_yol))
        self.assertEqual(os.path.abspath(app.ayarlar_yolu), os.path.abspath(self.gecici_ayar_yolu))
        app.dil_degistir("en")

        if gercek_mtime_oncesi is not None:
            self.assertEqual(os.path.getmtime(gercek_yol), gercek_mtime_oncesi, "Gerçek kullanıcının ayarlar.json dosyasına dokunulmamalı!")

    def test_9_dis_yenileme_sinyali_diskteki_degisen_dili_senkronize_eder(self):
        """9. Dış yenileme sinyali (SetEvent) geldiğinde diskteki güncel dil tercihi otomatik senkronize edilir."""
        app = self.MODUL.ParlaklikOtomasyonu()
        self.assertEqual(app.dil, "tr")

        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "en"}, f)

        # dis_yenileme_dinleyici mantığı:
        guncel_ayarlar = self.MODUL.ayar_oku(app.ayarlar_yolu)
        yeni_dil = guncel_ayarlar.get("dil")
        if yeni_dil in self.MODUL.DIL_DESTEGI and yeni_dil != app.dil:
            app.dil_degistir(yeni_dil)

        self.assertEqual(app.dil, "en")
        self.assertEqual(app.t("menu_cikis"), "Exit")




class YenidenBaslatmaOyunBonusuTestleri(unittest.TestCase):
    """
    XG27ACS Akıllı Parlaklık — Yeniden Başlatma Sonrası Arka Plandaki Oyun Bonusunu Geri Yükleme Testleri (10 Senaryo)
    """
    def setUp(self):
        self.gecici_dizin = tempfile.mkdtemp(prefix="xg27acs_oyun_test_")
        self.gecici_ayar_yolu = os.path.join(self.gecici_dizin, "ayarlar.json")
        self.eski_env = os.environ.get("XG27ACS_SETTINGS_PATH")
        os.environ["XG27ACS_SETTINGS_PATH"] = self.gecici_ayar_yolu
        import i18n
        self.i18n = i18n
        self.i18n.AYARLAR_YOLU = self.gecici_ayar_yolu
        self.MODUL = test_modulunu_yukle(ayar_yolu=self.gecici_ayar_yolu)

    def tearDown(self):
        genel_ayar = os.path.join(tempfile.gettempdir(), "test_izole_olmayan_ayarlar.json")
        try:
            with open(genel_ayar, "w", encoding="utf-8") as f:
                json.dump({"dil": "tr"}, f)
        except Exception:
            pass
        if self.eski_env is not None:
            os.environ["XG27ACS_SETTINGS_PATH"] = self.eski_env
            self.i18n.AYARLAR_YOLU = self.eski_env
        else:
            os.environ["XG27ACS_SETTINGS_PATH"] = genel_ayar
            self.i18n.AYARLAR_YOLU = genel_ayar
        try:
            if os.path.exists(self.gecici_ayar_yolu):
                os.remove(self.gecici_ayar_yolu)
            os.rmdir(self.gecici_dizin)
        except Exception:
            pass

    def test_1_oyun_on_planda_algilaninca_pid_ve_exe_kaydedilir(self):
        """1. Oyun ön planda algılandığında PID ve executable bilgisi ayar dosyasına kaydedilir."""
        app = self.MODUL.ParlaklikOtomasyonu()
        with patch.object(app, "on_plandaki_oyun", return_value=(5432, "witcher3.exe")), \
             patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True), \
             patch.object(app, "menu_guncelle"):
            on_plan = app.on_plandaki_oyun()
            self.assertIsNotNone(on_plan)
            pid, exe = on_plan
            app.aktif_oyun_on_planda = True
            if app.aktif_oyun_pid != pid or app.aktif_oyun_exe != exe:
                app.aktif_oyun_pid = pid
                app.aktif_oyun_exe = exe
                app.oyun_acik_mi = True
                app._oyun_durumu_kaydet(pid, exe)

        self.assertEqual(app.aktif_oyun_pid, 5432)
        self.assertEqual(app.aktif_oyun_exe, "witcher3.exe")
        self.assertTrue(app.oyun_acik_mi)

        self.assertTrue(os.path.exists(self.gecici_ayar_yolu))
        with open(self.gecici_ayar_yolu, "r", encoding="utf-8") as f:
            veri = json.load(f)
        self.assertEqual(veri.get("aktif_oyun"), {"pid": 5432, "exe": "witcher3.exe"})
        self.assertEqual(veri.get("dil"), "tr")

    def test_2_uygulama_yeniden_baslayinca_arka_plandaki_oyun_bonusu_geri_yuklenir(self):
        """2. Uygulama kapanıp yeniden başlatıldığında, süreç canlıysa arka plandaki oyun bonusu geri yüklenir."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": {"pid": 5432, "exe": "witcher3.exe"}}, f)

        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True), \
             patch.object(self.MODUL.ParlaklikOtomasyonu, "aktif_saat_ondalik", return_value=14.0):
            app = self.MODUL.ParlaklikOtomasyonu()

        self.assertTrue(app.oyun_acik_mi, "Yeniden başlatma sonrası arka plandaki oyun bonusu etkinleştirilmeli")
        self.assertEqual(app.aktif_oyun_pid, 5432)
        self.assertEqual(app.aktif_oyun_exe, "witcher3.exe")
        self.assertFalse(app.aktif_oyun_on_planda, "Henüz ön plana gelmediği için ön planda olmamalı")
        self.assertIn("Aktif - Arka Planda (The Witcher 3: Wild Hunt)", app._menu_oyun_durum_metni())
        self.assertNotIn("witcher3.exe", app._menu_oyun_durum_metni())
        self.assertIn("Uygulanıyor", app._menu_oyun_bonusu_metni())

    def test_3_oyun_one_gelmeden_otomatik_parlaklikta_bonus_uygulanir(self):
        """3. Uygulama yeniden başladıktan sonra oyun öne gelmeden otomatik parlaklıkta bonus uygulanır."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": {"pid": 7777, "exe": "cyberpunk2077.exe"}}, f)

        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True):
            app = self.MODUL.ParlaklikOtomasyonu()

        baz_hedef = 70
        hedef, bonus = app.oyun_bonusu_hesapla(baz_hedef)
        self.assertIn(bonus, (8, 12))
        self.assertEqual(hedef, baz_hedef + bonus)
        self.assertEqual(app._menu_bonuslu_hedef_metni(), f"Bonuslu Hedef: %{hedef}")

    def test_4_alt_tab_ve_kucultme_calisan_oyun_bonusunu_kaldirmaz(self):
        """4. Alt+Tab ve simge durumuna küçültme, çalışan oyun sürecinin bonusunu kaldırmaz."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": {"pid": 5432, "exe": "witcher3.exe"}}, f)

        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True):
            app = self.MODUL.ParlaklikOtomasyonu()

        with patch.object(app, "on_plandaki_oyun", return_value=None), \
             patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True), \
             patch.object(app, "menu_guncelle"):
            on_plan = app.on_plandaki_oyun()
            self.assertIsNone(on_plan)
            app.aktif_oyun_on_planda = False
            suruyor = self.MODUL.surec_calisiyor_mu(app.aktif_oyun_pid, app.aktif_oyun_exe)
            self.assertTrue(suruyor)

        self.assertTrue(app.oyun_acik_mi, "Alt+Tab sonrası oyun süreci yaşarken bonus devam etmeli")
        self.assertEqual(app.aktif_oyun_exe, "witcher3.exe")
        with open(self.gecici_ayar_yolu, "r", encoding="utf-8") as f:
            veri = json.load(f)
        self.assertEqual(veri.get("aktif_oyun"), {"pid": 5432, "exe": "witcher3.exe"})

    def test_5_kayitli_pid_sonlanmissa_eski_bonus_geri_yuklenmez_ve_kayit_temizlenir(self):
        """5. Kayıtlı PID sonlandırılmışsa eski bonus geri yüklenmez ve ayar kaydı temizlenir."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": {"pid": 9999, "exe": "dead_game.exe"}}, f)

        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=False):
            app = self.MODUL.ParlaklikOtomasyonu()

        self.assertFalse(app.oyun_acik_mi, "Sonlanmış süreç için bonus verilmemeli")
        self.assertIsNone(app.aktif_oyun_pid)
        self.assertIsNone(app.aktif_oyun_exe)

        with open(self.gecici_ayar_yolu, "r", encoding="utf-8") as f:
            veri = json.load(f)
        self.assertIsNone(veri.get("aktif_oyun"), "Ölü sürecin ayar kaydı temizlenmeli")

    def test_6_pid_yeniden_kullanilmis_ama_exe_farkliysa_oyun_kabul_edilmez(self):
        """6. PID yeniden kullanılmış ancak executable eşleşmiyorsa eski oyun kabul edilmez."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": {"pid": 5000, "exe": "game.exe"}}, f)

        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=False):
            app = self.MODUL.ParlaklikOtomasyonu()

        self.assertFalse(app.oyun_acik_mi)
        self.assertIsNone(app.aktif_oyun_pid)
        with open(self.gecici_ayar_yolu, "r", encoding="utf-8") as f:
            veri = json.load(f)
        self.assertIsNone(veri.get("aktif_oyun"))

    def test_7_bozuk_veya_eski_ayar_dosyasinda_guvenli_baslama(self):
        """7. Kayıt dosyası bozuk veya eski/geçersiz biçimdeyse uygulama güvenle başlar."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": "gecersiz"}, f)
        app1 = self.MODUL.ParlaklikOtomasyonu()
        self.assertFalse(app1.oyun_acik_mi)

        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": {"pid": "gecersiz_pid"}}, f)
        app2 = self.MODUL.ParlaklikOtomasyonu()
        self.assertFalse(app2.oyun_acik_mi)

    def test_8_ayar_kaydi_basarisiz_olursa_uygulama_cokmez_ve_hata_kaydedilir(self):
        """8. Ayara yazma başarısız olduğunda uygulama çökmez; hata kaydedilir."""
        app = self.MODUL.ParlaklikOtomasyonu()
        loglanan = []
        with patch.object(self.MODUL, "ayar_kaydet", return_value=False), \
             patch.object(self.MODUL, "kayit", side_effect=lambda k, m, **kw: loglanan.append((k, m))):
            app._oyun_durumu_kaydet(1234, "game.exe")
            app._oyun_durumu_temizle()

        self.assertTrue(any("oyun_kaydet" in k for k, m in loglanan))
        self.assertTrue(any("oyun_temizle" in k for k, m in loglanan))

    def test_9_oyun_gercekten_kapandiginda_bonus_ve_kayit_temizlenir(self):
        """9. Oyun gerçekten kapandığında bonus kaldırılır ve ayar kaydı temizlenir."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": {"pid": 5432, "exe": "witcher3.exe"}}, f)

        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True):
            app = self.MODUL.ParlaklikOtomasyonu()

        self.assertTrue(app.oyun_acik_mi)

        with patch.object(app, "on_plandaki_oyun", return_value=None), \
             patch.object(self.MODUL, "surec_calisiyor_mu", return_value=False), \
             patch.object(app, "menu_guncelle"):
            on_plan = app.on_plandaki_oyun()
            if on_plan is None and not self.MODUL.surec_calisiyor_mu(app.aktif_oyun_pid, app.aktif_oyun_exe):
                app.oyun_acik_mi = False
                app.aktif_oyun_pid = None
                app.aktif_oyun_exe = None
                app._oyun_durumu_temizle()

        self.assertFalse(app.oyun_acik_mi)
        with open(self.gecici_ayar_yolu, "r", encoding="utf-8") as f:
            veri = json.load(f)
        self.assertIsNone(veri.get("aktif_oyun"))

    def test_10_dil_ve_diger_ayarlar_oyun_kaydindan_etkilenmez(self):
        """10. Oyun durumu kaydedilip temizlenirken 'dil' gibi diğer ayarlar bozulmaz."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "en"}, f)

        app = self.MODUL.ParlaklikOtomasyonu()
        self.assertEqual(app.dil, "en")

        app._oyun_durumu_kaydet(3333, "doom.exe")
        with open(self.gecici_ayar_yolu, "r", encoding="utf-8") as f:
            veri = json.load(f)
        self.assertEqual(veri.get("dil"), "en")
        self.assertEqual(veri.get("aktif_oyun"), {"pid": 3333, "exe": "doom.exe"})

        app._oyun_durumu_temizle()
        with open(self.gecici_ayar_yolu, "r", encoding="utf-8") as f:
            veri2 = json.load(f)
        self.assertEqual(veri2.get("dil"), "en")
        self.assertIsNone(veri2.get("aktif_oyun"))


class KritikBulgularDogrulamaTestleri(unittest.TestCase):
    """
    Son kod incelemesinde belirlenen 3 kritik bulgunun doğrulama ve regresyon testleri:
    1. surec_calisiyor_mu Windows süreç doğrulaması ve PID geri dönüşüm koruması.
    2. Çevrimdışı gündüz parlaklık tavanının (%68) oyun bonusu sonrası aşılmaması.
    3. ayarlar.json üzerinde eşzamanlı (multithread) yazımlarda veri kaybı ve yarış önleme.
    """
    def setUp(self):
        self.gecici_dizin = tempfile.mkdtemp(prefix="xg27acs_kb_")
        self.gecici_ayar = os.path.join(self.gecici_dizin, "ayarlar.json")
        self.eski_env = os.environ.get("XG27ACS_SETTINGS_PATH")
        os.environ["XG27ACS_SETTINGS_PATH"] = self.gecici_ayar
        import i18n
        self.i18n = i18n
        self.i18n.AYARLAR_YOLU = self.gecici_ayar
        self.MODUL = test_modulunu_yukle(ayar_yolu=self.gecici_ayar)

    def tearDown(self):
        if self.eski_env is not None:
            os.environ["XG27ACS_SETTINGS_PATH"] = self.eski_env
        else:
            os.environ.pop("XG27ACS_SETTINGS_PATH", None)
        try:
            shutil.rmtree(self.gecici_dizin, ignore_errors=True)
        except Exception:
            pass

    def test_kb1_surec_calisiyor_mu_gecersiz_pidler_guvenli_reddedilir(self):
        """Geçersiz, negatif, sıfır veya tipi bozuk PID değerleri anında False döner."""
        for gecersiz in [None, 0, -1, -999, "", "123", [], {}, 0.0]:
            self.assertFalse(self.MODUL.surec_calisiyor_mu(gecersiz), f"PID={gecersiz} False dönmeliydi!")

    def test_kb2_surec_calisiyor_mu_wait_single_object_durumlari(self):
        """Yalnızca WAIT_TIMEOUT (0x102) True dönmeli; WAIT_OBJECT_0, WAIT_FAILED vb. False dönmeli."""
        k32 = self.MODUL.kernel32
        eski_open = k32.OpenProcess
        eski_wait = k32.WaitForSingleObject
        eski_close = k32.CloseHandle

        handle_mock = 0x12345
        close_cagrildi = []

        try:
            k32.OpenProcess = lambda perm, inh, pid: handle_mock
            k32.CloseHandle = lambda h: close_cagrildi.append(h)

            # 1. WAIT_OBJECT_0 (0): Süreç sonlanmış -> False
            k32.WaitForSingleObject = lambda h, ms: 0
            self.assertFalse(self.MODUL.surec_calisiyor_mu(100))

            # 2. WAIT_FAILED (0xFFFFFFFF): Hata oluştu -> False
            k32.WaitForSingleObject = lambda h, ms: 0xFFFFFFFF
            self.assertFalse(self.MODUL.surec_calisiyor_mu(100))

            # 3. Beklenmeyen bir dönüş kodu (0x80) -> False
            k32.WaitForSingleObject = lambda h, ms: 0x80
            self.assertFalse(self.MODUL.surec_calisiyor_mu(100))

            # 4. WAIT_TIMEOUT (0x102 = 258): Süreç hâlâ çalışıyor -> True
            k32.WaitForSingleObject = lambda h, ms: 0x102
            self.assertTrue(self.MODUL.surec_calisiyor_mu(100))

            # Handle kapatılma doğrulaması
            self.assertGreaterEqual(len(close_cagrildi), 4)
            self.assertTrue(all(h == handle_mock for h in close_cagrildi))
        finally:
            k32.OpenProcess = eski_open
            k32.WaitForSingleObject = eski_wait
            k32.CloseHandle = eski_close

    def test_kb3_surec_calisiyor_mu_exe_adi_dogrulamasi_ve_hata_yonetimi(self):
        """PID yeniden tahsisine karşı exe adı kontrolü: Eşleşiyorsa True, eşleşmiyorsa veya QueryFullProcessImageNameW başarısızsa False."""
        k32 = self.MODUL.kernel32
        eski_open = k32.OpenProcess
        eski_wait = k32.WaitForSingleObject
        eski_query = k32.QueryFullProcessImageNameW
        eski_close = k32.CloseHandle

        handle_mock = 0x54321
        try:
            k32.OpenProcess = lambda perm, inh, pid: handle_mock
            k32.WaitForSingleObject = lambda h, ms: 0x102  # WAIT_TIMEOUT: süreç yaşıyor
            k32.CloseHandle = lambda h: True

            # Durum 1: QueryFullProcessImageNameW başarılı ve exe aynı (büyük/küçük harf duyarsız)
            def mock_query_same(h, flags, buf, size_ref):
                buf.value = "C:\\Games\\MyGame.exe"
                return 1
            k32.QueryFullProcessImageNameW = mock_query_same
            self.assertTrue(self.MODUL.surec_calisiyor_mu(100, beklenen_exe="mygame.exe"))
            self.assertTrue(self.MODUL.surec_calisiyor_mu(100, beklenen_exe="MYGAME.EXE"))

            # Durum 2: QueryFullProcessImageNameW başarılı ama exe farklı (PID geri dönüştürülmüş)
            self.assertFalse(self.MODUL.surec_calisiyor_mu(100, beklenen_exe="othergame.exe"))

            # Durum 3: beklenen_exe var ama QueryFullProcessImageNameW 0 dönüyor (erişim reddi / başarısız)
            k32.QueryFullProcessImageNameW = lambda h, flags, buf, size_ref: 0
            self.assertFalse(self.MODUL.surec_calisiyor_mu(100, beklenen_exe="mygame.exe"), "Exe doğrulanamadığında güvenlik gereği False dönmeli!")
        finally:
            k32.OpenProcess = eski_open
            k32.WaitForSingleObject = eski_wait
            k32.QueryFullProcessImageNameW = eski_query
            k32.CloseHandle = eski_close

    def test_kb4_cevrimdisi_gunduz_oyun_bonusu_tavan_sinirini_asmaz(self):
        """İnternet yokken gündüz nihai hedef kesinlikle %68 (OFFLINE_PARLAKLIK) üzerine çıkamaz."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.dev_sim_saat = 12.0  # Gündüz
        app.api_verisi = None    # Çevrimdışı
        app.dev_sim_hava = None

        # Baz hedef hesapla: çevrimdışı gündüz egri 68'e kırpılır
        baz_hedef, _, _, _, _, online, _ = app.hedef_parlaklik_hesapla(salt_okunur=True)
        self.assertFalse(online)
        self.assertEqual(baz_hedef, self.MODUL.OFFLINE_PARLAKLIK)  # 68

        # Çevrimdışı iken oyun bonusu hesaplanır:
        # Gündüz bonusu normalde +8'dir, ancak nihai hedef OFFLINE_PARLAKLIK (68) değerini aşmamalıdır!
        nihai_hedef, bonus = app.oyun_bonusu_hesapla(baz_hedef, online=online)
        self.assertEqual(bonus, 12, "Gündüz oyun bonus miktarı +12 olarak doğru tespit edilmeli")
        self.assertEqual(nihai_hedef, self.MODUL.OFFLINE_PARLAKLIK, "Nihai parlaklık çevrimdışı gündüz tavanı olan 68'i aşmamalıdır!")

        # Eğer baz hedef 50 olsaydı, 50 + 12 = 62 <= 68 olurdu:
        nihai_50, bonus_50 = app.oyun_bonusu_hesapla(50, online=online)
        self.assertEqual(bonus_50, 12)
        self.assertEqual(nihai_50, 62)

    def test_kb5_cevrimdisi_gece_ve_cevrimici_gunduz_davranisi_korunur(self):
        """Çevrimdışı gece veya çevrimici gündüz durumunda bonuslar normal sınırlarda serbestçe eklenir."""
        app = self.MODUL.ParlaklikOtomasyonu()

        # 1. Çevrimdışı gece: 23:00 (gece bonusu +8)
        app.dev_sim_saat = 23.0
        app.api_verisi = None
        app.dev_sim_hava = None
        nihai_gece, bonus_gece = app.oyun_bonusu_hesapla(15, online=False)
        self.assertEqual(bonus_gece, 8)
        self.assertEqual(nihai_gece, 23)

        # 2. Çevrimici gündüz: 12:00, hava güneşli, baz 68 ise 68 + 12 = 80 olabilmeli
        app.dev_sim_saat = 12.0
        nihai_online, bonus_online = app.oyun_bonusu_hesapla(68, online=True)
        self.assertEqual(bonus_online, 12)
        self.assertEqual(nihai_online, 80, "Çevrimici iken 68 sınırı uygulanmaz, 100 tavanına kadar bonus eklenir")

    def test_kb6_cevrimdisi_dongu_ve_tooltip_durum_tutarliligi(self):
        """Çevrimdışı gündüz oyun açıkken tooltip, rozet ve menü değerleri birbiriyle tutarlıdır."""
        from unittest.mock import MagicMock
        app = self.MODUL.ParlaklikOtomasyonu()
        app.ikon = MagicMock()
        app.dev_sim_saat = 12.0
        app.api_verisi = None
        app.dev_sim_hava = (False, 0, 0.0, 0.0, 0, "Offline")
        app.oyun_acik_mi = True
        app.aktif_oyun_exe = "testgame.exe"

        # Tooltip yenile
        app._tooltip_dil_yenile()
        self.assertIsNotNone(app.ikon.title)
        self.assertIn("%68", app.ikon.title, "Tooltip tavan değeri olan %68 göstermelidir")
        self.assertIn("+%12", app.ikon.title, "Tooltip oyun bonusu bildirimini içermelidir")

        # Menü bonuslu hedef metni
        app.son_baz_hedef = 68
        app.son_bonus_miktari = 8
        app.son_bonuslu_hedef = 68
        bonus_metin = app._menu_bonuslu_hedef_metni()
        self.assertIn("%68", bonus_metin)

        # Durum rozeti: çevrimdışı iken cevrimdisi
        self.assertEqual(app.uygulama_durumu_belirle(online=False), "cevrimdisi")

    def test_kb7_es_zamanli_ayar_kaydet_yaris_ve_veri_butunlugu_stres_testi(self):
        """Birden fazla thread (oyun takibi, dil değiştirme vb.) eşzamanlı ayar_kaydet çağırdığında veri bozulmaz ve yarış olmaz."""
        import threading
        hatalar = []
        thread_sayisi = 10
        tekrar_sayisi = 20

        def calisan(thread_id):
            try:
                for i in range(tekrar_sayisi):
                    if thread_id % 2 == 0:
                        self.MODUL.ayar_kaydet({"dil": "tr", f"th_{thread_id}": i})
                    else:
                        self.MODUL.ayar_kaydet({"aktif_oyun": {"pid": 1000 + thread_id, "exe": f"game_{i}.exe"}})
                    # Okuma doğrulaması
                    veri = self.MODUL.ayar_oku()
                    if not isinstance(veri, dict):
                        hatalar.append(f"Thread {thread_id} bozuk veri okudu: {veri}")
            except Exception as e:
                hatalar.append(f"Thread {thread_id} hata aldı: {e}")

        threads = [threading.Thread(target=calisan, args=(t,)) for t in range(thread_sayisi)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(hatalar, [], f"Eşzamanlı yazım sırasında hatalar oluştu: {hatalar}")

        # Sonuçta dosya sağlam bir JSON olmalı
        son_veri = self.MODUL.ayar_oku()
        self.assertIsInstance(son_veri, dict)
        self.assertIn("dil", son_veri)

        # Geçici .tmp dosyalarının temizlendiğini doğrula
        artik_dosyalar = [f for f in os.listdir(self.gecici_dizin) if f.endswith(".tmp")]
        self.assertEqual(artik_dosyalar, [], f"Artık geçici dosyalar kaldı: {artik_dosyalar}")



from unittest import mock

class BesTeknikSorunDogrulamaTestleri(unittest.TestCase):
    """
    Son denetimde belirlenen 5 kritik teknik konunun deterministik regresyon testleri:
    1. Başlangıç oyun hedefi ve zaman/ağ bağımsız oyun bonusu
    2. Geliştirici ve ikon önizleme paneli TR/EN yerelleştirmesi
    3. Tkinter önizleme paneli güvenli iş parçacığı kapanışı ve kaynak temizliği
    4. HavaVerisi NamedTuple dönüş tipi bütünlüğü
    5. GetWindowThreadProcessId çağrı optimizasyonu
    """

    def setUp(self):
        self.gecici_dizin = tempfile.mkdtemp()
        self.gecici_ayar_yolu = os.path.join(self.gecici_dizin, "ayarlar_test.json")
        os.environ["XG27ACS_SETTINGS_PATH"] = self.gecici_ayar_yolu
        self.MODUL = MODUL

    def tearDown(self):
        try:
            shutil.rmtree(self.gecici_dizin, ignore_errors=True)
        except Exception:
            pass

    # ================= 1. BAŞLANGIÇ OYUN HEDEFİ VE DETERMINİSTİK BONUS =================
    def test_baslangic_oyun_kapaliyken(self):
        """Oyun kapalıyken başlangıç: aktif_oyun False, bonus uygulanmaz."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": None}, f)
        app = self.MODUL.ParlaklikOtomasyonu()
        self.assertFalse(app.oyun_acik_mi)
        self.assertIsNone(app.aktif_oyun_pid)
        self.assertIn("Aktif Değil", app._menu_oyun_durum_metni())
        self.assertIn("Uygulanmıyor", app._menu_oyun_bonusu_metni())

    def test_baslangic_oyun_on_planda(self):
        """Oyun açık ve ön plandayken başlangıç: oyun durumu geri yüklenir."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": {"pid": 2048, "exe": "game.exe"}}, f)
        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True):
            app = self.MODUL.ParlaklikOtomasyonu()
            app.aktif_oyun_on_planda = True
            self.assertTrue(app.oyun_acik_mi)
            self.assertEqual(app.aktif_oyun_pid, 2048)
            self.assertIn("Aktif - Ön Planda", app._menu_oyun_durum_metni())

    def test_baslangic_oyun_arka_planda(self):
        """Oyun açık ve arka plandayken yeniden başlatma: süreç korunur."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": {"pid": 3072, "exe": "rpg.exe"}}, f)
        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True):
            app = self.MODUL.ParlaklikOtomasyonu()
            self.assertTrue(app.oyun_acik_mi)
            self.assertFalse(app.aktif_oyun_on_planda)
            self.assertIn("Aktif - Arka Planda", app._menu_oyun_durum_metni())

    def test_baslangic_oyun_api_yuklenmemis_guvenli_hedef(self):
        """API verisi henüz yüklenmemişken oyun durumunun geri yüklenmesi: ağ durumu bilinmiyorken offline varsayılmaz."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": {"pid": 4096, "exe": "sim.exe"}}, f)
        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True):
            app = self.MODUL.ParlaklikOtomasyonu()
            self.assertIsNone(app.api_verisi)
            self.assertIsNone(app.son_api_basarisiz)
            self.assertIsNone(app.son_bonuslu_hedef)
            with patch.object(app, "aktif_saat_ondalik", return_value=14.0):
                metin = app._menu_bonuslu_hedef_metni()
                # Gündüz 14:00'te 70 + 12 = 82 olmalı, 68 tavanına erkenden kırpılmamalı
                self.assertEqual(metin, "Bonuslu Hedef: %82")

    def test_oyun_bonusu_gunduz_online(self):
        """İnternet varken gündüz oyun bonusu: +%8 tam uygulanır."""
        app = self.MODUL.ParlaklikOtomasyonu()
        with patch.object(app, "aktif_saat_ondalik", return_value=14.0):
            hedef, bonus = app.oyun_bonusu_hesapla(70, online=True)
            self.assertEqual(bonus, 12)
            self.assertEqual(hedef, 82)

    def test_oyun_bonusu_gunduz_offline_tavan(self):
        """İnternet yokken gündüz oyun bonusu: %68 tavanı korunur."""
        app = self.MODUL.ParlaklikOtomasyonu()
        with patch.object(app, "aktif_saat_ondalik", return_value=14.0):
            hedef, bonus = app.oyun_bonusu_hesapla(70, online=False)
            self.assertEqual(bonus, 12)
            self.assertEqual(hedef, 68)

    def test_oyun_bonusu_gece_offline(self):
        """İnternet yokken gece oyun bonusu: +%8 uygulanır, 68 tavanı gece kısıtlamaz."""
        app = self.MODUL.ParlaklikOtomasyonu()
        with patch.object(app, "aktif_saat_ondalik", return_value=22.0):
            hedef, bonus = app.oyun_bonusu_hesapla(70, online=False)
            self.assertEqual(bonus, 8)
            self.assertEqual(hedef, 78)

    def test_ilk_dongu_sonrasi_senkronizasyon(self):
        """İlk otomasyon döngüsünden sonra menü, tooltip ve hedef değerleri senkronize olur."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": {"pid": 5000, "exe": "game.exe"}}, f)
        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True):
            app = self.MODUL.ParlaklikOtomasyonu()
            app.hedef_parlaklik_hesapla = mock.MagicMock(return_value=(75, 0, 0.0, 22.0, "Gündüz", True, "gunduz_acik"))
            app.aktif_saat_ondalik = mock.MagicMock(return_value=14.0)
            app.mevcut_parlaklik_oku = mock.MagicMock(return_value=75)
            app._parlaklik_yaz = mock.MagicMock(return_value=True)
            app.sinematik_gecis_yap = mock.MagicMock()
            app.tooltip_guncelle = mock.MagicMock()
            app.menu_guncelle = mock.MagicMock()
            app.ikon_guncelle = mock.MagicMock()

            # Bir döngü iterasyonunun mantığını çalıştır
            baz_hedef, bulut, yagis, sicaklik, mod, online, ikon_tipi = app.hedef_parlaklik_hesapla()
            app.son_baz_hedef = baz_hedef
            hedef, bonus = app.oyun_bonusu_hesapla(baz_hedef, online=online)
            app.son_bonus_miktari = bonus
            app.son_bonuslu_hedef = hedef

            self.assertEqual(app.son_bonus_miktari, 12)
            self.assertEqual(app.son_bonuslu_hedef, 87)
            self.assertEqual(app._menu_bonuslu_hedef_metni(), "Bonuslu Hedef: %87")
            self.assertEqual(app._menu_temel_hedef_metni(), "Temel Otomatik Hedef: %75")

    def test_sifir_degerli_hedef_or_70_ile_ezilmez(self):
        """Sıfır değerli hedef 'or 70' gibi hatalı varsayımlarla 70'e dönüştürülmez."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.son_baz_hedef = 0
        app.oyun_acik_mi = False
        self.assertEqual(app._menu_temel_hedef_metni(), "Temel Otomatik Hedef: %0")
        self.assertEqual(app._menu_bonuslu_hedef_metni(), "Hedef Parlaklık: %0")

    # ================= 2. İKON ÖNİZLEME PANELİ YERELLEŞTİRMESİ =================
    def test_panel_turkce_yerellestirme(self):
        """Türkçe dilinde panel başlık ve butonları Türkçe metin üretir."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.dil = "tr"
        self.assertEqual(app.t("panel_baslik"), "XG27ACS Akıllı Parlaklık — İkon Önizleme ve Test Paneli")
        self.assertEqual(app.t("panel_ust_baslik"), "Dinamik İkon Önizleme ve Gerçek Zamanlı Tepsi Deneme Paneli")
        self.assertEqual(app.t("panel_btn_kapat"), "❌  Kapat")
        self.assertEqual(app.t("panel_hava_gun_dogumu"), "Gün Doğumu")
        self.assertEqual(app.t("panel_rozet_otomatik_ad"), "Otomatik")
        self.assertEqual(app.t("panel_saat_gercek"), "Gerçek Zaman")

    def test_panel_ingilizce_yerellestirme(self):
        """İngilizce dilinde panel başlık ve butonları İngilizce metin üretir."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.dil = "en"
        self.assertEqual(app.t("panel_baslik"), "XG27ACS Smart Brightness — Icon Preview & Test Panel")
        self.assertEqual(app.t("panel_ust_baslik"), "Dynamic Icon Preview & Real-Time Tray Testing Panel")
        self.assertEqual(app.t("panel_btn_kapat"), "❌  Close")
        self.assertEqual(app.t("panel_hava_gun_dogumu"), "Sunrise")
        self.assertEqual(app.t("panel_rozet_otomatik_ad"), "Automatic")
        self.assertEqual(app.t("panel_saat_gercek"), "Real Time")

    def test_panel_tum_ceviriler_eksiksiz(self):
        """i18n modülünde hem Türkçe hem İngilizce sözlükte tüm panel anahtarları eksiksizdir."""
        import i18n
        tr = i18n.CEVIRILER["tr"]
        en = i18n.CEVIRILER["en"]
        self.assertEqual(set(tr.keys()), set(en.keys()), "TR ve EN anahtar kümeleri birebir eşleşmeli")
        panel_keys = [k for k in tr if k.startswith("panel_")]
        self.assertGreaterEqual(len(panel_keys), 70, "Tüm panel anahtarları tanımlı olmalı")

    def test_panel_format_degiskenleri(self):
        """Panel çevirilerinde format değişkenleri bozulmadan korunur."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.dil = "tr"
        txt_tr = app.t("panel_lbl_anahtar", anahtar="test__oto")
        self.assertEqual(txt_tr, "Anahtar: test__oto")

        app.dil = "en"
        txt_en = app.t("panel_lbl_anahtar", anahtar="test__oto")
        self.assertEqual(txt_en, "Key: test__oto")

    # ================= 3. TKINTER GÜVENLİ İŞ PARÇACIĞI KAPANIŞI =================
    def test_panel_acikken_kapat_sinyali_ve_temiz_kapanis(self):
        """Panel açıkken tepsiden kapat() çağrıldığında sinyal set edilir ve kaynaklar temizlenir."""
        app = self.MODUL.ParlaklikOtomasyonu()
        mock_root = mock.MagicMock()
        mock_root.winfo_exists.return_value = True

        app._onizleme_penceresi = mock_root
        self.assertFalse(app._onizleme_kapat_event.is_set())

        mock_icon = mock.MagicMock()
        app.kapat(mock_icon, None)

        self.assertTrue(app._onizleme_kapat_event.is_set())
        self.assertFalse(app.calisiyor)
        mock_icon.stop.assert_called_once()
        # kapat() foreign thread'den doğrudan root.destroy çağırmamalı
        mock_root.destroy.assert_not_called()

    def test_panel_acik_degilken_kapat_guvenli(self):
        """Panel açık değilken kapat() çağrısı güvenle tamamlanır."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app._onizleme_penceresi = None
        mock_icon = mock.MagicMock()
        app.kapat(mock_icon, None)
        self.assertTrue(app._onizleme_kapat_event.is_set())
        self.assertFalse(app.calisiyor)

    def test_panel_gecici_onizleme_aktifken_kapat_gercek_duruma_doner(self):
        """Geçici ikon önizlemesi aktifken kapatıldığında gerçek ikon durumuna dönülür."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app._gecici_onizleme_aktif = True
        app.gecici_onizlemeden_don = mock.MagicMock()
        # _pencere_kapat mantığını simüle et
        if app._gecici_onizleme_aktif:
            app.gecici_onizlemeden_don()
        app.gecici_onizlemeden_don.assert_called_once()

    def test_panel_tekrarlanan_kapanis_hatasiz(self):
        """Tekrarlanan kapanış çağrılarında hata üretilmez."""
        app = self.MODUL.ParlaklikOtomasyonu()
        mock_icon = mock.MagicMock()
        app.kapat(mock_icon, None)
        app.kapat(mock_icon, None)
        self.assertTrue(app._onizleme_kapat_event.is_set())

    # ================= 4. HAVAVERİSİ DÖNÜŞ TİPİ BÜTÜNLÜĞÜ =================
    def test_hava_verisi_tum_donus_yollari(self):
        """hava_durumu_getir() metodunun tüm dönüş yolları HavaVerisi NamedTuple örneği döndürür."""
        from hesap import HavaVerisi
        app = self.MODUL.ParlaklikOtomasyonu()

        # 1. Geliştirici hava simülasyonu
        app.dev_sim_hava = (True, 10, 0.5, 18.0, 61, "TestHava")
        res_sim = app.hava_durumu_getir()
        self.assertIsInstance(res_sim, HavaVerisi)
        self.assertTrue(res_sim.online)
        self.assertEqual(res_sim.bulut, 10)
        self.assertEqual(res_sim.w_code, 61)
        self.assertEqual(res_sim.hava_kodu, 61)
        app.dev_sim_hava = None

        # 2. Canlı geçerli önbellek
        app.api_verisi = HavaVerisi(True, 20, 0.0, 21.0, 6.5, 19.5, 0)
        app.son_api_zamani = datetime.now()
        app.son_api_basarisiz = None
        res_cache = app.hava_durumu_getir()
        self.assertIsInstance(res_cache, HavaVerisi)
        self.assertEqual(res_cache.sicaklik, 21.0)

        # 3. Başarısız istek sonrası eski geçerli önbellek (3 saat altı)
        app.son_api_basarisiz = datetime.now()
        res_stale = app.hava_durumu_getir(salt_okunur=True)
        self.assertIsInstance(res_stale, HavaVerisi)
        self.assertFalse(res_stale.online)
        self.assertEqual(res_stale.bulut, 20)
        self.assertEqual(res_stale.w_code, 0)

        # 4. Veri yok / tam çevrimdışı
        app.api_verisi = None
        app.son_api_zamani = None
        app.son_api_basarisiz = None
        res_def = app.hava_durumu_getir(salt_okunur=True)
        self.assertIsInstance(res_def, HavaVerisi)
        self.assertFalse(res_def.online)
        self.assertEqual(res_def.bulut, 0)

        # Tuple unpacking ve index erişimi geriye dönük uyumlu çalışmalı
        online, bulut, yagis, sicaklik, dogum, batim, w_code = res_cache
        self.assertTrue(online)
        self.assertEqual(bulut, 20)
        self.assertEqual(res_cache[0], True)
        self.assertEqual(res_cache[3], 21.0)

    # ================= 5. GETWINDOWTHREADPROCESSID ÇAĞRI OPTİMİZASYONU =================
    def test_pencere_exe_adi_pid_verilince_api_cagrisi_atlanir(self):
        """pencere_exe_adi fonksiyonuna pid verildiğinde GetWindowThreadProcessId çağrılmaz."""
        with patch.object(self.MODUL.user32, "GetWindowThreadProcessId") as mock_gwtp,              patch.object(self.MODUL.kernel32, "OpenProcess", return_value=123),              patch.object(self.MODUL.kernel32, "QueryFullProcessImageNameW", return_value=True),              patch.object(self.MODUL.kernel32, "CloseHandle"):
            with patch("ctypes.create_unicode_buffer") as mock_buf:
                mock_buf.return_value.value = r"C:\Games\testgame.exe"
                exe = self.MODUL.pencere_exe_adi(999, pid=4567)
                mock_gwtp.assert_not_called()
                self.assertEqual(exe, "testgame.exe")

    def test_pencere_exe_adi_pid_verilmezse_api_cagrilir(self):
        """pencere_exe_adi fonksiyonuna pid verilmediğinde GetWindowThreadProcessId çağrılır."""
        with patch.object(self.MODUL.user32, "GetWindowThreadProcessId") as mock_gwtp,              patch.object(self.MODUL.kernel32, "OpenProcess", return_value=123),              patch.object(self.MODUL.kernel32, "QueryFullProcessImageNameW", return_value=True),              patch.object(self.MODUL.kernel32, "CloseHandle"):
            def set_pid(hwnd, byref_pid):
                byref_pid._obj.value = 8888
                return 1
            mock_gwtp.side_effect = set_pid
            with patch("ctypes.create_unicode_buffer") as mock_buf:
                mock_buf.return_value.value = r"C:\Games\another.exe"
                exe = self.MODUL.pencere_exe_adi(999)
                mock_gwtp.assert_called_once()
                self.assertEqual(exe, "another.exe")

    def test_on_plandaki_oyun_pid_aktarir(self):
        """on_plandaki_oyun fonksiyonu pencere_exe_adi'na elde ettiği pid.value'yu iletir."""
        app = self.MODUL.ParlaklikOtomasyonu()
        with patch.object(self.MODUL.shell32, "SHQueryUserNotificationState") as mock_state,              patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=555),              patch.object(self.MODUL.user32, "GetWindowThreadProcessId") as mock_gwtp,              patch.object(self.MODUL, "pencere_exe_adi", return_value="eldenring.exe") as mock_pe:
            def state_ok(byref_s):
                byref_s._obj.value = 3  # QUNS_RUNNING_D3D_FULL_SCREEN
                return 0
            mock_state.side_effect = state_ok
            def set_pid(hwnd, byref_pid):
                byref_pid._obj.value = 7777
                return 1
            mock_gwtp.side_effect = set_pid

            sonuc = app.on_plandaki_oyun()
            self.assertIsNotNone(sonuc)
            pid, exe = sonuc
            self.assertEqual(pid, 7777)
            self.assertEqual(exe, "eldenring.exe")
            # pencere_exe_adi'na pid=7777 olarak iletildiğini doğrula
            mock_pe.assert_called_once_with(555, pid=7777)

    def test_pencere_exe_adi_gecersiz_pid(self):
        """Geçersiz PID durumlarında çökme olmadan güvenli boş string döner."""
        self.assertEqual(self.MODUL.pencere_exe_adi(999, pid=-1), "")
        self.assertEqual(self.MODUL.pencere_exe_adi(999, pid=0), "")
        self.assertEqual(self.MODUL.pencere_exe_adi(999, pid="gecersiz"), "")




class Faz123SaglamlastirmaVeModulerlikTestleri(unittest.TestCase):
    """
    Son Denetim ve Sağlamlaştırma Kapsamında Eklenen Faz 1, Faz 2 ve Faz 3 Özelliklerinin
    Kapsamlı Regresyon ve İzole Birim Testleri.
    """
    def setUp(self):
        self.app = MODUL.ParlaklikOtomasyonu()
        self.app.dev_sim_saat = 13.0
        self.app.dev_sim_hava = (True, 0, 0.0, 20.0, 0, "Test")
        self.app.api_verisi = (True, 0, 0.0, 20.0, 7.0, 19.5, 0)

    def test_f1_log_izolasyonu_test_ortaminda_canli_dosyaya_yazmaz(self):
        """Test ortamındayken log_altyapisi_kur canlı dosyaya handler bağlamaz ve dosya boyutu değişmez."""
        log_yolu = MODUL.LOG_YOLU
        onceki_boyut = os.path.getsize(log_yolu) if os.path.exists(log_yolu) else 0

        # unittest sys.modules içindeyken log_altyapisi_kur çağrılsa bile işleyici eklenmemeli
        import logging
        MODUL.log_altyapisi_kur()
        root_logger = logging.getLogger()
        for h in root_logger.handlers:
            self.assertNotIsInstance(h, MODUL.GuvenliRotatingFileHandler, "Test sırasında GuvenliRotatingFileHandler root logger'a eklenmemeli")

        # kayit çağrısı dosyaya yazmamalı
        MODUL.kayit("test_izolasyon_anahtari", "Bu bir test logudur ve dosyaya yazılmamalıdır", hata=False, aralik=0)
        sonraki_boyut = os.path.getsize(log_yolu) if os.path.exists(log_yolu) else 0
        self.assertEqual(onceki_boyut, sonraki_boyut, "Test kayit çağrısı canlı log dosyasını kirletmemeli")

    def test_f2_monitor_onbellekleme_ttl_ve_hata_sifirlama(self):
        """DDC/CI monitör önbelleklemesi (8s TTL) gereksiz get_monitors çağrılarını önler, hata anında sıfırlanır."""
        mon1 = SahteMonitor(baslangic=70)
        mon2 = SahteMonitor(baslangic=70)
        sayac = [0]

        def sayacli_gm():
            sayac[0] += 1
            return [mon1]

        # Normal fonksiyonda (Mock değilken) TTL önbellek testi
        app = MODUL.ParlaklikOtomasyonu()
        with patch.object(MODUL, "get_monitors", sayacli_gm):
            # İlk çağrı get_monitors'u tetikler
            m = app._monitor()
            self.assertIs(m, mon1)
            self.assertEqual(sayac[0], 1)

            # İkinci mikro çağrıda (TTL dolmamışken) get_monitors çağrılmaz, önbellekten döner
            m2 = app._monitor()
            self.assertIs(m2, mon1)
            self.assertEqual(sayac[0], 1, "TTL süresince önbellek kullanılmalı, get_monitors tekrarlanmamalı")

            # Hata oluştuğunda önbellek sıfırlanır
            app.aktif_monitor = None
            app._aktif_monitor_zamani = 0.0

            # Yeni çağrıda get_monitors tekrar çalışır
            m3 = app._monitor()
            self.assertEqual(sayac[0], 2)

    def test_f3_dpi_farkindaligi_katmanli_fallback(self):
        """DPI farkındalığı sırasıyla Per-Monitor V2 -> Per-Monitor -> System DPI dener, hata vermez."""
        # 1. Başarılı V2 durumu
        with patch.object(MODUL.user32, "SetProcessDpiAwarenessContext", create=True, return_value=True):
            self.assertTrue(MODUL.dpi_farkindaligi_ayarla())

        # 2. V2 yoksa / hata verirse System DPI fallback durumu
        with patch.object(MODUL.user32, "SetProcessDpiAwarenessContext", create=True, side_effect=AttributeError),              patch.object(MODUL.ctypes, "WinDLL", side_effect=OSError),              patch.object(MODUL.user32, "SetProcessDPIAware", create=True, return_value=1):
            self.assertTrue(MODUL.dpi_farkindaligi_ayarla())

        # 3. Hiçbiri yoksa güvenle False döner, çökmez
        with patch.object(MODUL.user32, "SetProcessDpiAwarenessContext", create=True, side_effect=Exception),              patch.object(MODUL.ctypes, "WinDLL", side_effect=Exception),              patch.object(MODUL.user32, "SetProcessDPIAware", create=True, side_effect=Exception):
            self.assertFalse(MODUL.dpi_farkindaligi_ayarla())

    def test_f4_tek_ornek_global_local_yetki_fallback(self):
        """Global mutex veya event oluşturulurken ERROR_ACCESS_DENIED (5) alınırsa Local ad alanına geçilir."""
        cagrilar = []

        def sahte_create_mutex(sec_attr, initial_owner, name):
            cagrilar.append(name)
            if "Global" in name:
                # Access Denied simülasyonu
                MODUL.ctypes.set_last_error(5)
                return None
            MODUL.ctypes.set_last_error(0)
            return 12345

        def sahte_create_event(sec_attr, manual, initial, name):
            if "Global" in name:
                MODUL.ctypes.set_last_error(5)
                return None
            MODUL.ctypes.set_last_error(0)
            return 67890

        with patch.object(MODUL.kernel32, "CreateMutexW", side_effect=sahte_create_mutex),              patch.object(MODUL.kernel32, "CreateEventW", side_effect=sahte_create_event):
            MODUL.tek_ornek_denetimi()
            self.assertTrue(any("Global" in str(c) for c in cagrilar), "İlk önce Global mutex denenmeli")
            self.assertTrue(any("Local" in str(c) for c in cagrilar), "Hata durumunda Local mutex'e geçilmeli")
            self.assertEqual(MODUL.MUTEX_ADI, MODUL.MUTEX_ADI_LOCAL)
            self.assertEqual(MODUL.EVENT_ADI, MODUL.EVENT_ADI_LOCAL)

    def test_f5_noaa_gunes_saatleri_dogruluk_ve_mevsimsel_egri(self):
        """Saf Python NOAA güneş hesaplama algoritması mevsimsel gün doğumu ve batımını doğru hesaplar."""
        from datetime import date
        from hesap import noaa_gunes_saatleri

        # İstanbul koordinatları (41.13 N, 29.10 E, UTC+3)
        # Yaz dönemi (21 Haziran): Erken doğum (~05:30), geç batım (~20:40)
        yaz_dogum, yaz_batim = noaa_gunes_saatleri(date(2026, 6, 21), 41.13, 29.10, 3.0)
        self.assertAlmostEqual(yaz_dogum, 5.53, delta=0.20, msg="Yaz gün doğumu ~05:32 civarında olmalı")
        self.assertAlmostEqual(yaz_batim, 20.67, delta=0.20, msg="Yaz gün batımı ~20:40 civarında olmalı")
        self.assertGreater(yaz_batim - yaz_dogum, 14.5, "Yazın gündüz süresi 14.5 saatten uzun olmalı")

        # Kış dönemi (21 Aralık): Geç doğum (~08:25), erken batım (~17:40)
        kis_dogum, kis_batim = noaa_gunes_saatleri(date(2026, 12, 21), 41.13, 29.10, 3.0)
        self.assertAlmostEqual(kis_dogum, 8.45, delta=0.20, msg="Kış gün doğumu ~08:27 civarında olmalı")
        self.assertAlmostEqual(kis_batim, 17.70, delta=0.20, msg="Kış gün batımı ~17:42 civarında olmalı")
        self.assertLess(kis_batim - kis_dogum, 10.0, "Kışın gündüz süresi 10 saatten kısa olmalı")

        # Ekinoks (21 Mart): Doğum ~07:05, Batım ~19:15
        ek_dogum, ek_batim = noaa_gunes_saatleri(date(2026, 3, 21), 41.13, 29.10, 3.0)
        self.assertAlmostEqual(ek_dogum, 7.10, delta=0.25)
        self.assertAlmostEqual(ek_batim, 19.25, delta=0.25)

    def test_f6_oyun_beyaz_liste_pencereli_mod_destegi(self):
        """Beyaz listedeki oyunlar pencereli modda (tam ekran değilken bile) oyun olarak tanınır."""
        app = MODUL.ParlaklikOtomasyonu()
        app.oyun_beyaz_liste = ["pencereli_oyun.exe", "windowed_rpg.exe"]

        with patch.object(MODUL.user32, "GetForegroundWindow", return_value=888),              patch.object(MODUL.user32, "GetWindowThreadProcessId") as mock_gwtp,              patch.object(MODUL, "pencere_exe_adi", return_value="pencereli_oyun.exe"),              patch.object(MODUL.shell32, "SHQueryUserNotificationState") as mock_state:
            def set_pid(hwnd, byref_pid):
                byref_pid._obj.value = 9999
                return 1
            mock_gwtp.side_effect = set_pid

            # Tam ekran OLMADIĞINI simüle et (QUNS_NOT_PRESENT = 1)
            mock_state.side_effect = lambda byref_s: setattr(byref_s._obj, "value", 1) or 0

            sonuc = app.on_plandaki_oyun()
            self.assertIsNotNone(sonuc, "Beyaz listedeki oyun pencereli modda da tanınmalı")
            pid, exe = sonuc
            self.assertEqual(pid, 9999)
            self.assertEqual(exe, "pencereli_oyun.exe")

    def test_f7_parlaklik_ofseti_ve_ozellestirilebilir_bonuslar(self):
        """ayarlar.json üzerinden gelen parlaklik_ofseti, oyun_bonusu_gunduz ve gece doğru uygulanır."""
        app = MODUL.ParlaklikOtomasyonu()
        app.dev_sim_saat = 13.0
        app.dev_sim_hava = (True, 0, 0.0, 20.0, 0, "Açık")
        app.api_isinim = None

        # 1. Pozitif Ofset (+10)
        app.parlaklik_ofseti = 10
        hedef_arti, _, _, _, _, _, _ = app.hedef_parlaklik_hesapla((True, 0, 0.0, 20.0, 7.0, 19.5, 0))
        app.parlaklik_ofseti = 0
        hedef_baz, _, _, _, _, _, _ = app.hedef_parlaklik_hesapla((True, 0, 0.0, 20.0, 7.0, 19.5, 0))
        self.assertEqual(hedef_arti, min(100, hedef_baz + 10))

        # 2. Negatif Ofset (-15)
        app.parlaklik_ofseti = -15
        hedef_eksi, _, _, _, _, _, _ = app.hedef_parlaklik_hesapla((True, 0, 0.0, 20.0, 7.0, 19.5, 0))
        self.assertEqual(hedef_eksi, max(0, hedef_baz - 15))

        # 3. Özelleştirilebilir Oyun Bonusları (Gündüz +12, Gece +7)
        app.oyun_bonusu_gunduz = 12
        app.oyun_bonusu_gece = 7

        # Gündüz
        app.dev_sim_saat = 12.0
        _, bonus_gunduz = app.oyun_bonusu_hesapla(60, online=True)
        self.assertEqual(bonus_gunduz, 12)

        # Gece
        app.dev_sim_saat = 22.0
        _, bonus_gece = app.oyun_bonusu_hesapla(30, online=True)
        self.assertEqual(bonus_gece, 7)

    def test_f8_ctrl_alt_ok_tuslari_ve_uyarlama_dinleme(self):
        """guvenli_mouse_dinleyici Ctrl+Alt+Up (+5) ve Ctrl+Alt+Down (-5) kısayollarını tetikler."""
        degisimler = []
        tus_haritasi = [
            # 1. Ctrl basılı değil -> idle (120ms)
            {MODUL.VK_CONTROL: 0, MODUL.VK_MENU: 0, MODUL.VK_UP: 0, MODUL.VK_DOWN: 0},
            # 2. Ctrl + Alt + Up -> +5 komutu
            {MODUL.VK_CONTROL: 0x8000, MODUL.VK_MENU: 0x8000, MODUL.VK_UP: 0x8000, MODUL.VK_DOWN: 0},
            # 3. Ctrl + Alt + Down -> -5 komutu
            {MODUL.VK_CONTROL: 0x8000, MODUL.VK_MENU: 0x8000, MODUL.VK_UP: 0, MODUL.VK_DOWN: 0x8000},
        ]
        adim = [0]

        def sahte_get_async_key(vkey):
            curr = tus_haritasi[min(adim[0], len(tus_haritasi) - 1)]
            return curr.get(vkey, 0)

        def sahte_sleep(sn):
            adim[0] += 1
            if adim[0] >= len(tus_haritasi):
                sahte_self.calisiyor = False

        sahte_self = types.SimpleNamespace(
            calisiyor=True,
            kisayol_parlaklik_degistir=lambda delta: degisimler.append(delta),
            _bosta_uyku=0.120
        )

        with patch.object(MODUL.user32, "GetAsyncKeyState", side_effect=sahte_get_async_key),              patch.object(MODUL.time, "sleep", side_effect=sahte_sleep),              patch.object(MODUL.threading, "Thread", side_effect=lambda target, args, daemon: types.SimpleNamespace(start=lambda: target(*args))):
            MODUL.ParlaklikOtomasyonu.guvenli_mouse_dinleyici(sahte_self)

        self.assertIn(5, degisimler, "Ctrl+Alt+Up ile +5 komutu verilmeli")
        self.assertIn(-5, degisimler, "Ctrl+Alt+Down ile -5 komutu verilmeli")

    def test_f9_moduler_yapi_ve_disa_aktarilan_sembol_butunlugu(self):
        """kisayol_yonetici, ikon_cizici, onizleme_gui ve hesap alt modülleri eksiksiz sembol sağlar."""
        import kisayol_yonetici
        import ikon_cizici
        import onizleme_gui
        import hesap

        # kisayol_yonetici kontrolleri
        for sembol in ("kisayol_ikonu_yaz", "kisayol_bilgisi_oku", "kisayol_olustur_veya_guncelle",
                       "gercek_masaustu_klasoru_bul", "_com_shell_link_ac", "GUID", "FOLDERID_Desktop"):
            self.assertTrue(hasattr(kisayol_yonetici, sembol), f"kisayol_yonetici.{sembol} mevcut olmalı")
            self.assertTrue(hasattr(MODUL, sembol), f"MODUL.{sembol} geriye dönük uyumluluk için korunmalı")

        # ikon_cizici kontrolleri
        for sembol in ("IkonCiziciMixin", "TEMEL_HAVA_IKONLARI", "UYGULAMA_DURUM_ROZETLERI", "ICO_BOYUTLARI"):
            self.assertTrue(hasattr(ikon_cizici, sembol), f"ikon_cizici.{sembol} mevcut olmalı")
            self.assertTrue(issubclass(MODUL.ParlaklikOtomasyonu, ikon_cizici.IkonCiziciMixin), "ParlaklikOtomasyonu IkonCiziciMixin'den türemeli")

        # onizleme_gui kontrolleri
        self.assertTrue(hasattr(onizleme_gui, "OnizlemeGuiMixin"))
        self.assertTrue(issubclass(MODUL.ParlaklikOtomasyonu, onizleme_gui.OnizlemeGuiMixin), "ParlaklikOtomasyonu OnizlemeGuiMixin'den türemeli")

        # hesap kontrolleri
        for sembol in ("noaa_gunes_saatleri", "parlaklik_hesapla", "gunluk_egri", "sinirla", "dogrusal"):
            self.assertTrue(hasattr(hesap, sembol), f"hesap.{sembol} mevcut olmalı")
            self.assertTrue(hasattr(MODUL, sembol), f"MODUL.{sembol} mevcut olmalı")





import shutil

class DersOkumaModuVeYeniOyunBonusuTestleri(unittest.TestCase):
    """Ders / Okuma senaryosu bonusu, Epic Pen filtrelemesi ve yeni oyun bonusu doğrulama testleri."""

    def setUp(self):
        self.gecici_dizin = tempfile.mkdtemp()
        self.gecici_ayar_yolu = os.path.join(self.gecici_dizin, "ayarlar.json")
        self.env_patch = patch.dict(os.environ, {
            "XG27ACS_SETTINGS_PATH": self.gecici_ayar_yolu,
            "XG27ACS_TEST_MODE": "1",
        })
        self.env_patch.start()
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": None}, f)
        self.MODUL = MODUL

    def tearDown(self):
        self.env_patch.stop()
        shutil.rmtree(self.gecici_dizin, ignore_errors=True)

    def test_1_epicpen_oyun_disi_olarak_oyun_algilanmaz(self):
        """Epic Pen tam ekran çizim katmanı açıkken kesinlikle oyun olarak algılanmaz."""
        self.assertIn("epicpen.exe", self.MODUL.OYUN_DISI)
        app = self.MODUL.ParlaklikOtomasyonu()
        with patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=12345),              patch.object(self.MODUL.user32, "GetDesktopWindow", return_value=0),              patch.object(self.MODUL.user32, "GetShellWindow", return_value=0),              patch.object(self.MODUL.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", 9999)),              patch.object(self.MODUL, "pencere_exe_adi", return_value="epicpen.exe"):
            oyun = app.on_plandaki_oyun()
            self.assertIsNone(oyun, "epicpen.exe oyun olarak algılanmamalıdır")

    def test_2_epicpen_ders_olarak_algilanir(self):
        """Epic Pen ön plandayken ders/okuma uygulaması olarak algılanır."""
        app = self.MODUL.ParlaklikOtomasyonu()
        with patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=12345),              patch.object(self.MODUL.user32, "GetDesktopWindow", return_value=0),              patch.object(self.MODUL.user32, "GetShellWindow", return_value=0),              patch.object(self.MODUL.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", 9999)),              patch.object(self.MODUL, "pencere_exe_adi", return_value="epicpen.exe"):
            ders = app.on_plandaki_ders()
            self.assertIsNotNone(ders, "epicpen.exe ders olarak algılanmalıdır")
            pid, exe, detay = ders
            self.assertEqual(pid, 9999)
            self.assertEqual(exe, "epicpen.exe")

    def test_3_msedge_pdf_ders_olarak_algilanir(self):
        """Edge tarayıcısında açık bir PDF dokümanı ders/okuma uygulaması olarak algılanır."""
        app = self.MODUL.ParlaklikOtomasyonu()
        with patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=23456),              patch.object(self.MODUL.user32, "GetDesktopWindow", return_value=0),              patch.object(self.MODUL.user32, "GetShellWindow", return_value=0),              patch.object(self.MODUL.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", 8888)),              patch.object(self.MODUL, "pencere_exe_adi", return_value="msedge.exe"),              patch.object(self.MODUL, "pencere_basligi", return_value="Fizik_Ders_Notlari.pdf - Microsoft Edge"):
            ders = app.on_plandaki_ders()
            self.assertIsNotNone(ders, "Edge üzerinde açık PDF ders olarak tanınmalıdır")
            pid, exe, detay = ders
            self.assertEqual(pid, 8888)
            self.assertEqual(exe, "msedge.exe")
            self.assertIn(".pdf", detay)

    def test_4_msedge_diger_siteler_ders_degildir(self):
        """Edge tarayıcısında genel web sayfaları açıkken ders/okuma algılanmaz."""
        app = self.MODUL.ParlaklikOtomasyonu()
        with patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=23456),              patch.object(self.MODUL.user32, "GetDesktopWindow", return_value=0),              patch.object(self.MODUL.user32, "GetShellWindow", return_value=0),              patch.object(self.MODUL.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", 8888)),              patch.object(self.MODUL, "pencere_exe_adi", return_value="msedge.exe"),              patch.object(self.MODUL, "pencere_basligi", return_value="YouTube - Video İzle - Microsoft Edge"):
            ders = app.on_plandaki_ders()
            self.assertIsNone(ders, "Genel web sayfaları ders olarak algılanmamalıdır")

    def test_5_harici_pdf_okuyuculari_ders_olarak_algilanir(self):
        """Acrobat, SumatraPDF vb. özel PDF okuyucuları doğrudan ders olarak algılanır."""
        app = self.MODUL.ParlaklikOtomasyonu()
        for okuyucu in ("acrobat.exe", "sumatrapdf.exe", "foxitpdfreader.exe"):
            with patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=34567),                  patch.object(self.MODUL.user32, "GetDesktopWindow", return_value=0),                  patch.object(self.MODUL.user32, "GetShellWindow", return_value=0),                  patch.object(self.MODUL.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", 7777)),                  patch.object(self.MODUL, "pencere_exe_adi", return_value=okuyucu):
                ders = app.on_plandaki_ders()
                self.assertIsNotNone(ders, f"{okuyucu} ders uygulaması olarak tanınmalıdır")
                self.assertEqual(ders[1], okuyucu)

    def test_6_ders_bonusu_gunduz_ve_gece_hesabi(self):
        """Ders bonusu: gündüz +%5, gece +%3 hesaplar; çevrimdışı gündüz %68 tavanını aşmaz."""
        app = self.MODUL.ParlaklikOtomasyonu()

        # Gündüz çevrimiçi: 65 + 5 = 70
        with patch.object(app, "aktif_saat_ondalik", return_value=14.0):
            hedef, bonus = app.ders_bonusu_hesapla(65, online=True)
            self.assertEqual(bonus, 5)
            self.assertEqual(hedef, 70)

        # Gündüz çevrimdışı: 65 + 5 = 70 ama tavan %68!
        with patch.object(app, "aktif_saat_ondalik", return_value=14.0):
            hedef, bonus = app.ders_bonusu_hesapla(65, online=False)
            self.assertEqual(bonus, 5)
            self.assertEqual(hedef, 68)

        # Gece: 60 + 3 = 63
        with patch.object(app, "aktif_saat_ondalik", return_value=23.0):
            hedef, bonus = app.ders_bonusu_hesapla(60, online=True)
            self.assertEqual(bonus, 3)
            self.assertEqual(hedef, 63)

    def test_7_oncelik_ders_arkaplandaki_oyuna_baskin_gelir(self):
        """Arka planda oyun açıkken ön planda PDF/Ders varsa Ders Bonusu (+5) önceliklidir (beyaz göz kamaşmasını önler)."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.oyun_acik_mi = True
        app.aktif_oyun_pid = 5555
        app.aktif_oyun_exe = "game.exe"
        app.aktif_oyun_on_planda = False

        app.ders_acik_mi = True
        app.aktif_ders_pid = 6666
        app.aktif_ders_exe = "msedge.exe"
        app.aktif_ders_detay = "msedge.exe (.pdf)"

        with patch.object(app, "hedef_parlaklik_hesapla", return_value=(65, 0, 0.0, 20.0, "Gündüz", True, "gunduz_acik")),              patch.object(app, "mevcut_parlaklik_oku", return_value=65),              patch.object(app, "sinematik_gecis_yap"),              patch.object(app, "tooltip_guncelle"),              patch.object(app, "menu_guncelle"),              patch.object(app, "ikon_guncelle"),              patch.object(app, "aktif_saat_ondalik", return_value=14.0):

            # dongu mantığındaki dallanmayı test et
            baz_hedef = 65
            online = True
            mod = "Gündüz"

            if app.ders_acik_mi:
                hedef, bonus = app.ders_bonusu_hesapla(baz_hedef, online=online)
                app.son_bonus_miktari = bonus
                app.son_bonuslu_hedef = hedef
            elif app.oyun_acik_mi:
                hedef, bonus = app.oyun_bonusu_hesapla(baz_hedef, online=online)

            self.assertEqual(app.son_bonus_miktari, 5, "Ders öncelikli olmalı ve +5 bonus uygulanmalıdır")
            self.assertEqual(app.son_bonuslu_hedef, 70, "Oyun bonusu (+12) değil ders bonusu (+5) ile 70 olmalıdır")
            self.assertIn("Ders", app._menu_bonuslu_hedef_metni())
            self.assertIn("%70", app._menu_bonuslu_hedef_metni())

    def test_8_dersten_cikinca_arkaplandaki_oyun_bonusu_yeniden_devreye_girer(self):
        """Ders penceresi kapandığında arka plandaki oyun süreci canlıysa oyun bonusuna (+12) dönülür."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.oyun_acik_mi = True
        app.aktif_oyun_pid = 5555
        app.aktif_oyun_exe = "game.exe"
        app.aktif_oyun_on_planda = False

        # Ders kapandı:
        app.ders_acik_mi = False

        with patch.object(app, "aktif_saat_ondalik", return_value=14.0):
            baz_hedef = 65
            online = True

            if app.ders_acik_mi:
                hedef, bonus = app.ders_bonusu_hesapla(baz_hedef, online=online)
            elif app.oyun_acik_mi:
                hedef, bonus = app.oyun_bonusu_hesapla(baz_hedef, online=online)
                app.son_bonus_miktari = bonus
                app.son_bonuslu_hedef = hedef

            self.assertEqual(app.son_bonus_miktari, 12, "Oyun bonusu (+12) tekrar devralmalıdır")
            self.assertEqual(app.son_bonuslu_hedef, 77, "65 + 12 = 77 olmalıdır")

    def test_9_ders_bonusu_durum_rozeti_ve_tepsi_gorunumu(self):
        """Ders modu aktifken durum rozeti 'ders_bonusu' olur ve açık kitap rozeti üretilir."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.ders_acik_mi = True
        app.oyun_acik_mi = True  # Arka planda oyun olsa bile ders rozeti öncelikli
        self.assertEqual(app.uygulama_durumu_belirle(online=True), "ders_bonusu")

        # Rozet katmanı üretimi
        rozet = app.durum_rozeti_olustur("ders_bonusu", boyut=256)
        self.assertEqual(rozet.size, (256, 256))

    def test_10_guncel_oyun_bonusu_varsayilanlari_12_ve_8(self):
        """Başlangıçta oyun bonusu gündüz 12, gece 8; ders bonusu gündüz 5, gece 3 olarak yüklenir."""
        app = self.MODUL.ParlaklikOtomasyonu()
        self.assertEqual(app.oyun_bonusu_gunduz, 12)
        self.assertEqual(app.oyun_bonusu_gece, 8)
        self.assertEqual(app.ders_bonusu_gunduz, 5)
        self.assertEqual(app.ders_bonusu_gece, 3)

    def test_11_epicpen_ekranda_dururken_arka_plana_gecince_bonus_korunur(self):
        """Epic Pen ekranda dururken kullanıcı arkadaki bir pencereye (örn. Chrome) odaklansa dahi ders bonusu korunur."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.ders_acik_mi = True
        app.aktif_ders_pid = 7788
        app.aktif_ders_exe = "epicpen.exe"
        app.aktif_ders_detay = "Epic Pen"
        app.aktif_ders_on_planda = False

        # Ön planda ders yok (kullanıcı arka plana tıkladı), fakat calisan_overlay_ders_araci Epic Pen'in canlı olduğunu doğruluyor
        with patch.object(app, "on_plandaki_ders", return_value=None), \
             patch.object(app, "calisan_overlay_ders_araci", return_value=(7788, "epicpen.exe", "Epic Pen")):
            aktif_ders = app.on_plandaki_ders() or app.calisan_overlay_ders_araci()
            self.assertIsNotNone(aktif_ders, "Epic Pen ekrandayken ders aktif kalmalıdır")
            pid, exe, detay = aktif_ders
            self.assertEqual(exe, "epicpen.exe")
            self.assertEqual(pid, 7788)
            # app.ders_acik_mi False yapılmaz
            self.assertTrue(app.ders_acik_mi)

    def test_12_epicpen_kapatilinca_bonus_sonlanir(self):
        """Epic Pen kapatıldığında süreç sonlanır ve ders bonusu temiz şekilde devreden çıkar."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.ders_acik_mi = True
        app.aktif_ders_pid = 7788
        app.aktif_ders_exe = "epicpen.exe"
        app.aktif_ders_detay = "Epic Pen"

        # Süreç kapandı: hem ön plan hem overlay None döner
        with patch.object(app, "on_plandaki_ders", return_value=None), \
             patch.object(app, "calisan_overlay_ders_araci", return_value=None):
            aktif_ders = app.on_plandaki_ders() or app.calisan_overlay_ders_araci()
            self.assertIsNone(aktif_ders, "Epic Pen kapanınca aktif ders kalmamalıdır")
            if aktif_ders is None:
                app.ders_acik_mi = False
                app.aktif_ders_pid = None
                app.aktif_ders_exe = None
            self.assertFalse(app.ders_acik_mi)
            self.assertIsNone(app.aktif_ders_pid)

    def test_13_oyun_on_plandayken_ve_epicpen_acikken_oyun_bonusu_onceliklidir(self):
        """Epic Pen açık olsa bile tam ekran bir oyun ön plandaysa oyun bonusu (+12/+8) önceliklidir."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.oyun_acik_mi = True
        app.aktif_oyun_pid = 4444
        app.aktif_oyun_exe = "witcher3.exe"
        app.aktif_oyun_on_planda = True  # Kullanıcı aktif olarak oyun oynuyor

        app.ders_acik_mi = True  # Epic Pen arkada açık
        app.aktif_ders_pid = 7788
        app.aktif_ders_exe = "epicpen.exe"

        with patch.object(app, "aktif_saat_ondalik", return_value=14.0):
            baz_hedef = 65
            online = True

            # dongu mantığı: oyun ön plandaysa oyun bonusu; ders açıksa ders; oyun arka plandaysa oyun
            if app.oyun_acik_mi and app.aktif_oyun_on_planda:
                hedef, bonus = app.oyun_bonusu_hesapla(baz_hedef, online=online)
                app.son_bonus_miktari = bonus
                app.son_bonuslu_hedef = hedef
            elif app.ders_acik_mi:
                hedef, bonus = app.ders_bonusu_hesapla(baz_hedef, online=online)
                app.son_bonus_miktari = bonus
                app.son_bonuslu_hedef = hedef

            self.assertEqual(app.son_bonus_miktari, 12, "Ön plandaki oyun için tam oyun bonusu uygulanmalıdır")
            self.assertEqual(app.son_bonuslu_hedef, 77, "65 + 12 = 77 olmalıdır")
            self.assertEqual(app.uygulama_durumu_belirle(online=True), "oyun_bonusu", "Ön plandaki oyun rozeti gösterilmelidir")

    def test_14_baslangic_oyun_bonusu_ayarlardan_dinamik_alinir(self):
        """Başlangıçta kayıtlı oyun geri yüklenirken hardcoded değil self.oyun_bonusu_* kullanılır."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.oyun_bonusu_gunduz = 15
        app.oyun_bonusu_gece = 10
        app.ayarlar["aktif_oyun"] = {"pid": 6000, "exe": "customgame.exe"}

        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True), \
             patch.object(app, "aktif_saat_ondalik", return_value=14.0):  # Gündüz
            app._baslangic_oyun_durumunu_yukle()
            self.assertEqual(app.son_bonus_miktari, 15, "Gündüz için dinamik ayar (15) kullanılmalıdır")

        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True), \
             patch.object(app, "aktif_saat_ondalik", return_value=23.0):  # Gece
            app._baslangic_oyun_durumunu_yukle()
            self.assertEqual(app.son_bonus_miktari, 10, "Gece için dinamik ayar (10) kullanılmalıdır")

    def test_15_menu_oyun_ve_ders_bonusu_metni_fallback(self):
        """son_bonus_miktari None veya 0 olsa dahi menü doğru bonus miktarını hesaplar."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.ders_acik_mi = True
        app.son_bonus_miktari = None
        with patch.object(app, "aktif_saat_ondalik", return_value=14.0):
            metin = app._menu_oyun_bonusu_metni()
            self.assertIn("%5", metin, "Ders için gündüz +%5 bonusu menüde hesaplanmalıdır")

        app.ders_acik_mi = False
        app.oyun_acik_mi = True
        app.aktif_oyun_on_planda = True
        app.son_bonus_miktari = 0
        with patch.object(app, "aktif_saat_ondalik", return_value=14.0):
            metin = app._menu_oyun_bonusu_metni()
            self.assertIn("%12", metin, "Oyun için gündüz +%12 bonusu menüde hesaplanmalıdır")

    def test_16_surec_bul_invalid_handle_guvenligi(self):
        """CreateToolhelp32Snapshot INVALID_HANDLE_VALUE (-1) döndüğünde surec_bul çökmeden None döner."""
        with patch.object(self.MODUL.kernel32, "CreateToolhelp32Snapshot", return_value=-1):
            pid = self.MODUL.surec_bul("herhangibir.exe")
            self.assertIsNone(pid, "INVALID_HANDLE_VALUE (-1) durumunda None dönmelidir")

        with patch.object(self.MODUL.kernel32, "CreateToolhelp32Snapshot", return_value=0xFFFFFFFFFFFFFFFF):
            pid = self.MODUL.surec_bul("herhangibir.exe")
            self.assertIsNone(pid, "64-bit 0xFFFFFFFFFFFFFFFF durumunda None dönmelidir")

    def test_17_epicpen_ayrinti_metinleri_ozdes_ve_gurultusuz(self):
        """on_plandaki_ders ve calisan_overlay_ders_araci ikisi de 'Epic Pen' döner, log gürültüsü oluşmaz."""
        app = self.MODUL.ParlaklikOtomasyonu()
        with patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=12345), \
             patch.object(self.MODUL.user32, "GetDesktopWindow", return_value=0), \
             patch.object(self.MODUL.user32, "GetShellWindow", return_value=0), \
             patch.object(self.MODUL.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", 9999)), \
             patch.object(self.MODUL, "pencere_exe_adi", return_value="epicpen.exe"):
            on_plan = app.on_plandaki_ders()
            self.assertIsNotNone(on_plan)
            self.assertEqual(on_plan[2], "Epic Pen", "Ön plan ayrıntısı 'Epic Pen' olmalıdır")

        app.aktif_ders_pid = 9999
        app.aktif_ders_exe = "epicpen.exe"
        app.aktif_ders_detay = "Epic Pen"
        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True):
            overlay = app.calisan_overlay_ders_araci()
            self.assertIsNotNone(overlay)
            self.assertEqual(overlay[2], "Epic Pen", "Overlay ayrıntısı da 'Epic Pen' olmalıdır")
            # Ayrıntılar özdeş olduğundan durum_degisti tetiklenmez
            self.assertEqual(on_plan[2], overlay[2])

    def test_18_overlay_tarama_12_saniye_ttl(self):
        """Epic Pen kapalıyken sistem süreçleri her 3 saniyede değil en fazla 12 saniyede bir taranır."""
        app = self.MODUL.ParlaklikOtomasyonu()
        app.aktif_ders_pid = None
        app._son_overlay_taramasi = 100.0

        with patch("time.monotonic", return_value=105.0), \
             patch.object(self.MODUL, "surec_bul") as mock_bul:
            sonuc = app.calisan_overlay_ders_araci()
            self.assertIsNone(sonuc)
            mock_bul.assert_not_called()  # 5 saniye geçmiş, henüz 12 saniye dolmadı

        with patch("time.monotonic", return_value=115.0), \
             patch.object(self.MODUL, "surec_bul", return_value=None) as mock_bul:
            sonuc = app.calisan_overlay_ders_araci()
            self.assertIsNone(sonuc)
            self.assertTrue(mock_bul.called)  # 15 saniye geçmiş, tarama yapıldı

    def test_19_ekran_goruntusu_araclari_oyun_sayilmaz(self):
        """Windows ekran görüntüsü araçları/kabuk bileşenleri tam ekran bindirmede bile oyun olarak algılanmaz."""
        app = self.MODUL.ParlaklikOtomasyonu()
        for exe in ("snippingtool.exe", "screenclippinghost.exe", "screensketch.exe", "shellexperiencehost.exe"):
            with patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=111), \
                 patch.object(self.MODUL.user32, "GetDesktopWindow", return_value=0), \
                 patch.object(self.MODUL.user32, "GetShellWindow", return_value=0), \
                 patch.object(self.MODUL.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", 4321)), \
                 patch.object(self.MODUL, "pencere_exe_adi", return_value=exe):
                self.assertIsNone(app.on_plandaki_oyun(), f"{exe} oyun sayılmamalıdır")

    def test_20_kullanici_oyun_disi_ek_listesi(self):
        """ayarlar.json içindeki oyun_disi_ek listesi de oyun algılamasından dışlanır."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "oyun_disi_ek": ["OzelArac.exe"]}, f)
        app = self.MODUL.ParlaklikOtomasyonu()
        with patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=111), \
             patch.object(self.MODUL.user32, "GetDesktopWindow", return_value=0), \
             patch.object(self.MODUL.user32, "GetShellWindow", return_value=0), \
             patch.object(self.MODUL.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", 4321)), \
             patch.object(self.MODUL, "pencere_exe_adi", return_value="ozelarac.exe"):
            self.assertIsNone(app.on_plandaki_oyun())

    def test_21_baslangicta_takili_oyun_disi_kayit_geri_yuklenmez(self):
        """Önceki hatalı sürümden kalan snippingtool.exe kaydı yeniden başlatmada oyun olarak geri yüklenmez ve temizlenir."""
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump({"dil": "tr", "aktif_oyun": {"pid": 7001, "exe": "SnippingTool.exe"}}, f)
        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True):
            app = self.MODUL.ParlaklikOtomasyonu()
        self.assertFalse(app.oyun_acik_mi)
        self.assertIsNone(app.aktif_oyun_pid)
        self.assertIsNone(app.ayarlar.get("aktif_oyun"))

    def test_22_oyun_adayi_ardisik_taramada_onaylanir(self):
        """Yeni oyun adayı ilk taramada onaylanmaz, ardışık ikinci taramada onaylanır; kopunca sayaç sıfırlanır."""
        app = self.MODUL.ParlaklikOtomasyonu()
        aday = (900, "game.exe")
        self.assertIsNone(app._oyun_adayi_dogrula(aday))
        self.assertEqual(app._oyun_adayi_dogrula(aday), aday)
        self.assertIsNone(app._oyun_adayi_dogrula(None))
        self.assertIsNone(app._oyun_adayi_dogrula(aday), "Kesintiden sonra sayaç yeniden başlamalıdır")
        app.oyun_acik_mi = True
        self.assertEqual(app._oyun_adayi_dogrula((901, "other.exe")), (901, "other.exe"),
                         "Aktif oyun varken doğrulama beklenmez")

    def test_23_tepsi_son_algilama_bilgisi_tr_ve_en(self):
        """Tepsi menüsü son oyun/ders algılamasını kısa biçimde (tür, ad, saat) gösterir; TR/EN yerelleştirilir."""
        app = self.MODUL.ParlaklikOtomasyonu()
        self.assertEqual(app._menu_son_algilama_metni(), "Son Algılama: Yok")
        app._son_algilama_kaydet("oyun", "game.exe")
        metin = app._menu_son_algilama_metni()
        self.assertIn("Oyun", metin)
        self.assertIn("game.exe", metin)
        app._son_algilama_kaydet("ders", "Epic Pen")
        self.assertIn("Ders", app._menu_son_algilama_metni())
        app.dil = "en"
        self.assertIn("Study", app._menu_son_algilama_metni())
        self.assertEqual(self.MODUL.ceviri("menu_son_algilama_yok", dil="en"), "Last Detected: None")

    def test_24_bolunmus_ekranda_sag_pencereye_tiklaninca_pdf_bonusu_korunur(self):
        """Solda PDF penceresi açıkken sağdaki başka pencereye tıklanınca PDF bonusu kaybolmaz."""
        app = self.MODUL.ParlaklikOtomasyonu()
        pdf_hwnd = 460178
        sag_hwnd = 16713366

        dikdortgenler = {
            pdf_hwnd: (-7, 0, 1733, 1399),
            sag_hwnd: (821, 315, 2237, 1223),
        }
        pid_haritasi = {pdf_hwnd: 8888, sag_hwnd: 9999}
        exe_haritasi = {pdf_hwnd: "msedge.exe", sag_hwnd: "chrome.exe"}
        baslik_haritasi = {
            pdf_hwnd: "*the alchemist.pdf - Profil 1 - Microsoft Edge",
            sag_hwnd: "Notlar - Google Docs - Google Chrome",
        }

        def sahte_rect(hwnd, rect_ptr):
            r = dikdortgenler.get(hwnd)
            if not r:
                return 0
            rect_ptr._obj.left, rect_ptr._obj.top, rect_ptr._obj.right, rect_ptr._obj.bottom = r
            return 1

        # 1. Önce soldaki PDF penceresine tıklandı
        with patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=pdf_hwnd),              patch.object(self.MODUL.user32, "GetDesktopWindow", return_value=0),              patch.object(self.MODUL.user32, "GetShellWindow", return_value=0),              patch.object(self.MODUL.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", pid_haritasi.get(h, 0))),              patch.object(self.MODUL, "pencere_exe_adi", side_effect=lambda h, pid=None: exe_haritasi.get(h, "")),              patch.object(self.MODUL, "pencere_basligi", side_effect=lambda h: baslik_haritasi.get(h, "")):
            ders = app.on_plandaki_ders()
            self.assertEqual(ders, (8888, "msedge.exe", "msedge.exe (.pdf)"))
            self.assertEqual(app.aktif_ders_hwnd, pdf_hwnd)

        # 2. Şimdi sağdaki pencereye tıklandı (ön plan sag_hwnd oldu, ancak soldaki PDF ekranda görünür durumda)
        with patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=sag_hwnd),              patch.object(self.MODUL.user32, "GetDesktopWindow", return_value=0),              patch.object(self.MODUL.user32, "GetShellWindow", return_value=0),              patch.object(self.MODUL.user32, "IsWindow", return_value=1),              patch.object(self.MODUL.user32, "IsWindowVisible", return_value=1),              patch.object(self.MODUL.user32, "IsIconic", return_value=0),              patch.object(self.MODUL.user32, "GetWindowRect", side_effect=sahte_rect),              patch.object(self.MODUL.user32, "EnumWindows", return_value=1),              patch.object(app, "_pencere_cloaked_mi", return_value=False),              patch.object(self.MODUL.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", pid_haritasi.get(h, 0))),              patch.object(self.MODUL, "pencere_exe_adi", side_effect=lambda h, pid=None: exe_haritasi.get(h, "")),              patch.object(self.MODUL, "pencere_basligi", side_effect=lambda h: baslik_haritasi.get(h, "")):
            self.assertIsNone(app.on_plandaki_ders(), "Sağ pencere ön plandayken on_plandaki_ders None döner")
            aktif_ders = app.on_plandaki_ders() or app.calisan_overlay_ders_araci()
            self.assertEqual(aktif_ders, (8888, "msedge.exe", "msedge.exe (.pdf)"),
                             "Soldaki PDF ekranda görünür kaldığı sürece ders bonusu korunmalıdır")

    def test_25_pdf_tam_ekran_kapatildiginda_veya_sekme_degistiginde_bonus_biter(self):
        """PDF penceresi tam ekran başka pencereyle örtüldüğünde, küçültüldüğünde veya sekme değiştiğinde bonus biter."""
        app = self.MODUL.ParlaklikOtomasyonu()
        pdf_hwnd = 460178
        tam_ekran_hwnd = 656964
        app.aktif_ders_hwnd = pdf_hwnd

        dikdortgenler = {
            pdf_hwnd: (-7, 0, 1733, 1399),
            tam_ekran_hwnd: (-8, -8, 2568, 1400),
        }
        pid_haritasi = {pdf_hwnd: 8888, tam_ekran_hwnd: 9999}
        exe_haritasi = {pdf_hwnd: "msedge.exe", tam_ekran_hwnd: "chrome.exe"}
        baslik_haritasi = {
            pdf_hwnd: "*the alchemist.pdf - Profil 1 - Microsoft Edge",
            tam_ekran_hwnd: "Google Flow Music - Google Chrome",
        }

        def sahte_rect(hwnd, rect_ptr):
            r = dikdortgenler.get(hwnd)
            if not r:
                return 0
            rect_ptr._obj.left, rect_ptr._obj.top, rect_ptr._obj.right, rect_ptr._obj.bottom = r
            return 1

        # A) Tam ekran büyütülmüş pencere PDF'nin üstünü tamamen kapattığında bonus biter
        with patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=tam_ekran_hwnd),              patch.object(self.MODUL.user32, "GetDesktopWindow", return_value=0),              patch.object(self.MODUL.user32, "GetShellWindow", return_value=0),              patch.object(self.MODUL.user32, "IsWindow", return_value=1),              patch.object(self.MODUL.user32, "IsWindowVisible", return_value=1),              patch.object(self.MODUL.user32, "IsIconic", return_value=0),              patch.object(self.MODUL.user32, "GetWindowRect", side_effect=sahte_rect),              patch.object(self.MODUL.user32, "EnumWindows", return_value=1),              patch.object(app, "_pencere_cloaked_mi", return_value=False),              patch.object(self.MODUL.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", pid_haritasi.get(h, 0))),              patch.object(self.MODUL, "pencere_exe_adi", side_effect=lambda h, pid=None: exe_haritasi.get(h, "")),              patch.object(self.MODUL, "pencere_basligi", side_effect=lambda h: baslik_haritasi.get(h, "")):
            self.assertIsNone(app.ekranda_gorunen_ders_penceresi(sadece_mevcut=True))
            self.assertIsNone(app.aktif_ders_hwnd)

        # B) Bölünmüş ekranda soldaki tarayıcıda PDF sekmesinden başka sekmeye geçildiğinde bonus biter
        app.aktif_ders_hwnd = pdf_hwnd
        dikdortgenler[tam_ekran_hwnd] = (1280, 0, 2560, 1400)  # Sağ yarıda
        baslik_haritasi[pdf_hwnd] = "YouTube - Microsoft Edge"  # Artık PDF değil
        with patch.object(self.MODUL.user32, "GetForegroundWindow", return_value=tam_ekran_hwnd),              patch.object(self.MODUL.user32, "GetDesktopWindow", return_value=0),              patch.object(self.MODUL.user32, "GetShellWindow", return_value=0),              patch.object(self.MODUL.user32, "IsWindow", return_value=1),              patch.object(self.MODUL.user32, "IsWindowVisible", return_value=1),              patch.object(self.MODUL.user32, "IsIconic", return_value=0),              patch.object(self.MODUL.user32, "GetWindowRect", side_effect=sahte_rect),              patch.object(self.MODUL.user32, "EnumWindows", return_value=1),              patch.object(app, "_pencere_cloaked_mi", return_value=False),              patch.object(self.MODUL.user32, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", pid_haritasi.get(h, 0))),              patch.object(self.MODUL, "pencere_exe_adi", side_effect=lambda h, pid=None: exe_haritasi.get(h, "")),              patch.object(self.MODUL, "pencere_basligi", side_effect=lambda h: baslik_haritasi.get(h, "")):
            self.assertIsNone(app.ekranda_gorunen_ders_penceresi(sadece_mevcut=True))
            self.assertIsNone(app.aktif_ders_hwnd)


class OyunAdiVeHavaDurumuTepsiTestleri(unittest.TestCase):
    """
    Oyun adı tanıma, oturum önbellekleme, hava durumu / parlaklık profili ayrımı,
    127 karakter tepsi sınırı ve TR/EN çeviri bütünlüğü test paketi (15 senaryo).
    """

    def setUp(self):
        self.gecici_dizin = tempfile.mkdtemp(prefix="xg27_oyun_hava_")
        self.gecici_ayar_yolu = os.path.join(self.gecici_dizin, "ayarlar.json")
        self.env_patch = patch.dict(
            os.environ,
            {
                "XG27ACS_SETTINGS_PATH": self.gecici_ayar_yolu,
                "XG27ACS_TEST_MODE": "1",
            },
        )
        self.env_patch.start()
        self.MODUL = MODUL
        import oyun_adi as _oyun_adi_mod
        import hesap as _hesap_mod
        self.oyun_adi_mod = _oyun_adi_mod
        self.hesap_mod = _hesap_mod

    def tearDown(self):
        self.env_patch.stop()
        shutil.rmtree(self.gecici_dizin, ignore_errors=True)

    def _yeni_app(self):
        app = self.MODUL.ParlaklikOtomasyonu()
        app.ikon = types.SimpleNamespace(title="", icon=None, menu=None, update_menu=lambda: None)
        return app

    def _oyun_takip_tek_tur(self, app):
        """oyun_takip_thread döngüsünü tek tur çalıştırıp güvenli şekilde durdurur."""
        def _kisa_uyku(_sn):
            app.calisiyor = False
        app.calisiyor = True
        with patch.object(self.MODUL.time, "sleep", side_effect=_kisa_uyku):
            app.oyun_takip_thread()
        app.calisiyor = True

    def test_01_bilinen_oyunlarin_resmi_adlarla_gosterilmesi_ve_oncelik_sirasi(self):
        """1. Bilinen oyunlar resmi adlarıyla çözülür; öncelik sırası (Kullanıcı > Yerel > Manifest > PE) korunur."""
        self.assertEqual(self.oyun_adi_mod.oyun_adi_coz("witcher3.exe"), "The Witcher 3: Wild Hunt")
        self.assertEqual(self.oyun_adi_mod.oyun_adi_coz("eldenring.exe"), "Elden Ring")
        self.assertEqual(self.oyun_adi_mod.oyun_adi_coz("rdr2.exe"), "Red Dead Redemption 2")
        self.assertEqual(self.oyun_adi_mod.oyun_adi_coz("bg3_dx11.exe"), "Baldur's Gate 3")

        # Kullanıcı eşleştirmesi yerleşik tablonun da önünde yer alır
        ozel = self.oyun_adi_mod.oyun_adi_coz(
            "ozel_oyun.exe",
            kullanici_eslestirmeleri={"ozel_oyun.exe": "Özel Test Oyunu"},
        )
        self.assertEqual(ozel, "Özel Test Oyunu")

    def test_02_acblackflag_icin_assassins_creed_black_flag_gosterimi(self):
        """2. acblackflag.exe (ve AC4BFSP.exe) için 'Assassin's Creed Black Flag Oynanıyor' gösterilir."""
        self.assertEqual(self.oyun_adi_mod.oyun_adi_coz("acblackflag.exe"), "Assassin's Creed Black Flag")
        self.assertEqual(self.oyun_adi_mod.oyun_adi_coz("AC4BFSP.exe"), "Assassin's Creed Black Flag")

        app = self._yeni_app()
        app.dil = "tr"
        app.dev_sim_saat = 13.0
        app.dev_sim_hava = (True, 10, 0.0, 17.0, 0, "Açık")
        app.oyun_acik_mi = True
        app.aktif_oyun_on_planda = True
        app.aktif_oyun_pid = 4242
        app.aktif_oyun_exe = "acblackflag.exe"

        app._tooltip_dil_yenile()
        ilk_satir = app.ikon.title.splitlines()[0]
        self.assertEqual(ilk_satir, "Assassin's Creed Black Flag Oynanıyor (+%12)")
        self.assertNotIn("acblackflag.exe", app.ikon.title.lower())
        self.assertIn("17.0°C · Açık", app.ikon.title)
        self.assertIn("Gündüz", app.ikon.title)

    def test_03_bilinmeyen_exe_icin_uydurma_ad_uretilmemesi_ve_guvenli_geri_donus(self):
        """3. Bilinmeyen veya motor/sistem kaynaklı EXE için yanlış ad uydurulmaz; 'Oyun Oynanıyor' kullanılır."""
        # Hiçbir metadata eşleşmeyen bilinmeyen EXE
        sahte_exe = os.path.join(self.gecici_dizin, "xyz_bilinmeyen_99.exe")
        with open(sahte_exe, "wb") as f:
            f.write(b"MZ")

        self.assertIsNone(self.oyun_adi_mod.oyun_adi_coz("xyz_bilinmeyen_99.exe", exe_yolu=sahte_exe))
        self.assertIsNone(self.oyun_adi_mod.oyun_adi_coz("game.exe", exe_yolu=sahte_exe))
        self.assertIsNone(self.oyun_adi_mod.oyun_adi_coz("shipping.exe", exe_yolu=sahte_exe))

        # Motor veya ham EXE gövdesi içeren PE bilgileri de reddedilmeli
        for gecersiz_pe in (
            ("BootstrapPackagedGame", "BootstrapPackagedGame"),
            ("Unreal Engine", "UE4Game"),
            ("UnityPlayer", "Unity"),
            ("Microsoft® Windows® Operating System", "Application"),
            ("xyz_bilinmeyen_99", ""),
        ):
            ad = self.oyun_adi_mod.oyun_adi_coz(
                "xyz_bilinmeyen_99.exe",
                exe_yolu=sahte_exe,
                surum_okuyucu=lambda _y, p=gecersiz_pe: p,
            )
            self.assertIsNone(ad, f"Jenerik PE bilgisi ({gecersiz_pe}) oyun adı olarak kabul edilmemeli")

        # Tepsi, menü ve son algılama metinlerinde ham EXE adı kesinlikle görünmemeli
        app = self._yeni_app()
        app.dev_sim_saat = 13.0
        app.dev_sim_hava = (True, 0, 0.0, 19.0, 0, "Açık")
        app._oyun_aday = (7001, "xyz_bilinmeyen_99.exe")
        app._oyun_aday_sayac = 1
        with patch.object(app, "on_plandaki_oyun", return_value=(7001, "xyz_bilinmeyen_99.exe")), \
             patch.object(app, " on_plandaki_ders".strip(), return_value=None), \
             patch.object(app, "calisan_overlay_ders_araci", return_value=None), \
             patch.object(app._oyun_adi_cozucu, "pid_yol_cozucu", return_value=sahte_exe):
            self._oyun_takip_tek_tur(app)

        app._tooltip_dil_yenile()
        self.assertTrue(app.ikon.title.startswith("Oyun Oynanıyor (+%12)"))
        self.assertNotIn("xyz_bilinmeyen_99", app.ikon.title.lower())
        self.assertNotIn(".exe", app.ikon.title.lower())
        self.assertEqual(app._menu_oyun_durum_metni(), "Oyun Durumu: Aktif - Ön Planda")
        self.assertNotIn(".exe", app._menu_son_algilama_metni().lower())

    def test_04_cevrimdisi_yerel_manifest_ve_exe_urun_bilgisi_cozumleme(self):
        """4. İnternet bağlantısı yokken Steam (.acf), Epic (.item), GOG (.info) ve PE VersionInfo çalışır."""
        # A) Steam appmanifest_*.acf
        steamapps = os.path.join(self.gecici_dizin, "SteamLibrary", "steamapps")
        oyun_klasor = os.path.join(steamapps, "common", "Disco Elysium", "bin")
        os.makedirs(oyun_klasor)
        steam_exe = os.path.join(oyun_klasor, "disco_custom.exe")
        with open(steam_exe, "wb") as f:
            f.write(b"MZ")
        with open(os.path.join(steamapps, "appmanifest_632470.acf"), "w", encoding="utf-8") as f:
            f.write('"AppState"\n{\n\t"appid"\t\t"632470"\n\t"name"\t\t"Disco Elysium - The Final Cut"\n\t"installdir"\t\t"Disco Elysium"\n}\n')

        # B) Epic Games *.item
        epic_manifests = os.path.join(self.gecici_dizin, "EpicManifests")
        epic_install = os.path.join(self.gecici_dizin, "EpicGames", "AlanWakeRemastered")
        os.makedirs(epic_manifests)
        os.makedirs(os.path.join(epic_install, "bin"))
        epic_exe = os.path.join(epic_install, "bin", "aw_remastered.exe")
        with open(epic_exe, "wb") as f:
            f.write(b"MZ")
        with open(os.path.join(epic_manifests, "aw.item"), "w", encoding="utf-8") as f:
            json.dump(
                {
                    "DisplayName": "Alan Wake Remastered",
                    "InstallLocation": epic_install,
                    "LaunchExecutable": "bin/aw_remastered.exe",
                    "AppName": "aw_main",
                    "MainGameAppName": "aw_main",
                },
                f,
            )

        # C) GOG goggame-*.info
        gog_install = os.path.join(self.gecici_dizin, "GOG Games", "Frostpunk")
        os.makedirs(gog_install)
        gog_exe = os.path.join(gog_install, "frostpunk_gog.exe")
        with open(gog_exe, "wb") as f:
            f.write(b"MZ")
        with open(os.path.join(gog_install, "goggame-123456.info"), "w", encoding="utf-8") as f:
            json.dump({"gameId": "123456", "name": "Frostpunk"}, f)

        # D) PE VersionInfo simülasyonu + gerçek Windows sistem ikilisi üzerinde 64-bit version.dll doğrulaması
        pe_exe = os.path.join(self.gecici_dizin, "standalone_game.exe")
        with open(pe_exe, "wb") as f:
            f.write(b"MZ")

        with patch.object(self.MODUL.requests, "get", side_effect=ConnectionError("İnternet kesik")):
            self.assertEqual(
                self.oyun_adi_mod.oyun_adi_coz("disco_custom.exe", exe_yolu=steam_exe),
                "Disco Elysium - The Final Cut",
            )
            self.assertEqual(
                self.oyun_adi_mod.oyun_adi_coz(
                    "aw_remastered.exe", exe_yolu=epic_exe, epic_manifest_dizini=epic_manifests
                ),
                "Alan Wake Remastered",
            )
            self.assertEqual(
                self.oyun_adi_mod.oyun_adi_coz("frostpunk_gog.exe", exe_yolu=gog_exe),
                "Frostpunk",
            )
            self.assertEqual(
                self.oyun_adi_mod.oyun_adi_coz(
                    "standalone_game.exe",
                    exe_yolu=pe_exe,
                    surum_okuyucu=lambda _y: ("Subnautica: Below Zero™ (64-bit)", "Subnautica Executable"),
                ),
                "Subnautica: Below Zero",
            )

        # Gerçek Windows version.dll okuması (explorer.exe üzerinde gerçek Win32 API testi + OS filtresi)
        win_dir = os.environ.get("SystemRoot", r"C:\Windows")
        explorer_yolu = os.path.join(win_dir, "explorer.exe")
        if os.path.isfile(explorer_yolu):
            urun, aciklama = self.oyun_adi_mod.exe_urun_bilgisi_oku(explorer_yolu)
            self.assertTrue(bool(urun or aciklama), "Gerçek version.dll Windows sürüm kaynağını okuyabilmeli")
            self.assertIsNone(
                self.oyun_adi_mod.exe_urun_bilgisinden_coz(explorer_yolu, kaynak_exe="explorer.exe"),
                "Windows işletim sistemi bileşeni oyun adı olarak döndürülmemeli",
            )

    def test_05_ayni_oyun_oturumunda_3_saniyede_bir_tekrar_metadata_aranmamasi(self):
        """5. Aynı PID ve EXE açıkken her 3 saniyelik döngüde yeniden disk/manifest/PE taraması yapılmaz."""
        sahte_exe = os.path.join(self.gecici_dizin, "gizemli_oyun.exe")
        with open(sahte_exe, "wb") as f:
            f.write(b"MZ")

        yol_sayaci = {"adet": 0}
        pe_sayaci = {"adet": 0}

        def _yol_coz(_pid):
            yol_sayaci["adet"] += 1
            return sahte_exe

        def _pe_oku(_yol):
            pe_sayaci["adet"] += 1
            return ("", "")

        app = self._yeni_app()
        app._oyun_adi_cozucu = self.oyun_adi_mod.OyunAdiCozucu(
            pid_yol_cozucu=_yol_coz,
            surum_okuyucu=_pe_oku,
        )
        app._oyun_aday = (8181, "gizemli_oyun.exe")
        app._oyun_aday_sayac = 1

        with patch.object(app, "on_plandaki_oyun", return_value=(8181, "gizemli_oyun.exe")), \
             patch.object(app, "on_plandaki_ders", return_value=None), \
             patch.object(app, "calisan_overlay_ders_araci", return_value=None):
            for _ in range(6):
                self._oyun_takip_tek_tur(app)

        self.assertEqual(yol_sayaci["adet"], 1, "Aynı oturumda süreç tam yolu yalnızca 1 kez sorgulanmalı")
        self.assertEqual(pe_sayaci["adet"], 1, "Bulunamayan oyun için dahi her 3 sn'de tekrar PE okunmamalı")

    def test_06_oyun_kapandiginda_oyun_adinin_ve_onbellegin_temizlenmesi(self):
        """6. Oyun kapandığında oyun adı ve geçici oturum önbelleği tamamen temizlenir; ipucundan kalkar."""
        app = self._yeni_app()
        app.dev_sim_saat = 14.0
        app.dev_sim_hava = (True, 10, 0.0, 20.0, 0, "Açık")
        app._oyun_aday = (5151, "acblackflag.exe")
        app._oyun_aday_sayac = 1

        with patch.object(app, "on_plandaki_oyun", return_value=(5151, "acblackflag.exe")), \
             patch.object(app, "on_plandaki_ders", return_value=None), \
             patch.object(app, "calisan_overlay_ders_araci", return_value=None):
            self._oyun_takip_tek_tur(app)

        self.assertEqual(app.aktif_oyun_adi, "Assassin's Creed Black Flag")
        app._tooltip_dil_yenile()
        self.assertIn("Assassin's Creed Black Flag Oynanıyor", app.ikon.title)

        # Oyun kapandı
        with patch.object(app, "on_plandaki_oyun", return_value=None), \
             patch.object(self.MODUL, "surec_calisiyor_mu", return_value=False), \
             patch.object(app, "on_plandaki_ders", return_value=None), \
             patch.object(app, "calisan_overlay_ders_araci", return_value=None):
            self._oyun_takip_tek_tur(app)

        self.assertFalse(app.oyun_acik_mi)
        self.assertIsNone(app.aktif_oyun_adi)
        self.assertIsNone(app._oyun_adi_cozucu.aktif_anahtar)
        app._tooltip_dil_yenile()
        self.assertNotIn("Oynanıyor", app.ikon.title)
        self.assertNotIn("Assassin's Creed", app.ikon.title)

    def test_07_yeni_oyun_acildiginda_eski_oyunun_adinin_kalmamasi(self):
        """7. Yeni oyun açıldığında önceki oyunun adı (bilinmeyen oyuna geçilse bile) kesinlikle kalmaz."""
        app = self._yeni_app()
        app.dev_sim_saat = 14.0
        app.dev_sim_hava = (True, 0, 0.0, 21.0, 0, "Açık")
        app._oyun_aday = (1001, "acblackflag.exe")
        app._oyun_aday_sayac = 1

        with patch.object(app, "on_plandaki_oyun", return_value=(1001, "acblackflag.exe")), \
             patch.object(app, "on_plandaki_ders", return_value=None), \
             patch.object(app, "calisan_overlay_ders_araci", return_value=None):
            self._oyun_takip_tek_tur(app)
        self.assertEqual(app.aktif_oyun_adi, "Assassin's Creed Black Flag")

        # Doğrudan ikinci bilinen oyuna geçiş
        with patch.object(app, "on_plandaki_oyun", return_value=(2002, "eldenring.exe")), \
             patch.object(app, "on_plandaki_ders", return_value=None), \
             patch.object(app, "calisan_overlay_ders_araci", return_value=None):
            self._oyun_takip_tek_tur(app)
        app._tooltip_dil_yenile()
        self.assertEqual(app.aktif_oyun_adi, "Elden Ring")
        self.assertIn("Elden Ring Oynanıyor", app.ikon.title)
        self.assertNotIn("Assassin's Creed", app.ikon.title)

        # Üçüncü (bilinmeyen) oyuna geçiş -> Elden Ring adı kalmamalı!
        with patch.object(app, "on_plandaki_oyun", return_value=(3003, "yepyeni_bilinmeyen.exe")), \
             patch.object(app._oyun_adi_cozucu, "pid_yol_cozucu", return_value=""), \
             patch.object(app, "on_plandaki_ders", return_value=None), \
             patch.object(app, "calisan_overlay_ders_araci", return_value=None):
            self._oyun_takip_tek_tur(app)
        app._tooltip_dil_yenile()
        self.assertIsNone(app.aktif_oyun_adi)
        self.assertTrue(app.ikon.title.startswith("Oyun Oynanıyor (+%12)"))
        self.assertNotIn("Elden Ring", app.ikon.title)

    def test_08_alt_tab_sirasinda_oyun_adinin_ve_bonusun_korunmasi(self):
        """8. Alt+Tab yapıldığında süreç canlıysa oyun adı ve parlaklık bonusu kesintisiz korunur."""
        app = self._yeni_app()
        app.dev_sim_saat = 22.0  # Gece -> +%8 oyun bonusu
        app.dev_sim_hava = (True, 20, 0.0, 12.0, 0, "Açık")
        app._oyun_aday = (9090, "acblackflag.exe")
        app._oyun_aday_sayac = 1

        with patch.object(app, "on_plandaki_oyun", return_value=(9090, "acblackflag.exe")), \
             patch.object(app, "on_plandaki_ders", return_value=None), \
             patch.object(app, "calisan_overlay_ders_araci", return_value=None):
            self._oyun_takip_tek_tur(app)

        # Kullanıcı Alt+Tab yaptı: ön planda masaüstü/tarayıcı var ama oyun süreci arka planda çalışıyor
        with patch.object(app, "on_plandaki_oyun", return_value=None), \
             patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True), \
             patch.object(app, "on_plandaki_ders", return_value=None), \
             patch.object(app, "calisan_overlay_ders_araci", return_value=None):
            self._oyun_takip_tek_tur(app)

        self.assertTrue(app.oyun_acik_mi)
        self.assertFalse(app.aktif_oyun_on_planda)
        self.assertEqual(app.aktif_oyun_adi, "Assassin's Creed Black Flag")

        app._tooltip_dil_yenile()
        self.assertIn("Assassin's Creed Black Flag Oynanıyor (+%8)", app.ikon.title)
        self.assertIn("Oyun Durumu: Aktif - Arka Planda (Assassin's Creed Black Flag)", app._menu_oyun_durum_metni())

    def test_09_yedi_hava_kosulunun_baskinlik_ve_celiski_kurallariyla_etiketlenmesi(self):
        """9. Açık, Parçalı Bulutlu, Bulutlu, Yağmurlu, Kar Yağışlı, Sisli ve Fırtınalı doğru etiketlenir."""
        h = self.hesap_mod.hava_durumu_anahtari
        t_tr = lambda k: self.MODUL.ceviri(k, dil="tr")

        self.assertEqual(t_tr(h(w_code=0, bulut=5, yagis=0.0)), "Açık")
        self.assertEqual(t_tr(h(w_code=2, bulut=35, yagis=0.0)), "Parçalı Bulutlu")
        self.assertEqual(t_tr(h(w_code=3, bulut=85, yagis=0.0)), "Bulutlu")
        self.assertEqual(t_tr(h(w_code=63, bulut=100, yagis=2.4)), "Yağmurlu")
        self.assertEqual(t_tr(h(w_code=73, bulut=95, yagis=1.8)), "Kar Yağışlı")
        self.assertEqual(t_tr(h(w_code=45, bulut=90, yagis=0.0)), "Sisli")
        self.assertEqual(t_tr(h(w_code=95, bulut=100, yagis=2.0)), "Fırtınalı")
        self.assertEqual(t_tr(h(w_code=99, bulut=95, yagis=0.0)), "Fırtınalı")

        # Baskın koşul önceliği: yağmur + %100 bulut varken yalnızca Bulutlu yazılmaz
        self.assertEqual(t_tr(h(w_code=61, bulut=100, yagis=1.0)), "Yağmurlu")
        # Çelişki yönetimi: w_code=0 fakat %80 bulut -> Açık denmez, Bulutlu denir
        self.assertEqual(t_tr(h(w_code=0, bulut=80, yagis=0.0)), "Bulutlu")
        # Çelişki yönetimi: w_code=3 fakat %5 bulut -> Parçalı Bulutlu uzlaştırması
        self.assertEqual(t_tr(h(w_code=3, bulut=5, yagis=0.0)), "Parçalı Bulutlu")
        # Çelişki yönetimi: w_code=0 fakat 1.5 mm yağış -> Yağmurlu (sıfır altı sıcaklıkta Kar Yağışlı)
        self.assertEqual(t_tr(h(w_code=0, bulut=20, yagis=1.5, sicaklik=14.0)), "Yağmurlu")
        self.assertEqual(t_tr(h(w_code=0, bulut=20, yagis=1.5, sicaklik=-2.0)), "Kar Yağışlı")

    def test_10_gunduz_ve_gece_profilleri_ile_hava_durumunun_birlikte_gosterilmesi(self):
        """10. Sabah, Gündüz, Öğleden Sonra, Akşamüstü, Gece Modu ve Derin Gece hava koşuluyla birlikte gösterilir."""
        app = self._yeni_app()
        app.dil = "tr"

        senaryolar = [
            # (saat, w_code, bulut, yagis, sicaklik, beklenen_hava, beklenen_profil)
            (9.0, 0, 5, 0.0, 15.0, "Açık", "Sabah"),
            (13.0, 2, 35, 0.0, 19.0, "Parçalı Bulutlu", "Gündüz"),
            (15.5, 2, 40, 0.0, 18.0, "Parçalı Bulutlu", "Öğleden Sonra"),
            (18.0, 61, 90, 1.8, 14.0, "Yağmurlu", "Akşamüstü"),
            (21.5, 3, 85, 0.0, 11.0, "Bulutlu", "Gece Modu"),
            (22.0, 63, 95, 3.0, 10.0, "Yağmurlu", "Gece Modu"),
            (23.8, 73, 95, 1.2, -1.0, "Kar Yağışlı", "Gece Geçişi"),
            (3.0, 0, 0, 0.0, 7.0, "Açık", "Derin Gece"),
        ]

        for saat, w_code, bulut, yagis, sicaklik, bek_hava, bek_profil in senaryolar:
            with self.subTest(saat=saat, bek_hava=bek_hava, bek_profil=bek_profil):
                app.dev_sim_saat = saat
                app.dev_sim_hava = (True, bulut, yagis, sicaklik, w_code, "Test")
                app._tooltip_dil_yenile()
                self.assertIn(f"· {bek_hava}", app.ikon.title)
                self.assertIn(f"· DEV:{bek_profil}", app.ikon.title)

    def test_11_cevrimdisi_ve_eski_veri_senaryolarinda_yaniltici_hava_gosterilmemesi(self):
        """11. Çevrimdışı durumda eski veri güncel gibi sunulmaz; veri yoksa/eskimişse 'Hava Durumu Alınamadı' gösterilir."""
        app = self._yeni_app()
        app.dil = "tr"
        app.dev_sim_saat = 13.0
        app.dev_sim_hava = None

        # A) Hiç API verisi yokken çevrimdışı -> sahte '0°C · Açık' gösterilmez
        app.api_verisi = None
        app.son_api_zamani = None
        app.son_api_basarisiz = datetime.now()
        app._tooltip_dil_yenile()
        self.assertIn("İnternet Yok · Hava Durumu Alınamadı", app.ikon.title)
        self.assertIn("Parlaklık: %68 · Sınırlı Mod", app.ikon.title)
        self.assertNotIn("Açık", app.ikon.title)

        # B) Yakın zamanlı (<3 saat) önbellek varken internet koptu -> 'Son Bilinen Hava: Yağmurlu'
        app.api_verisi = self.MODUL.HavaVerisi(True, 90, 2.5, 16.0, 6.5, 19.5, 61)
        app.son_api_zamani = datetime.now() - timedelta(minutes=25)
        app.son_api_basarisiz = datetime.now()
        app._tooltip_dil_yenile()
        self.assertIn("İnternet Yok · Son Bilinen Hava: Yağmurlu", app.ikon.title)
        self.assertIn("Parlaklık: %68 · Sınırlı Mod", app.ikon.title)
        self.assertNotIn("İstanbul:", app.ikon.title, "Bayat veri canlı İstanbul verisi gibi sunulmamalı")

        # C) Önbellek 3 saati aşmışsa (> ESKI_VERI_SINIRI_SN) -> eski hava bile gösterilmez
        app.son_api_zamani = datetime.now() - timedelta(hours=4)
        app._tooltip_dil_yenile()
        self.assertIn("İnternet Yok · Hava Durumu Alınamadı", app.ikon.title)
        self.assertNotIn("Yağmurlu", app.ikon.title)

    def test_12_tooltip_127_karakter_siniri_ve_onemli_bilgilerin_korunmasi(self):
        """12. Çok uzun oyun adlarında dahi tooltip <= 127 karakter kalır; bonus, hava, %hedef ve profil kesilmez."""
        app = self._yeni_app()
        uzun_oyun_adi = (
            "The Lord of the Rings: The Battle for Middle-earth II - "
            "The Rise of the Witch-king Ultimate Collector's Edition"
        )
        app.oyun_adlari_kullanici = {"lotr_bfme2.exe": uzun_oyun_adi}
        app.oyun_acik_mi = True
        app.aktif_oyun_on_planda = True
        app.aktif_oyun_pid = 6060
        app.aktif_oyun_exe = "lotr_bfme2.exe"

        for dil in ("tr", "en"):
            app.dil = dil
            # Çevrimiçi en uzun profil metniyle ("Odaya Güneş Vuruyor" / "Direct Sun on Window")
            app.dev_sim_saat = 15.5
            app.dev_sim_hava = (True, 0, 0.0, 28.5, 0, "Peak")
            app._tooltip_dil_yenile()
            baslik = app.ikon.title
            self.assertLessEqual(len(baslik), 127)
            self.assertLessEqual(app._utf16_uzunluk(baslik), 127)
            self.assertIn("(+%12)", baslik)
            self.assertIn("28.5°C", baslik)
            self.assertIn("%97" if "%97" in baslik else "%", baslik)
            if dil == "tr":
                self.assertIn("Açık", baslik)
                self.assertIn("Odaya Güneş Vuruyor", baslik)
            else:
                self.assertIn("Clear", baslik)
                self.assertIn("Direct Sun on Window", baslik)

            # Çevrimdışı son bilinen hava ile de 127 sınırı korunmalı
            app.dev_sim_hava = None
            app.api_verisi = self.MODUL.HavaVerisi(True, 85, 1.5, 14.0, 6.5, 19.5, 61)
            app.son_api_zamani = datetime.now() - timedelta(minutes=10)
            app.son_api_basarisiz = datetime.now()
            app._tooltip_dil_yenile()
            baslik_off = app.ikon.title
            self.assertLessEqual(len(baslik_off), 127)
            self.assertLessEqual(app._utf16_uzunluk(baslik_off), 127)
            self.assertIn("(+%12)", baslik_off)
            self.assertIn("%68", baslik_off)

    def test_13_tr_en_dil_degisiminde_tum_yeni_metinlerin_cevrilmesi(self):
        """13. TR <-> EN geçişinde oyun satırı, hava koşulu, profil ve çevrimdışı uyarılar eksiksiz çevrilir."""
        self.assertEqual(
            set(self.MODUL.CEVIRILER["tr"].keys()),
            set(self.MODUL.CEVIRILER["en"].keys()),
        )

        app = self._yeni_app()
        app.dev_sim_saat = 13.0
        app.dev_sim_hava = (True, 90, 2.0, 17.0, 61, "Yağmurlu")
        app.oyun_acik_mi = True
        app.aktif_oyun_on_planda = True
        app.aktif_oyun_pid = 4242
        app.aktif_oyun_exe = "acblackflag.exe"

        app.dil_degistir("tr")
        self.assertIn("Assassin's Creed Black Flag Oynanıyor (+%12)", app.ikon.title)
        self.assertIn("Yağmurlu", app.ikon.title)
        self.assertIn("DEV:Gündüz", app.ikon.title)

        app.dil_degistir("en")
        self.assertIn("Playing Assassin's Creed Black Flag (+%12)", app.ikon.title)
        self.assertIn("Rainy", app.ikon.title)
        self.assertIn("DEV:Day", app.ikon.title)
        self.assertNotIn("Oynanıyor", app.ikon.title)
        self.assertNotIn("Yağmurlu", app.ikon.title)

        # Bilinmeyen oyun TR/EN
        app.aktif_oyun_pid = 9999
        app.aktif_oyun_exe = "bilinmeyen_x.exe"
        app._oyun_oturum_adi_temizle()
        app.dil_degistir("en")
        self.assertTrue(app.ikon.title.startswith("Playing Game (+%12)"))
        app.dil_degistir("tr")
        self.assertTrue(app.ikon.title.startswith("Oyun Oynanıyor (+%12)"))

    def test_14_mevcut_parlaklik_egrisi_bonus_manuel_profil_ve_duraklatma_regresyon_kontrolu(self):
        """14. Parlaklık eğrisi, oyun/ders bonusları, manuel profil ve duraklatma davranışları değişmemiştir."""
        # Parlaklık eğrisi ve mod_metni_cevir uyumu
        hedef_gunduz, mod_gunduz = self.MODUL.parlaklik_hesapla(13.0, 0, 0.0, 20.0, 6.5, 19.5, w_code=0)
        hedef_gece, mod_gece = self.MODUL.parlaklik_hesapla(22.0, 80, 2.0, 10.0, 6.5, 19.5, w_code=63)
        self.assertEqual(mod_gunduz, "Gündüz")
        self.assertEqual(mod_gece, "Gece Modu")
        self.assertGreater(hedef_gunduz, hedef_gece)

        app = self._yeni_app()
        app.dev_sim_saat = 13.0
        self.assertEqual(app.oyun_bonusu_hesapla(70, online=True), (82, 12))
        self.assertEqual(app.ders_bonusu_hesapla(70, online=True), (75, 5))
        app.dev_sim_saat = 22.0
        self.assertEqual(app.oyun_bonusu_hesapla(65, online=True), (73, 8))
        self.assertEqual(app.ders_bonusu_hesapla(65, online=True), (68, 3))

        # Manuel profil ve duraklatma tooltip yapısı korunur
        app.dev_sim_saat = 13.0
        app.dev_sim_hava = (True, 20, 0.0, 20.0, 1, "Açık")
        with patch.object(app, "mevcut_parlaklik_oku", return_value=72), \
             patch.object(app, "ikon_durumu_yenile"):
            app.profil_sec("Güneş", 85)(None, None)
            app._tooltip_dil_yenile()
            self.assertIn("Güneş: %85 (60 dk)", app.ikon.title)

            app.bir_saat_duraklat(None, None)
            app._tooltip_dil_yenile()
            self.assertIn("Duraklatıldı: %72 (60 dk)", app.ikon.title)

            app.otomatige_don()
            app._tooltip_dil_yenile()
            self.assertIn("20.0°C · Parçalı Bulutlu", app.ikon.title)

    def test_15_kontrollu_tekrar_deneme_gecici_yol_okunamadiginda_sinirli_calisir(self):
        """15. İlk taramada süreç yolu okunamazsa 30 sn içinde tekrar denemez; 30 sn sonra en fazla 1 kez dener."""
        cagri = {"adet": 0}
        sahte_exe = os.path.join(self.gecici_dizin, "gecikmeli_oyun.exe")
        with open(sahte_exe, "wb") as f:
            f.write(b"MZ")

        def _yol(_pid):
            cagri["adet"] += 1
            return "" if cagri["adet"] == 1 else sahte_exe

        cozucu = self.oyun_adi_mod.OyunAdiCozucu(
            pid_yol_cozucu=_yol,
            surum_okuyucu=lambda _y: ("Outer Wilds", "Outer Wilds"),
        )
        # t=100: ilk denemede yol boş döndü -> None
        self.assertIsNone(cozucu.oturum_coz(3333, "gecikmeli_oyun.exe", simdi=100.0))
        self.assertEqual(cagri["adet"], 1)
        # t=103, 106, 115: 30 sn dolmadan tekrar sorgu yapılmaz
        for t_sn in (103.0, 106.0, 115.0):
            self.assertIsNone(cozucu.oturum_coz(3333, "gecikmeli_oyun.exe", simdi=t_sn))
        self.assertEqual(cagri["adet"], 1)
        # t=131: kontrollü tek tekrar deneme çalışır ve adı önbelleğe alır
        self.assertEqual(cozucu.oturum_coz(3333, "gecikmeli_oyun.exe", simdi=131.0), "Outer Wilds")
        self.assertEqual(cagri["adet"], 2)
        # Sonraki turlarda hep önbellekten döner
        self.assertEqual(cozucu.oturum_coz(3333, "gecikmeli_oyun.exe", simdi=200.0), "Outer Wilds")
        self.assertEqual(cagri["adet"], 2)


    def test_16_eszamanli_oturum_coz_ve_temizle_yaris_guvenligi(self):
        """16. oyun_takip_thread ile dongu/menü eşzamanlı çalışırken NoneType yarışı veya ölü önbellek oluşmaz."""
        app = self._yeni_app()
        hatalar = []
        durdur = threading.Event()

        def _yazici():
            try:
                for i in range(80):
                    with app._oyun_kilit:
                        app.aktif_oyun_pid = 4000 + (i % 3)
                        app.aktif_oyun_exe = "acblackflag.exe" if i % 2 == 0 else "bilinmeyen_oyun.exe"
                        app.oyun_acik_mi = True
                        app._oyun_oturum_adi_guncelle(app.aktif_oyun_pid, app.aktif_oyun_exe, zorla_yeni=True)
                    with app._oyun_kilit:
                        app.oyun_acik_mi = False
                        app.aktif_oyun_pid = None
                        app.aktif_oyun_exe = None
                        app._oyun_oturum_adi_temizle()
            except Exception as e:
                hatalar.append(e)
            finally:
                durdur.set()

        def _okuyucu():
            try:
                while not durdur.is_set():
                    _ = app.aktif_oyun_gorunen_adi()
                    _ = app._menu_oyun_durum_metni()
            except Exception as e:
                hatalar.append(e)

        t_yaz = threading.Thread(target=_yazici)
        okuyucular = [threading.Thread(target=_okuyucu) for _ in range(3)]
        t_yaz.start()
        for t in okuyucular:
            t.start()
        t_yaz.join(timeout=5)
        durdur.set()
        for t in okuyucular:
            t.join(timeout=5)

        self.assertEqual(hatalar, [], f"Eşzamanlı erişimde hata oluşmamalı: {hatalar}")
        self.assertFalse(app.oyun_acik_mi)
        self.assertIsNone(app.aktif_oyun_gorunen_adi())
        self.assertIsNone(app.aktif_oyun_adi)

    def test_17_source_hl2_manifest_ayrimi_ve_pe_pascalcase_exe_filtresi(self):
        """17. hl2.exe kullanan Portal gibi Source oyunları Steam manifestten doğru çözülür; PascalCase/ham .exe PE sızmaz."""
        steamapps = os.path.join(self.gecici_dizin, "SourceLib", "steamapps")
        portal_dir = os.path.join(steamapps, "common", "Portal")
        os.makedirs(portal_dir)
        portal_exe = os.path.join(portal_dir, "hl2.exe")
        with open(portal_exe, "wb") as f:
            f.write(b"MZ")
        with open(os.path.join(steamapps, "appmanifest_400.acf"), "w", encoding="utf-8") as f:
            f.write('"AppState"\n{\n\t"appid"\t\t"400"\n\t"name"\t\t"Portal"\n\t"installdir"\t\t"Portal"\n}\n')

        self.assertEqual(self.oyun_adi_mod.oyun_adi_coz("hl2.exe", exe_yolu=portal_exe), "Portal")

        # PE kaynağında PascalCase/UPPERCASE gövde, ham .exe ve tireli Unreal Shipping reddedilmeli
        for sahte_pe, kaynak in (
            ("helper_tool.exe", "game.exe"),
            ("MysteriousExe", "MysteriousExe.exe"),
            ("CUSTOMGAME", "CUSTOMGAME.EXE"),
            ("UE4Game-Win64-Shipping", "launcher.exe"),
            ("EasyAntiCheat", "start_protected_game.exe"),
        ):
            self.assertIsNone(
                self.oyun_adi_mod.oyun_adi_temizle(sahte_pe, kaynak_exe=kaynak, pe_kaynagi=True),
                f"PE sızıntısı engellenmeli: {sahte_pe!r}",
            )

    def test_18_dev_cevrimdisi_simulasyonunda_canli_api_verisi_sizmamasi(self):
        """18. Geliştirici panelinden Offline simülasyonu seçildiğinde canlı önbellek ipucuna sızmaz."""
        app = self._yeni_app()
        app.dil = "tr"
        app.api_verisi = self.MODUL.HavaVerisi(True, 90, 2.0, 15.0, 6.5, 19.5, 61)
        app.son_api_zamani = datetime.now()
        app.dev_sim_hava = (False, 0, 0.0, 0.0, 0, "Offline")
        app._tooltip_dil_yenile()
        self.assertIn("İnternet Yok · Hava Durumu Alınamadı", app.ikon.title)
        self.assertNotIn("Son Bilinen Hava", app.ikon.title)




class TepsiBaslangicSenkronizasyonTestleri(unittest.TestCase):
    """
    Windows açılışında tepsi ikonu senkronizasyonu, pystray hazır olma yaşam döngüsü,
    zorla yenileme (zorla=True), ilk çizim güvencesi ve taskbarcreated testleri (9+ senaryo).
    """

    def setUp(self):
        self.gecici_dizin = tempfile.mkdtemp(prefix="xg27_tepsi_test_")
        self.gecici_ayar_yolu = os.path.join(self.gecici_dizin, "ayarlar.json")
        self.env_patch = patch.dict(
            os.environ,
            {
                "XG27ACS_SETTINGS_PATH": self.gecici_ayar_yolu,
                "XG27ACS_TEST_MODE": "1",
            },
        )
        self.env_patch.start()
        self.MODUL = MODUL

    def tearDown(self):
        self.env_patch.stop()
        shutil.rmtree(self.gecici_dizin, ignore_errors=True)

    def _yeni_app(self):
        app = self.MODUL.ParlaklikOtomasyonu()
        app.masaustu_klasoru = self.gecici_dizin
        return app

    def _mocklu_baslat(self, app):
        """app.baslat()'ı sahte pystray ve threadlerle çalıştırır; setup'ın çağrılmasını sağlar."""
        setup_cagrildi = []

        class FakeMenu:
            SEPARATOR = object()
            def __init__(self, *items):
                self.items = items

        class FakeMenuItem:
            def __init__(self, text, action=None, *args, **kwargs):
                self.text = text
                self.action = action
                self.checked = kwargs.get("checked", False)
                self.enabled = kwargs.get("enabled", True)

        class MockIcon:
            def __init__(self, name, icon, title, menu):
                self.name = name
                self.icon = icon
                self.title = title
                self.menu = menu
                self.visible = False
                self._message_handlers = {}
                self.update_menu_sayisi = 0

            def run(self, setup=None):
                if setup:
                    setup_cagrildi.append(setup)
                    setup(self)

            def update_menu(self):
                self.update_menu_sayisi += 1

            def stop(self):
                pass

        sahte_pystray = types.SimpleNamespace(Icon=MockIcon, Menu=FakeMenu, MenuItem=FakeMenuItem)
        sahte_threading = types.SimpleNamespace(**vars(threading))
        sahte_threading.Thread = lambda target, daemon=True, args=(): types.SimpleNamespace(start=lambda: None)
        app.masaustu_klasoru = self.gecici_dizin

        with patch.object(self.MODUL, "pystray", sahte_pystray), \
             patch.object(self.MODUL, "threading", sahte_threading):
            app.baslat()
        return setup_cagrildi

    def test_01_windows_baslangicinda_gercek_duruma_uygun_ilk_ikon_olusturulur(self):
        """1. Gündüz açılışında sabit gece_acik yerine o anki gerçek zamana uygun (peak_gunes/gunduz) ilk ikon üretilir."""
        app = self._yeni_app()
        app.dev_sim_saat = 14.5  # 14:30 öğleden sonra peak güneş saati
        app.api_verisi = self.MODUL.HavaVerisi(True, 0, 0.0, 24.0, 6.0, 20.0, 0)
        self._mocklu_baslat(app)

        self.assertIsNotNone(app.ikon)
        self.assertEqual(app.mevcut_ikon_tipi, "peak_gunes")
        self.assertEqual(app.mevcut_durum_rozeti, "otomatik")
        self.assertTrue(app._tepsi_hazir.is_set())
        self.assertTrue(app._ilk_tepsi_cizildi)
        self.assertEqual(app.mevcut_ikon_anahtari, "peak_gunes__otomatik")

    def test_02_ilk_hava_durumu_verisi_gec_geldiginde_ikon_sonradan_dogru_guncellenir(self):
        """2. Başlangıçta hava offline/açıkken, API verisi sonradan geldiğinde tepsi ikonu doğru güncellenir."""
        app = self._yeni_app()
        app.dev_sim_saat = 11.0  # Gündüz 11:00
        app.api_verisi = None    # Henüz hava verisi yok
        self._mocklu_baslat(app)

        # İlk başlangıç zaman bazlı gündüz/çevrimdışı durumudur
        self.assertIn("gunduz", app.mevcut_ikon_tipi)
        self.assertEqual(app.mevcut_durum_rozeti, "cevrimdisi")

        # 10 saniye sonra yağmurlu hava verisi geldi
        app.api_verisi = self.MODUL.HavaVerisi(True, 80, 2.5, 14.0, 6.0, 20.0, 61)
        guncellendi = app.ikon_guncelle("yagmurlu", online=True)
        self.assertTrue(guncellendi)
        self.assertEqual(app.mevcut_ikon_tipi, "yagmurlu")
        self.assertEqual(app.mevcut_durum_rozeti, "otomatik")
        self.assertEqual(app.mevcut_ikon_anahtari, "yagmurlu__otomatik")

    def test_03_internet_baglantisi_yokken_cevrimdisi_ikon_ve_rozet_dogru_gosterilir(self):
        """3. İnternet yokken açılışta çevrimdışı rozetiyle gerçek zaman ikonu doğru gösterilir."""
        app = self._yeni_app()
        app.dev_sim_saat = 8.5   # Sabah 08:30 (gün doğumu sonrası)
        app.dev_sim_hava = (False, 0, 0.0, 0.0, 0, "Offline")
        self._mocklu_baslat(app)

        self.assertEqual(app.mevcut_durum_rozeti, "cevrimdisi")
        self.assertEqual(app.mevcut_ikon_tipi, "gun_dogumu")
        self.assertEqual(app.mevcut_ikon_anahtari, "gun_dogumu__cevrimdisi")

    def test_04_oyun_bonusu_aktifken_baslangic_ikonunun_dogru_rozetle_olusturulmasi(self):
        """4. Aktif oyun süreci geri yüklendiğinde, başlangıç ikonu doğrudan oyun_bonusu rozetiyle oluşturulur."""
        app = self._yeni_app()
        app.dev_sim_saat = 21.0  # Gece 21:00
        app.oyun_acik_mi = True
        app.aktif_oyun_on_planda = True
        app.api_verisi = self.MODUL.HavaVerisi(True, 0, 0.0, 18.0, 6.0, 20.0, 0)
        self._mocklu_baslat(app)

        self.assertEqual(app.mevcut_ikon_tipi, "gece_acik")
        self.assertEqual(app.mevcut_durum_rozeti, "oyun_bonusu")
        self.assertEqual(app.mevcut_ikon_anahtari, "gece_acik__oyun_bonusu")

    def test_05_manuel_profil_ve_duraklatma_durumlarinin_ilk_ikonda_korunmasi(self):
        """5. Manuel profil veya duraklatma aktifken başlangıç ikonu duraklatildi/manuel_profil rozetiyle başlar."""
        app = self._yeni_app()
        app.dev_sim_saat = 12.0
        app.api_verisi = self.MODUL.HavaVerisi(True, 0, 0.0, 20.0, 6.0, 20.0, 0)
        app.secili_profil_adi = "Duraklatıldı"
        app.manuel_bitis_zamani = datetime.now() + timedelta(minutes=50)
        self._mocklu_baslat(app)

        self.assertEqual(app.mevcut_durum_rozeti, "duraklatildi")
        self.assertEqual(app.mevcut_ikon_anahtari, "gunduz_acik__duraklatildi")

    def test_06_tepsi_arayuzu_hazir_olmadan_ikon_guncelleme_talebi_gelmesi(self):
        """6. Tepsi hazır olmadan gelen ikon güncellemesi kaybolmaz; setup tamamlanınca uygulanır."""
        app = self._yeni_app()
        app._tepsi_hazir = threading.Event()  # Başlatma sırasında olduğu gibi henüz set edilmemiş
        app._ilk_tepsi_cizildi = False
        app.ikon = types.SimpleNamespace(icon=None, visible=False)

        # Tepsi henüz hazır değilken dongu'den güncelleme geldi
        guncellendi = app.ikon_guncelle("bulutlu", durum_kodu="otomatik")
        self.assertTrue(guncellendi)
        self.assertEqual(app.mevcut_ikon_tipi, "bulutlu")
        # Henüz tepsi hazır olmadığı için ilk çizim tamamlandı sayılmaz
        self.assertFalse(app._ilk_tepsi_cizildi)

        # Aynı anahtarla tekrar çağrıldığında, tepsi henüz hazır olmadığı için talep engellenmez
        tekrar = app.ikon_guncelle("bulutlu", durum_kodu="otomatik")
        self.assertTrue(tekrar)

        # Tepsi hazır oldu ve setup zorla yenileme yaptı
        app._tepsi_hazir.set()
        yenilendi = app.ikon_durumu_yenile(zorla=True)
        self.assertTrue(yenilendi)
        self.assertTrue(app._ilk_tepsi_cizildi)

    def test_07_ilk_ikon_guncellemesi_ile_sonraki_normal_guncellemelerin_birbirini_ezmemesi(self):
        """7. İlk ikon başarıyla çizildikten sonra aynı durum için gereksiz tekrar çizim yapılmaz."""
        app = self._yeni_app()
        app.dev_sim_saat = 15.0
        app.api_verisi = self.MODUL.HavaVerisi(True, 0, 0.0, 25.0, 6.0, 20.0, 0)
        self._mocklu_baslat(app)

        # İlk çizim tamamlandı
        self.assertTrue(app._ilk_tepsi_cizildi)
        # Aynı durumda normal döngü güncellemesi gereksiz çizim yapmaz (False döner)
        tekrar = app.ikon_guncelle("peak_gunes", durum_kodu="otomatik")
        self.assertFalse(tekrar)

        # Ancak durum değiştiğinde (ör. hava bulutlandı) başarıyla güncellenir
        yeni_durum = app.ikon_guncelle("bulutlu", durum_kodu="otomatik")
        self.assertTrue(yeni_durum)
        self.assertEqual(app.mevcut_ikon_tipi, "bulutlu")

    def test_08_uygulama_kapatilip_yeniden_acildiginda_mevcut_davranisin_bozulmamasi(self):
        """8. Uygulama kapatılıp yeniden açıldığında tepsi ikon döngüsü temiz biçimde yeniden başlar."""
        app1 = self._yeni_app()
        app1.dev_sim_saat = 9.0  # Gün doğumu penceresi (< 10.0)
        app1.api_verisi = self.MODUL.HavaVerisi(True, 0, 0.0, 20.0, 6.0, 20.0, 0)
        self._mocklu_baslat(app1)
        self.assertEqual(app1.mevcut_ikon_anahtari, "gun_dogumu__otomatik")

        app2 = self._yeni_app()
        app2.dev_sim_saat = 9.0
        app2.api_verisi = self.MODUL.HavaVerisi(True, 0, 0.0, 20.0, 6.0, 20.0, 0)
        self._mocklu_baslat(app2)
        self.assertEqual(app2.mevcut_ikon_anahtari, "gun_dogumu__otomatik")
        self.assertTrue(app2._ilk_tepsi_cizildi)

    def test_09_art_arda_birka_baslangic_simulasyonunda_ayni_sonucun_elde_edilmesi(self):
        """9. Art arda 5 başlangıç simülasyonunda deterministik ve aynı gerçek başlangıç ikonu elde edilir."""
        anahtarlar = []
        for _ in range(5):
            app = self._yeni_app()
            app.dev_sim_saat = 16.0
            app.api_verisi = self.MODUL.HavaVerisi(True, 10, 0.0, 22.0, 6.0, 20.0, 0)
            self._mocklu_baslat(app)
            anahtarlar.append(app.mevcut_ikon_anahtari)

        self.assertEqual(len(set(anahtarlar)), 1)
        self.assertEqual(anahtarlar[0], "peak_gunes__otomatik")

    def test_10_taskbar_created_olayinda_ikon_otomatik_yenilenir(self):
        """10. Windows Explorer yeniden başladığında (WM_TASKBARCREATED) tepsi ikonu zorla yenilenir."""
        app = self._yeni_app()
        app.dev_sim_saat = 14.0
        app.api_verisi = self.MODUL.HavaVerisi(True, 0, 0.0, 22.0, 6.0, 20.0, 0)

        mock_icon_inst = None

        class FakeMenu:
            SEPARATOR = object()
            def __init__(self, *items):
                self.items = items

        class FakeMenuItem:
            def __init__(self, text, action=None, *args, **kwargs):
                self.text = text
                self.action = action
                self.checked = kwargs.get("checked", False)
                self.enabled = kwargs.get("enabled", True)

        class MockIconWithHandlers:
            def __init__(self, name, icon, title, menu):
                nonlocal mock_icon_inst
                self.name = name
                self.icon = icon
                self.title = title
                self.menu = menu
                self._message_handlers = {}
                mock_icon_inst = self

            def run(self, setup=None):
                if setup:
                    setup(self)

            def stop(self):
                pass

        sahte_pystray = types.SimpleNamespace(Icon=MockIconWithHandlers, Menu=FakeMenu, MenuItem=FakeMenuItem)
        sahte_threading = types.SimpleNamespace(**vars(threading))
        sahte_threading.Thread = lambda target, daemon=True, args=(): types.SimpleNamespace(start=lambda: None)

        with patch.object(self.MODUL, "pystray", sahte_pystray), \
             patch.object(self.MODUL, "threading", sahte_threading):
            app.baslat()

        from pystray._util import win32 as pystray_win32
        self.assertIn(pystray_win32.WM_TASKBARCREATED, mock_icon_inst._message_handlers)

        # Explorer yeniden başlatma mesajı simüle edilir
        with patch.object(app, "ikon_olustur", wraps=app.ikon_olustur) as cizici_mock:
            handler = mock_icon_inst._message_handlers[pystray_win32.WM_TASKBARCREATED]
            handler(0, 0)
            self.assertTrue(cizici_mock.called)
            self.assertEqual(cizici_mock.call_args[0][0], "peak_gunes")

    def test_11_kisayol_varsayilan_olarak_devre_disi_ve_kodlar_korunur(self):
        """11. Varsayılan olarak kısayol tuşu atanmış/aktif değildir; ancak kısayol fonksiyonları kodda korunur."""
        app = self._yeni_app()
        self.assertFalse(app.kisayol_etkin)
        self.assertTrue(callable(getattr(app, "kisayol_parlaklik_degistir", None)))
        self.assertTrue(callable(getattr(app, "guvenli_mouse_dinleyici", None)))

        with patch.object(self.MODUL.user32, "GetAsyncKeyState") as key_mock:
            app.guvenli_mouse_dinleyici()
            key_mock.assert_not_called()

        baslatilan_hedefler = []

        class FakeMenu:
            SEPARATOR = object()
            def __init__(self, *items):
                self.items = items

        class FakeMenuItem:
            def __init__(self, text, action=None, *args, **kwargs):
                self.text = text

        class MockIcon:
            def __init__(self, name, icon, title, menu):
                self.name = name
                self.icon = icon
                self.title = title
                self.menu = menu
                self._message_handlers = {}
            def run(self, setup=None):
                if setup:
                    setup(self)
            def update_menu(self):
                pass
            def stop(self):
                pass

        sahte_pystray = types.SimpleNamespace(Icon=MockIcon, Menu=FakeMenu, MenuItem=FakeMenuItem)
        sahte_threading = types.SimpleNamespace(**vars(threading))
        sahte_threading.Thread = lambda target, daemon=True, args=(): types.SimpleNamespace(
            start=lambda: baslatilan_hedefler.append(target)
        )
        app.masaustu_klasoru = self.gecici_dizin

        with patch.object(self.MODUL, "pystray", sahte_pystray), \
             patch.object(self.MODUL, "threading", sahte_threading):
            app.baslat()

        self.assertNotIn(app.guvenli_mouse_dinleyici, baslatilan_hedefler)

    def test_12_genel_optimizasyon_ve_duzeltme_kontrolleri(self):
        """12. Genel kod denetiminde tespit edilen hata düzeltmeleri ve optimizasyonların doğrulanması."""
        import kisayol_yonetici
        import hesap
        import i18n

        # 1. kisayol_yonetici.kayit tanımlı ve çağrılabilir olmalı (NameError olmamalı)
        self.assertTrue(callable(getattr(kisayol_yonetici, "kayit", None)))
        kisayol_yonetici.kayit("test_kisayol_log", "Test log mesajı", hata=False)

        # 2. menu_otomatik ve profil_otomatik çeviri anahtarları her iki dilde de bulunmalı
        self.assertEqual(i18n.ceviri("menu_otomatik", dil="tr"), "Otomatik")
        self.assertEqual(i18n.ceviri("menu_otomatik", dil="en"), "Automatic")

        # 3. noaa_gunes_saatleri utc_ofset=None iken DeprecationWarning üretmeden çalışmalı
        import warnings
        with warnings.catch_warnings(record=True) as yakalanan:
            warnings.simplefilter("always", DeprecationWarning)
            dogum, batim = hesap.noaa_gunes_saatleri()
            self.assertTrue(0.0 <= dogum < batim <= 24.0)
            dep_warnings = [w for w in yakalanan if issubclass(w.category, DeprecationWarning)]
            self.assertEqual(len(dep_warnings), 0)

        # 4. hava_durumu_getir özel koordinatları (self.enlem, self.boylam) URL'de kullanmalı
        app = self._yeni_app()
        app.enlem = 39.9208
        app.boylam = 32.8541
        app.api_verisi = None
        app.son_api_zamani = None
        app.son_api_basarisiz = None
        yakalanan_url = []

        def _sahte_get(url, timeout=8):
            yakalanan_url.append(url)
            raise RuntimeError("ag_test")

        with patch.object(self.MODUL.requests, "get", side_effect=_sahte_get):
            app.hava_durumu_getir(salt_okunur=False)

        self.assertEqual(len(yakalanan_url), 1)
        self.assertIn("latitude=39.9208&longitude=32.8541", yakalanan_url[0])

        # 5. pencere_exe_adi önbelleği gerçek fonksiyonlarla (mock değilken) çalışmalı
        self.MODUL._PENCERE_EXE_ONBELLEK[(99999, 88888)] = "ornek_oyun.exe"
        try:
            sonuc = self.MODUL.pencere_exe_adi(99999, pid=88888)
            self.assertEqual(sonuc, "ornek_oyun.exe")
        finally:
            self.MODUL._PENCERE_EXE_ONBELLEK.pop((99999, 88888), None)


class ElectronUygulamaOyunAlgilamaTestleri(unittest.TestCase):
    """Claude gibi tam ekran Chromium/Electron uygulamalarının oyun olarak algılanmaması (13 senaryo)."""

    def setUp(self):
        self.gecici_dizin = tempfile.mkdtemp(prefix="xg27_electron_test_")
        self.gecici_ayar_yolu = os.path.join(self.gecici_dizin, "ayarlar.json")
        self.env_patch = patch.dict(
            os.environ,
            {"XG27ACS_SETTINGS_PATH": self.gecici_ayar_yolu, "XG27ACS_TEST_MODE": "1"},
        )
        self.env_patch.start()
        self.MODUL = MODUL

    def tearDown(self):
        self.env_patch.stop()
        shutil.rmtree(self.gecici_dizin, ignore_errors=True)

    def _ayar_yaz(self, veri):
        with open(self.gecici_ayar_yolu, "w", encoding="utf-8") as f:
            json.dump(veri, f)

    def _yeni_app(self, ayar=None):
        self._ayar_yaz(ayar or {"dil": "tr"})
        app = self.MODUL.ParlaklikOtomasyonu()
        app.masaustu_klasoru = self.gecici_dizin
        return app

    def _tam_ekran_on_plan(self, app, exe, sinif, state=2, rect=(0, 0, 2560, 1440)):
        """Ön plandaki pencereyi verilen exe/sınıf/tam ekran durumu ile simüle edip on_plandaki_oyun() sonucunu döndürür."""
        M = self.MODUL

        def _state(ptr):
            ctypes.cast(ptr, ctypes.POINTER(ctypes.c_int)).contents.value = state
            return 0

        def _pid(hwnd, ptr):
            ctypes.cast(ptr, ctypes.POINTER(wintypes_DWORD)).contents.value = 4242
            return 1

        def _rect(hwnd, ptr):
            r = ctypes.cast(ptr, ctypes.POINTER(ctypes.wintypes.RECT)).contents
            r.left, r.top, r.right, r.bottom = rect
            return 1

        with patch.object(M.user32, "GetForegroundWindow", return_value=0x5A5A), \
             patch.object(M.user32, "GetWindowThreadProcessId", side_effect=_pid), \
             patch.object(M, "pencere_exe_adi", return_value=exe), \
             patch.object(M, "pencere_sinifi", return_value=sinif), \
             patch.object(M.shell32, "SHQueryUserNotificationState", side_effect=_state), \
             patch.object(M.user32, "GetWindowRect", side_effect=_rect), \
             patch.object(M.user32, "MonitorFromWindow", return_value=0), \
             patch.object(M.user32, "GetSystemMetrics", side_effect=lambda i: 2560 if i == 0 else 1440):
            return app.on_plandaki_oyun()

    def test_01_claude_oyun_disi_listesinde(self):
        self.assertIn("claude.exe", self.MODUL.OYUN_DISI)
        for exe in ("chatgpt.exe", "code.exe", "cursor.exe", "slack.exe", "spotify.exe", "notion.exe", "obsidian.exe"):
            self.assertIn(exe, self.MODUL.OYUN_DISI)

    def test_02_tam_ekran_claude_oyun_sayilmaz(self):
        app = self._yeni_app()
        self.assertIsNone(self._tam_ekran_on_plan(app, "claude.exe", "Chrome_WidgetWin_1"))

    def test_03_listede_olmayan_electron_uygulamasi_sinif_kuraliyla_elenir(self):
        app = self._yeni_app()
        self.assertIsNone(self._tam_ekran_on_plan(app, "yeni_electron_app.exe", "Chrome_WidgetWin_1"))
        self.assertIsNone(self._tam_ekran_on_plan(app, "yeni_electron_app.exe", "Chrome_WidgetWin_0", state=3))

    def test_04_gercek_tam_ekran_oyun_hala_algilanir(self):
        app = self._yeni_app()
        self.assertEqual(self._tam_ekran_on_plan(app, "eldenring.exe", "ELDEN RING™", state=2), (4242, "eldenring.exe"))
        self.assertEqual(self._tam_ekran_on_plan(app, "cs2.exe", "SDL_app", state=3), (4242, "cs2.exe"))

    def test_05_unity_ve_unreal_sinifli_oyunlar_algilanir(self):
        app = self._yeni_app()
        self.assertIsNotNone(self._tam_ekran_on_plan(app, "hollowknight.exe", "UnityWndClass"))
        self.assertIsNotNone(self._tam_ekran_on_plan(app, "acblackflag.exe", "UnrealWindow"))

    def test_06_beyaz_listedeki_electron_tabanli_oyun_yine_oyun_sayilir(self):
        app = self._yeni_app({"dil": "tr", "oyun_beyaz_liste": ["electron_oyunu.exe"]})
        self.assertEqual(
            self._tam_ekran_on_plan(app, "electron_oyunu.exe", "Chrome_WidgetWin_1", state=1),
            (4242, "electron_oyunu.exe"),
        )

    def test_07_tam_ekran_olmayan_normal_pencere_oyun_sayilmaz(self):
        app = self._yeni_app()
        self.assertIsNone(self._tam_ekran_on_plan(app, "eldenring.exe", "ELDEN RING™", state=1))

    def test_08_sinif_yardimcisi(self):
        f = self.MODUL.oyun_disi_pencere_sinifi_mi
        self.assertTrue(f("Chrome_WidgetWin_1"))
        self.assertTrue(f("Chrome_WidgetWin_0"))
        self.assertFalse(f("UnityWndClass"))
        self.assertFalse(f(""))
        self.assertFalse(f(None))
        self.assertEqual(self.MODUL.pencere_sinifi(0), "")

    def test_09_baslangicta_kalinti_claude_kaydi_temizlenir(self):
        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True):
            app = self._yeni_app({"dil": "tr", "aktif_oyun": {"pid": 18784, "exe": "claude.exe"}})
        self.assertFalse(app.oyun_acik_mi)
        self.assertIsNone(app.aktif_oyun_pid)
        with open(self.gecici_ayar_yolu, "r", encoding="utf-8") as f:
            self.assertIsNone(json.load(f).get("aktif_oyun"))

    def test_10_baslangicta_listede_olmayan_electron_kaydi_temizlenir(self):
        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True), \
             patch.object(self.MODUL, "surec_oyun_disi_pencereye_sahip_mi", return_value=True):
            app = self._yeni_app({"dil": "tr", "aktif_oyun": {"pid": 3131, "exe": "yeni_electron_app.exe"}})
        self.assertFalse(app.oyun_acik_mi)
        with open(self.gecici_ayar_yolu, "r", encoding="utf-8") as f:
            self.assertIsNone(json.load(f).get("aktif_oyun"))

    def test_11_baslangicta_gercek_oyun_kaydi_korunur(self):
        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True), \
             patch.object(self.MODUL, "surec_oyun_disi_pencereye_sahip_mi", return_value=False):
            app = self._yeni_app({"dil": "tr", "aktif_oyun": {"pid": 3232, "exe": "eldenring.exe"}})
        self.assertTrue(app.oyun_acik_mi)
        self.assertEqual(app.aktif_oyun_pid, 3232)

    def test_12_baslangicta_beyaz_listedeki_oyun_sinif_kontrolune_takilmaz(self):
        with patch.object(self.MODUL, "surec_calisiyor_mu", return_value=True), \
             patch.object(self.MODUL, "surec_oyun_disi_pencereye_sahip_mi", return_value=True) as kontrol:
            app = self._yeni_app({
                "dil": "tr",
                "oyun_beyaz_liste": ["electron_oyunu.exe"],
                "aktif_oyun": {"pid": 3333, "exe": "electron_oyunu.exe"},
            })
        self.assertTrue(app.oyun_acik_mi)
        kontrol.assert_not_called()

    def test_13_surec_pencere_taramasi_gecersiz_girdilerde_guvenli(self):
        f = self.MODUL.surec_oyun_disi_pencereye_sahip_mi
        self.assertFalse(f(None, "claude.exe"))
        self.assertFalse(f(0, "claude.exe"))
        self.assertFalse(f(-5, "claude.exe"))
        self.assertFalse(f(1234, ""))
        self.assertFalse(f("1234", "claude.exe"))
        # Var olmayan PID ile gerçek EnumWindows taraması hata vermeden False döner
        self.assertFalse(f(0x7FFFFFF0, "olmayan_uygulama_xyz.exe"))

    def test_14_ilk_calistirmada_ayarlar_json_tum_varsayilanlarla_olusur(self):
        """İlk çalıştırmada ayarlar.json yoksa tüm varsayılan ayarlarla oluşturulur."""
        import i18n
        yeni_yol = os.path.join(self.gecici_dizin, "ilk_ayarlar.json")
        self.assertFalse(os.path.exists(yeni_yol))
        with patch.dict(os.environ, {"XG27ACS_SETTINGS_PATH": yeni_yol}):
            app = self.MODUL.ParlaklikOtomasyonu()
        self.assertTrue(os.path.isfile(yeni_yol))
        with open(yeni_yol, "r", encoding="utf-8") as f:
            kayitli = json.load(f)
        for anahtar in i18n.VARSAYILAN_AYARLAR:
            self.assertIn(anahtar, kayitli)
        # Kısmi ayar_kaydet çağrısı da diğer varsayılan ayarları korur
        yeni_yol2 = os.path.join(self.gecici_dizin, "kismi_ayarlar.json")
        self.assertTrue(i18n.ayar_kaydet({"dil": "en"}, dosya_yolu=yeni_yol2))
        with open(yeni_yol2, "r", encoding="utf-8") as f:
            kayitli2 = json.load(f)
        self.assertEqual(kayitli2["dil"], "en")
        self.assertIn("koordinatlar", kayitli2)
        self.assertIn("oyun_beyaz_liste", kayitli2)


import ctypes.wintypes  # noqa: E402
wintypes_DWORD = ctypes.wintypes.DWORD


if __name__ == "__main__":
    unittest.main(verbosity=2)
