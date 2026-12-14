"""
XG27ACS Akıllı Parlaklık — Dil ve Çeviri Altyapısı (TR / EN)
Kullanıcı ayarlarını (ayarlar.json) okur/yazar ve metinleri çevirir.
"""

import copy
import json
import os
import sys
import threading
import time

def uygulama_dizini():
    """Uygulamanın çalıştığı kalıcı dizini döndürür (PyInstaller uyumlu)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))

KLASOR = uygulama_dizini()

def ayarlar_dosya_yolu():
    """Ortam değişkeni varsa onu, yoksa uygulama dizinindeki ayarlar.json yolunu döndürür."""
    return os.environ.get("XG27ACS_SETTINGS_PATH", os.path.join(KLASOR, "ayarlar.json"))

AYARLAR_YOLU = ayarlar_dosya_yolu()
DIL_DESTEGI = ("tr", "en")
VARSAYILAN_DIL = "tr"

CEVIRILER = {
    "tr": {
        # Dil Menüsü
        "menu_dil": "Dil / Language",
        "menu_dil_tr": "Türkçe",
        "menu_dil_en": "English",

        # Ana Menü Öğeleri
        "menu_verileri_guncelle": "Verileri Güncelle",
        "menu_profiller": "Profiller",
        "menu_duraklat": "Duraklat (1 saat)",
        "menu_gelistirici": "Geliştirici (Dev)",
        "menu_cikis": "Çıkış",

        # Menü Durum Bilgileri
        "menu_oyun_aktif_on_plan": "Oyun Durumu: Aktif - Ön Planda{exe}",
        "menu_oyun_aktif_arka_plan": "Oyun Durumu: Aktif - Arka Planda{exe}",
        "menu_oyun_pasif": "Oyun Durumu: Aktif Değil",
        "menu_son_algilama": "Son Algılama: {tur} – {ad} ({saat})",
        "menu_son_algilama_adsiz": "Son Algılama: {tur} ({saat})",
        "menu_son_algilama_yok": "Son Algılama: Yok",
        "tur_oyun": "Oyun",
        "tur_ders": "Ders",
        "menu_oyun_bonusu_aktif": "Oyun Bonusu: Uygulanıyor (+%{bonus})",
        "menu_oyun_bonusu_pasif": "Oyun Bonusu: Uygulanmıyor",
        "menu_temel_hedef": "Temel Otomatik Hedef: %{hedef}",
        "menu_bonuslu_hedef": "Bonuslu Hedef: %{hedef}",
        "menu_hedef_parlaklik": "Hedef Parlaklık: %{hedef}",
        "menu_monitor_parlaklik": "Mevcut Monitör Parlaklığı: %{parlaklik}",
        "menu_monitor_parlaklik_okunamadi": "Mevcut Monitör Parlaklığı: Okunamadı (DDC/CI)",

        # Profiller Menüsü
        "profil_otomatik": "Otomatik",
        "menu_otomatik": "Otomatik",
        "profil_gunes": "Güneş (%85)",
        "profil_gunduz": "Gündüz (%75)",
        "profil_bulutlu": "Bulutlu (%71)",
        "profil_sabah": "Sabah (%65)",
        "profil_gece": "Gece (%65)",
        "profil_derin_gece": "Derin Gece (%60)",
        "profil_oyun": "Oyun (+%8 / +%12)",

        # Geliştirici Menüsü
        "dev_menu_ikon_onizleme": "İkon Önizleme ve Test...",
        "dev_menu_simge_testi": "Simge Testi (İkon Seç)",
        "dev_menu_saat_sim": "Saat Simülasyonu",
        "dev_menu_hava_sim": "Hava Simülasyonu",
        "dev_menu_gecis_testi": "Geçiş Efekti Testi",
        "dev_menu_durum_raporu": "Canlı Durum Raporu",
        "dev_menu_log_ac": "Log Dosyasını Aç",
        "dev_menu_sifirla": "Simülasyonları Sıfırla",

        # Simge Testi Seçenekleri
        "dev_ikon_otomatik": "Otomatik Simge",
        "dev_ikon_gun_dogumu": "Gün Doğumu (Ufuk Çizgisi)",
        "dev_ikon_gunduz_acik": "Öğle (Açık Güneş)",
        "dev_ikon_peak_gunes": "Peak Güneş (Akkor Korona)",
        "dev_ikon_gun_batimi": "Gün Batımı (Alacakaranlık)",
        "dev_ikon_gece_acik": "Gece (Açık Hilal)",
        "dev_ikon_derin_gece": "Derin Gece (Uyku Teması)",
        "dev_ikon_sabah": "Sabah (Geliştirici)",
        "dev_ikon_parcali_bulutlu_gunduz": "Parçalı Bulutlu (Gündüz)",
        "dev_ikon_gun_batimi_parcali_bulutlu": "Parçalı Bulutlu (Gün Batımı)",
        "dev_ikon_parcali_bulutlu_gece": "Parçalı Bulutlu (Gece)",
        "dev_ikon_bulutlu": "Bulutlu",
        "dev_ikon_sisli": "Sisli",
        "dev_ikon_yagmurlu": "Yağmurlu (Gündüz)",
        "dev_ikon_gun_batimi_yagmurlu": "Gün Batımında Yağmur",
        "dev_ikon_gece_yagmurlu": "Gece Yağmurlu",
        "dev_ikon_karli": "Kar Yağışlı (Gündüz)",
        "dev_ikon_gun_batimi_karli": "Gün Batımında Kar",
        "dev_ikon_gece_karli": "Gece Kar Yağışlı",
        "dev_ikon_firtina": "Fırtına (Şimşek)",
        "dev_ikon_gun_batimi_firtina": "Gün Batımında Fırtına",
        "dev_ikon_gece_firtina": "Gece Fırtına (Ay+Şimşek)",
        "dev_ikon_cevrimdisi": "Çevrimdışı (Offline)",

        # Saat Simülasyonu Seçenekleri
        "dev_saat_gercek": "Gerçek Saat",
        "dev_saat_0300": "03:00 - Derin Gece (%60)",
        "dev_saat_0830": "08:30 - Sabah (%65)",
        "dev_saat_1245": "12:45 - Öğlen Geçişi (%70)",
        "dev_saat_1530": "15:30 - Güneş Vurma (Peak)",
        "dev_saat_1815": "18:15 - Akşamüstü Batış",
        "dev_saat_2130": "21:30 - Gece Modu (%65)",
        "dev_saat_2345": "23:45 - Gece Geçişi (%62)",

        # Hava Simülasyonu Seçenekleri
        "dev_hava_canli": "Canlı İstanbul Verisi",
        "dev_hava_acik_ilik": "Açık Ilık (20°C, %0 Bulut)",
        "dev_hava_kavurucu_gunes": "Kavurucu Güneş (30°C, Peak %85)",
        "dev_hava_kapali_bulutlu": "Kapalı Bulutlu (15°C, %85 Bulut)",
        "dev_hava_yagmurlu": "Yağmurlu (13°C, 3.5mm Yağış)",
        "dev_hava_kar_yagisi": "Kar Yağışı (0°C, WMO 73)",
        "dev_hava_kar_saganagi": "Kar Sağanağı (-2°C, WMO 85)",
        "dev_hava_firtina": "Fırtına (Şimşek Kodu 95)",
        "dev_hava_offline": "İnternet Kesik (Offline)",

        # Tooltip & Durum Metinleri
        "tooltip_baslatiliyor": "XG27ACS Akıllı Parlaklık Başlatılıyor...",
        "tooltip_online_manuel": "İstanbul: {sicaklik}°C | Bulut:%{bulut} | Yağış:{yagis}mm\n{etiket}: %{hedef} ({kalan_dk} dk)",
        "tooltip_offline_manuel": "İnternet Yok\n{etiket}: %{hedef} ({kalan_dk} dk)",
        "tooltip_online_oto": "İstanbul: {sicaklik}°C · {hava} | Bulut:%{bulut} | Yağış:{yagis}mm\nParlaklık: %{hedef} · {mod}",
        "tooltip_offline_oto": "{hava_bilgisi}\nParlaklık: %{hedef} · {mod}",
        "tooltip_oyun_bilinen": "{oyun} Oynanıyor (+%{bonus})",
        "tooltip_oyun_bilinmeyen": "Oyun Oynanıyor (+%{bonus})",
        "tooltip_hava_ozet": "İstanbul: {sicaklik}°C · {hava}",
        "tooltip_hava_kompakt": "{sicaklik}°C · {hava}",
        "tooltip_parlaklik_profil": "Parlaklık: %{hedef} · {profil}",
        "tooltip_cevrimdisi_son_hava": "İnternet Yok · Son Bilinen Hava: {hava}",
        "tooltip_cevrimdisi_hava_yok": "İnternet Yok · Hava Durumu Alınamadı",
        "tooltip_cevrimdisi_kisa_son_hava": "İnternet Yok · Son Hava: {hava}",
        "tooltip_cevrimdisi_kisa_yok": "İnternet Yok",
        "profil_sinirli_mod": "Sınırlı Mod",
        "hava_acik": "Açık",
        "hava_parcali_bulutlu": "Parçalı Bulutlu",
        "hava_bulutlu": "Bulutlu",
        "hava_yagmurlu": "Yağmurlu",
        "hava_kar_yagisli": "Kar Yağışlı",
        "hava_sisli": "Sisli",
        "hava_firtinali": "Fırtınalı",
        "etiket_kisayol": "Kısayol",
        "etiket_oyun": "Oyun (+%{bonus})",
        "etiket_manuel": "Manuel",
        "etiket_manuel_ayar": "Manuel Ayar",
        "etiket_duraklatildi": "Duraklatıldı",
        "mod_internet_yok": "İnternet Yok (Sınırlı Mod)",
        "mod_oyun_ekle": "{mod} + Oyun +%{bonus}",

        # Mod Çevirileri
        "mod_sabah": "Sabah",
        "mod_gunduz": "Gündüz",
        "mod_ogleden_sonra": "Öğleden Sonra",
        "mod_aksamustu": "Akşamüstü",
        "mod_gece_modu": "Gece Modu",
        "mod_gece_gecisi": "Gece Geçişi",
        "mod_derin_gece": "Derin Gece",
        "mod_gunes_vuruyor": "Odaya Güneş Vuruyor",
        "ek_firtinali": " (Fırtınalı)",
        "ek_kar_yagisli": " (Kar Yağışlı)",
        "ek_yagisli": " (Yağışlı)",
        "ek_sisli": " (Sisli)",
        "ek_bulutlu": " (Bulutlu)",

        # Profil Adları Görünümü
        "profil_adi_gunes": "Güneş",
        "profil_adi_gunduz": "Gündüz",
        "profil_adi_bulutlu": "Bulutlu",
        "profil_adi_sabah": "Sabah",
        "profil_adi_gece": "Gece",
        "profil_adi_derin_gece": "Derin Gece",
        "profil_adi_oyun_modu": "Oyun Modu",
        "profil_adi_duraklatildi": "Duraklatıldı",
        "profil_adi_manuel_ayar": "Manuel Ayar",
        "profil_adi_yok": "Yok (Otomatik)",

        # Mesaj Kutuları (MessageBox)
        "msg_baslik_ana": "XG27ACS Akıllı Parlaklık",
        "msg_baslik_uyari": "XG27ACS Akıllı Parlaklık - Servis Uyarısı",
        "msg_baslik_hata": "XG27ACS Akıllı Parlaklık Hatası",
        "msg_baslik_rapor": "XG27ACS Geliştirici Tanılama Raporu",
        "msg_tek_ornek_hata": (
            "XG27ACS Akıllı Parlaklık servisi başlatılamadı.\n\n"
            "Tek örnek kilidi (mutex) oluşturulamadı (Windows hata kodu: {hata}). "
            "Servis büyük olasılıkla başka bir yetkiyle zaten çalışıyor; "
            "çift çalışmayı önlemek için bu kopya kapatıldı."
        ),
        "msg_zaten_calisiyor_yenilendi": (
            "XG27ACS Akıllı Parlaklık servisi zaten sistem tepsisinde aktif olarak çalışıyor.\n\n"
            "Mevcut hava durumu ve parlaklık verileri şimdi yenilendi."
        ),
        "msg_zaten_calisiyor_iletilemedi": (
            "XG27ACS Akıllı Parlaklık servisi zaten sistem tepsisinde aktif olarak çalışıyor.\n\n"
            "Yenileme isteği mevcut servise iletilemedi; servis kendi zamanlamasıyla güncellenmeye devam edecek."
        ),
        "msg_zombi_mutex": (
            "XG27ACS Akıllı Parlaklık servisinin bir arka plan süreci algılandı; "
            "ancak sistem tepsisi simgesi (arayüz) bulunamadı veya yanıt vermiyor.\n\n"
            "Olası nedenler:\n"
            "• Servis başka bir kullanıcı oturumunda veya arka planda tepsi arayüzü olmadan çalışıyor olabilir.\n"
            "• Sistem tepsisi başlatılırken beklenmeyen bir sorun oluşmuş veya Explorer kilitlenmiş olabilir.\n\n"
            "Çift servis çalışmasını ve donanım çakışmasını önlemek için yeni kopya başlatılmadı.\n"
            "Sorunu gidermek için Görev Yöneticisi'nden eski süreci sonlandırabilir veya 'hata_kaydi.log' dosyasını inceleyebilirsiniz."
        ),
        "msg_baslatma_hatasi": (
            "XG27ACS Akıllı Parlaklık başlatılırken beklenmeyen bir hata oluştu:\n"
            "{hata}\n\n"
            "Ayrıntılı bilgi için 'hata_kaydi.log' dosyasını inceleyebilirsiniz."
        ),

        # Geliştirici Tanılama Raporu
        "rapor_bolum_donanim": "--- DONANIM & PARLAKLIK ---",
        "rapor_mevcut_donanim": "• Mevcut Donanım (DDC): %{mevcut}",
        "rapor_baz_hedef": "• Hesaplanan Baz Hedef: %{hedef} ({mod})",
        "rapor_aktif_profil": "• Aktif Profil / Manuel: {profil}",
        "rapor_oyun_durumu": "• Oyun Durumu: {durum} ({konum}{exe})",
        "rapor_oyun_bonusu": "• Oyun Bonusu: {bonus}",
        "rapor_bolum_meteoroloji": "--- METEOROLOJİ & ZAMAN ---",
        "rapor_baglanti": "• Bağlantı: {baglanti}",
        "rapor_hava_detay": "• Sıcaklık: {sicaklik}°C | Bulut: %{bulut} | Yağış: {yagis} mm",
        "rapor_gun_saatleri": "• Gün Doğumu: {dogum} | Gün Batımı: {batim}",
        "rapor_aktif_simge": "• Aktif Simge Kodu: {ikon} (Rozet: {rozet})",
        "rapor_bolum_dev": "--- GELİŞTİRİCİ SİMÜLASYONU ---",
        "rapor_saat_modu": "• Saat Modu: {saat_sim}",
        "rapor_hava_modu": "• Hava Modu: {hava_sim}",
        "rapor_zorlanan_simge": "• Zorlanan Simge: {simge}",
        "durum_aktif": "Aktif",
        "durum_aktif_degil": "Aktif Değil",
        "durum_on_plan": "Ön Planda",
        "durum_arka_plan": "Arka Planda",
        "durum_uygulanmiyor": "Uygulanmıyor",
        "durum_cevrimici": "Çevrimiçi",
        "durum_cevrimdisi": "Çevrimdışı",
        "durum_gercek_zaman": "Gerçek Zaman",
        "durum_canli_api": "Canlı API",

        # İkon Önizleme ve Test Paneli
        "panel_baslik": "XG27ACS Akıllı Parlaklık — İkon Önizleme ve Test Paneli",
        "panel_sekme_ikon": "🎨  İkon Önizleme & Boyut Karşılaştırması",
        "panel_sekme_dev": "⚙️  Geliştirici & Canlı Simülasyon Paneli",
        "panel_ust_baslik": "Dinamik İkon Önizleme ve Gerçek Zamanlı Tepsi Deneme Paneli",
        "panel_ust_aciklama": "Bu panel diskteki gerçek .png ve .ico varlıklarını görüntüler. Masaüstü kısayoluna dokunulmaz.",
        "panel_hava_baslik": "A) Temel Hava Durumu İkonları (17 Sınıf — Tıklayarak Seçin):",
        "panel_rozet_baslik": "B) Uygulama Durum Rozetleri (Sağ Alt Köşe — Tıklayarak Seçin):",
        "panel_lbl_hava_kodu": "Hava Durumu Kodu:",
        "panel_lbl_durum_rozeti": "Durum Rozeti:",
        "panel_lbl_anahtar": "Anahtar: {anahtar}",
        "panel_lbl_ico": "ICO: {ico} [{durum}]",
        "panel_lbl_png": "PNG: temel_{h}.png + rozet_{r}.png",
        "panel_lbl_kisayol_salt_okunur": "• Masaüstü Kısayolu: Salt Okunur\n  (Gerçek .lnk dosyası değiştirilmez)",
        "panel_lbl_master_onizleme": "Master Önizleme (256×256):",
        "panel_lbl_coklu_boyut": "Çoklu Boyut Karşılaştırması (1:1 Gerçek Boyutlar):",
        "panel_boyut_48": "48×48\nMasaüstü",
        "panel_boyut_32": "32×32\nGörev Çubuğu",
        "panel_boyut_24": "24×24\nTepsi Canlı",
        "panel_boyut_16": "16×16\nTepsi Küçük",
        "panel_lbl_piksel_buyutme": "Piksel Büyütme (4x / 8x Okunabilirlik Kontrolü):",
        "panel_zoom_32": "32×32 (4x Büyütülmüş)",
        "panel_zoom_16": "16×16 (8x Büyütülmüş)",
        "panel_tepsi_durumu_gercek": "Tepsi Durumu: Gerçek Simge Aktif (Canlı Servis Çalışıyor)",
        "panel_tepsi_durumu_gecici": "⚠️ DİKKAT: Tepsi ikonunda geçici önizleme devrede: {anahtar} (Servis ayarları etkilenmez)",
        "panel_btn_onizle": "🔍  Önizle",
        "panel_btn_tepsi_dene": "🚀  Tepsi İkonunda Geçici Dene",
        "panel_btn_gercek_durum": "🔄  Gerçek Duruma Dön",
        "panel_btn_kapat": "❌  Kapat",
        "panel_dev_baslik": "⚙️ Canlı Geliştirici & Simülasyon Kontrol Merkezi",
        "panel_dev_aciklama": "Tepsi menüsü kapanmadan saat, hava ve profilleri tek tıkla deneyebilirsiniz. Ayarlar anında döngüye yansır.",
        "panel_dev_canli_durum_bekleniyor": "Canlı Durum Okunuyor...",
        "panel_dev_saat_baslik": "Saat Simülasyonu:",
        "panel_dev_hava_baslik": "Hava Durumu Simülasyonu:",
        "panel_dev_profil_baslik": "Manuel Profiller & Aksiyonlar:",
        "panel_btn_sim_sifirla": "🔄  Simülasyonları Sıfırla",
        "panel_btn_verileri_guncelle": "⚡  Verileri Güncelle",
        "panel_btn_log_ac": "📝  Log Dosyasını Aç",
        "panel_mevcut": "Mevcut",
        "panel_yok": "Yok",
        "panel_hata": "Önizleme Hatası: {hata}",
        "panel_canli_durum": "• Donanım: %{mevcut} | Hedef: %{hedef} ({mod}) | Profil: {profil}\n• Saat: {saat_sim} | Hava: {hava_sim} | Aktif Simge: {simge} (Rozet: {rozet})",
        "panel_saat_gercek": "Gerçek Zaman",
        "panel_saat_0300": "03:00 (Derin Gece)",
        "panel_saat_0830": "08:30 (Sabah)",
        "panel_saat_1245": "12:45 (Öğlen)",
        "panel_saat_1530": "15:30 (Peak Güneş)",
        "panel_saat_1815": "18:15 (Batış)",
        "panel_saat_2130": "21:30 (Gece)",
        "panel_saat_2345": "23:45 (Geçiş)",
        "panel_hava_gun_dogumu": "Gün Doğumu",
        "panel_hava_gunduz_acik": "Öğle Güneş",
        "panel_hava_peak_gunes": "Peak Güneş",
        "panel_hava_gun_batimi": "Gün Batımı",
        "panel_hava_gece_acik": "Gece Açık",
        "panel_hava_derin_gece": "Derin Gece",
        "panel_hava_parcali_bulutlu_gunduz": "Parçalı Gündüz",
        "panel_hava_parcali_bulutlu_gece": "Parçalı Gece",
        "panel_hava_gun_batimi_parcali_bulutlu": "Gün Batımı Parçalı",
        "panel_hava_bulutlu": "Bulutlu",
        "panel_hava_sisli": "Sisli",
        "panel_hava_yagmurlu": "Yağmurlu (Gündüz)",
        "panel_hava_gun_batimi_yagmurlu": "Gün Batımı Yağmur",
        "panel_hava_gece_yagmurlu": "Gece Yağmurlu",
        "panel_hava_karli": "Kar Yağışlı (Gündüz)",
        "panel_hava_gun_batimi_karli": "Gün Batımı Kar",
        "panel_hava_gece_karli": "Gece Kar",
        "panel_hava_firtina": "Fırtına (Gündüz)",
        "panel_hava_gun_batimi_firtina": "Gün Batımı Fırtına",
        "panel_hava_gece_firtina": "Gece Fırtına",
        "panel_hava_cevrimdisi": "Çevrimdışı",
        "panel_hava_sabah": "Sabah (Dev)",
        "panel_rozet_otomatik_ad": "Otomatik",
        "panel_rozet_otomatik_aciklama": "Temiz (Rozetsiz)",
        "panel_rozet_manuel_ayar_ad": "Manuel Ayar",
        "panel_rozet_manuel_ayar_aciklama": "Camgöbeği Slider",
        "panel_rozet_manuel_profil_ad": "Manuel Profil",
        "panel_rozet_manuel_profil_aciklama": "Zümrüt Tik",
        "panel_rozet_duraklatildi_ad": "Duraklatıldı",
        "panel_rozet_duraklatildi_aciklama": "Amber (||)",
        "panel_rozet_cevrimdisi_ad": "Çevrimdışı",
        "panel_rozet_cevrimdisi_aciklama": "Gri Çizgi",
        "panel_rozet_hata_ad": "Kritik Hata",
        "panel_rozet_hata_aciklama": "Kırmızı (!)",
        "panel_rozet_oyun_bonusu_ad": "Oyun Bonusu",
        "panel_rozet_oyun_bonusu_aciklama": "Mor Gamepad",
        "profil_ders": "Ders / Okuma (+%3 / +%5)",
        "etiket_ders": "Ders/Okuma",
        "etiket_ders_bonus": "Ders Bonusu",
        "menu_ders_aktif": "📖 Ders / Okuma Modu Aktif",
        "menu_ders_durum_aktif_on_plan": "Ders Durumu: Aktif - Ön Planda{exe}",
        "menu_ders_durum_aktif_arka_plan": "Ders Durumu: Aktif - Arka Planda{exe}",
        "menu_ders_durum_pasif": "Ders Durumu: Aktif Değil",
        "menu_ders_bonusu_aktif": "Ders Bonusu: Uygulanıyor (+%{bonus})",
        "menu_ders_bonusu_pasif": "Ders Bonusu: Uygulanmıyor",
        "menu_ders_bonuslu_hedef": "Ders Bonusuyla Hedef: %{hedef}",
        "mod_ders_ekle": "{mod} + Ders +%{bonus}",
        "rozet_ders_bonusu": "Ders Bonusu",
        "panel_rozet_ders_bonusu_ad": "Ders Bonusu",
        "panel_rozet_ders_bonusu_aciklama": "Açık Mavi Kitap",
    },
    "en": {
        # Dil Menüsü
        "menu_dil": "Language / Dil",
        "menu_dil_tr": "Türkçe",
        "menu_dil_en": "English",

        # Ana Menü Öğeleri
        "menu_verileri_guncelle": "Refresh Data",
        "menu_profiller": "Profiles",
        "menu_duraklat": "Pause (1 hour)",
        "menu_gelistirici": "Developer (Dev)",
        "menu_cikis": "Exit",

        # Menü Durum Bilgileri
        "menu_oyun_aktif_on_plan": "Game Status: Active - Foreground{exe}",
        "menu_oyun_aktif_arka_plan": "Game Status: Active - Background{exe}",
        "menu_oyun_pasif": "Game Status: Inactive",
        "menu_son_algilama": "Last Detected: {tur} – {ad} ({saat})",
        "menu_son_algilama_adsiz": "Last Detected: {tur} ({saat})",
        "menu_son_algilama_yok": "Last Detected: None",
        "tur_oyun": "Game",
        "tur_ders": "Study",
        "menu_oyun_bonusu_aktif": "Game Bonus: Applied (+%{bonus})",
        "menu_oyun_bonusu_pasif": "Game Bonus: Inactive",
        "menu_temel_hedef": "Base Auto Target: %{hedef}",
        "menu_bonuslu_hedef": "Bonused Target: %{hedef}",
        "menu_hedef_parlaklik": "Target Brightness: %{hedef}",
        "menu_monitor_parlaklik": "Current Monitor Brightness: %{parlaklik}",
        "menu_monitor_parlaklik_okunamadi": "Current Monitor Brightness: Unavailable (DDC/CI)",

        # Profiller Menüsü
        "profil_otomatik": "Automatic",
        "menu_otomatik": "Automatic",
        "profil_gunes": "Sun (%85)",
        "profil_gunduz": "Day (%75)",
        "profil_bulutlu": "Overcast (%71)",
        "profil_sabah": "Morning (%65)",
        "profil_gece": "Night (%65)",
        "profil_derin_gece": "Deep Night (%60)",
        "profil_oyun": "Gaming (+%8 / +%12)",

        # Geliştirici Menüsü
        "dev_menu_ikon_onizleme": "Icon Preview & Test...",
        "dev_menu_simge_testi": "Icon Test (Select Icon)",
        "dev_menu_saat_sim": "Time Simulation",
        "dev_menu_hava_sim": "Weather Simulation",
        "dev_menu_gecis_testi": "Transition Effect Test",
        "dev_menu_durum_raporu": "Live Status Report",
        "dev_menu_log_ac": "Open Log File",
        "dev_menu_sifirla": "Reset Simulations",

        # Simge Testi Seçenekleri
        "dev_ikon_otomatik": "Automatic Icon",
        "dev_ikon_gun_dogumu": "Sunrise (Horizon)",
        "dev_ikon_gunduz_acik": "Noon (Clear Sun)",
        "dev_ikon_peak_gunes": "Peak Sun (Corona)",
        "dev_ikon_gun_batimi": "Sunset (Twilight)",
        "dev_ikon_gece_acik": "Night (Crescent)",
        "dev_ikon_derin_gece": "Deep Night (Sleep Theme)",
        "dev_ikon_sabah": "Morning (Developer)",
        "dev_ikon_parcali_bulutlu_gunduz": "Partly Cloudy (Day)",
        "dev_ikon_gun_batimi_parcali_bulutlu": "Partly Cloudy (Sunset)",
        "dev_ikon_parcali_bulutlu_gece": "Partly Cloudy (Night)",
        "dev_ikon_bulutlu": "Overcast",
        "dev_ikon_sisli": "Foggy",
        "dev_ikon_yagmurlu": "Rainy (Day)",
        "dev_ikon_gun_batimi_yagmurlu": "Rain at Sunset",
        "dev_ikon_gece_yagmurlu": "Rain at Night",
        "dev_ikon_karli": "Snowy (Day)",
        "dev_ikon_gun_batimi_karli": "Snow at Sunset",
        "dev_ikon_gece_karli": "Snow at Night",
        "dev_ikon_firtina": "Storm (Lightning)",
        "dev_ikon_gun_batimi_firtina": "Storm at Sunset",
        "dev_ikon_gece_firtina": "Night Storm (Moon+Lightning)",
        "dev_ikon_cevrimdisi": "Offline",

        # Saat Simülasyonu Seçenekleri
        "dev_saat_gercek": "Real Time",
        "dev_saat_0300": "03:00 - Deep Night (%60)",
        "dev_saat_0830": "08:30 - Morning (%65)",
        "dev_saat_1245": "12:45 - Noon Transition (%70)",
        "dev_saat_1530": "15:30 - Direct Sun (Peak)",
        "dev_saat_1815": "18:15 - Sunset Dusk",
        "dev_saat_2130": "21:30 - Night Mode (%65)",
        "dev_saat_2345": "23:45 - Late Night (%62)",

        # Hava Simülasyonu Seçenekleri
        "dev_hava_canli": "Live Istanbul Data",
        "dev_hava_acik_ilik": "Clear Mild (20°C, 0% Cloud)",
        "dev_hava_kavurucu_gunes": "Blazing Sun (30°C, Peak 85%)",
        "dev_hava_kapali_bulutlu": "Overcast (15°C, 85% Cloud)",
        "dev_hava_yagmurlu": "Rainy (13°C, 3.5mm Rain)",
        "dev_hava_kar_yagisi": "Snowfall (0°C, WMO 73)",
        "dev_hava_kar_saganagi": "Snow Shower (-2°C, WMO 85)",
        "dev_hava_firtina": "Thunderstorm (Lightning Code 95)",
        "dev_hava_offline": "No Internet (Offline)",

        # Tooltip & Durum Metinleri
        "tooltip_baslatiliyor": "Starting XG27ACS Smart Brightness...",
        "tooltip_online_manuel": "Istanbul: {sicaklik}°C | Cloud:%{bulut} | Rain:{yagis}mm\n{etiket}: %{hedef} ({kalan_dk} min)",
        "tooltip_offline_manuel": "No Internet\n{etiket}: %{hedef} ({kalan_dk} min)",
        "tooltip_online_oto": "Istanbul: {sicaklik}°C · {hava} | Cloud:%{bulut} | Rain:{yagis}mm\nBrightness: %{hedef} · {mod}",
        "tooltip_offline_oto": "{hava_bilgisi}\nBrightness: %{hedef} · {mod}",
        "tooltip_oyun_bilinen": "Playing {oyun} (+%{bonus})",
        "tooltip_oyun_bilinmeyen": "Playing Game (+%{bonus})",
        "tooltip_hava_ozet": "Istanbul: {sicaklik}°C · {hava}",
        "tooltip_hava_kompakt": "{sicaklik}°C · {hava}",
        "tooltip_parlaklik_profil": "Brightness: %{hedef} · {profil}",
        "tooltip_cevrimdisi_son_hava": "No Internet · Last Known Weather: {hava}",
        "tooltip_cevrimdisi_hava_yok": "No Internet · Weather Unavailable",
        "tooltip_cevrimdisi_kisa_son_hava": "No Internet · Last: {hava}",
        "tooltip_cevrimdisi_kisa_yok": "No Internet",
        "profil_sinirli_mod": "Fallback Mode",
        "hava_acik": "Clear",
        "hava_parcali_bulutlu": "Partly Cloudy",
        "hava_bulutlu": "Cloudy",
        "hava_yagmurlu": "Rainy",
        "hava_kar_yagisli": "Snowy",
        "hava_sisli": "Foggy",
        "hava_firtinali": "Stormy",
        "etiket_kisayol": "Shortcut",
        "etiket_oyun": "Game (+%{bonus})",
        "etiket_manuel": "Manual",
        "etiket_manuel_ayar": "Manual Adjustment",
        "etiket_duraklatildi": "Paused",
        "mod_internet_yok": "No Internet (Fallback Mode)",
        "mod_oyun_ekle": "{mod} + Game +%{bonus}",

        # Mod Çevirileri
        "mod_sabah": "Morning",
        "mod_gunduz": "Day",
        "mod_ogleden_sonra": "Afternoon",
        "mod_aksamustu": "Evening",
        "mod_gece_modu": "Night Mode",
        "mod_gece_gecisi": "Night Transition",
        "mod_derin_gece": "Deep Night",
        "mod_gunes_vuruyor": "Direct Sun on Window",
        "ek_firtinali": " (Stormy)",
        "ek_kar_yagisli": " (Snowy)",
        "ek_yagisli": " (Rainy)",
        "ek_sisli": " (Foggy)",
        "ek_bulutlu": " (Cloudy)",

        # Profil Adları Görünümü
        "profil_adi_gunes": "Sun",
        "profil_adi_gunduz": "Day",
        "profil_adi_bulutlu": "Overcast",
        "profil_adi_sabah": "Morning",
        "profil_adi_gece": "Night",
        "profil_adi_derin_gece": "Deep Night",
        "profil_adi_oyun_modu": "Game Mode",
        "profil_adi_duraklatildi": "Paused",
        "profil_adi_manuel_ayar": "Manual Adjustment",
        "profil_adi_yok": "None (Automatic)",

        # Mesaj Kutuları (MessageBox)
        "msg_baslik_ana": "XG27ACS Smart Brightness",
        "msg_baslik_uyari": "XG27ACS Smart Brightness - Service Warning",
        "msg_baslik_hata": "XG27ACS Smart Brightness Error",
        "msg_baslik_rapor": "XG27ACS Developer Diagnostic Report",
        "msg_tek_ornek_hata": (
            "Failed to start XG27ACS Smart Brightness service.\n\n"
            "Single instance lock (mutex) could not be created (Windows error code: {hata}). "
            "The service is likely already running under a different account; "
            "this instance was closed to prevent conflicts."
        ),
        "msg_zaten_calisiyor_yenilendi": (
            "XG27ACS Smart Brightness service is already actively running in the system tray.\n\n"
            "Current weather and brightness data have been refreshed."
        ),
        "msg_zaten_calisiyor_iletilemedi": (
            "XG27ACS Smart Brightness service is already actively running in the system tray.\n\n"
            "Refresh request could not be delivered to the running service; "
            "it will continue updating on its own schedule."
        ),
        "msg_zombi_mutex": (
            "A background process of XG27ACS Smart Brightness service was detected, "
            "but the system tray icon (UI) was not found or is not responding.\n\n"
            "Possible causes:\n"
            "• The service may be running in another user session or in the background without a tray UI.\n"
            "• An unexpected error occurred while initializing the tray or Explorer is frozen.\n\n"
            "To prevent dual service execution and hardware conflicts, a new instance was not started.\n"
            "You can end the old process via Task Manager or inspect 'hata_kaydi.log' to troubleshoot."
        ),
        "msg_baslatma_hatasi": (
            "An unexpected error occurred while starting XG27ACS Smart Brightness:\n"
            "{hata}\n\n"
            "Please check 'hata_kaydi.log' for details."
        ),

        # Geliştirici Tanılama Raporu
        "rapor_bolum_donanim": "--- HARDWARE & BRIGHTNESS ---",
        "rapor_mevcut_donanim": "• Current Hardware (DDC): %{mevcut}",
        "rapor_baz_hedef": "• Calculated Base Target: %{hedef} ({mod})",
        "rapor_aktif_profil": "• Active Profile / Manual: {profil}",
        "rapor_oyun_durumu": "• Game Status: {durum} ({konum}{exe})",
        "rapor_oyun_bonusu": "• Game Bonus: {bonus}",
        "rapor_bolum_meteoroloji": "--- WEATHER & TIME ---",
        "rapor_baglanti": "• Connection: {baglanti}",
        "rapor_hava_detay": "• Temperature: {sicaklik}°C | Cloud: %{bulut} | Rain: {yagis} mm",
        "rapor_gun_saatleri": "• Sunrise: {dogum} | Sunset: {batim}",
        "rapor_aktif_simge": "• Active Icon Code: {ikon} (Badge: {rozet})",
        "rapor_bolum_dev": "--- DEVELOPER SIMULATION ---",
        "rapor_saat_modu": "• Time Mode: {saat_sim}",
        "rapor_hava_modu": "• Weather Mode: {hava_sim}",
        "rapor_zorlanan_simge": "• Forced Icon: {simge}",
        "durum_aktif": "Active",
        "durum_aktif_degil": "Inactive",
        "durum_on_plan": "Foreground",
        "durum_arka_plan": "Background",
        "durum_uygulanmiyor": "Inactive",
        "durum_cevrimici": "Online",
        "durum_cevrimdisi": "Offline",
        "durum_gercek_zaman": "Real Time",
        "durum_canli_api": "Live API",

        # İkon Önizleme ve Test Paneli
        "panel_baslik": "XG27ACS Smart Brightness — Icon Preview & Test Panel",
        "panel_sekme_ikon": "🎨  Icon Preview & Size Comparison",
        "panel_sekme_dev": "⚙️  Developer & Live Simulation Panel",
        "panel_ust_baslik": "Dynamic Icon Preview & Real-Time Tray Testing Panel",
        "panel_ust_aciklama": "This panel displays real .png and .ico assets on disk. The desktop shortcut is not modified.",
        "panel_hava_baslik": "A) Core Weather Icons (17 Classes — Click to Select):",
        "panel_rozet_baslik": "B) Application Status Badges (Bottom-Right — Click to Select):",
        "panel_lbl_hava_kodu": "Weather Icon Code:",
        "panel_lbl_durum_rozeti": "Status Badge:",
        "panel_lbl_anahtar": "Key: {anahtar}",
        "panel_lbl_ico": "ICO: {ico} [{durum}]",
        "panel_lbl_png": "PNG: temel_{h}.png + rozet_{r}.png",
        "panel_lbl_kisayol_salt_okunur": "• Desktop Shortcut: Read-Only\n  (Real .lnk file is never modified)",
        "panel_lbl_master_onizleme": "Master Preview (256×256):",
        "panel_lbl_coklu_boyut": "Multi-Size Comparison (1:1 Native Sizes):",
        "panel_boyut_48": "48×48\nDesktop",
        "panel_boyut_32": "32×32\nTaskbar",
        "panel_boyut_24": "24×24\nTray Native",
        "panel_boyut_16": "16×16\nTray Small",
        "panel_lbl_piksel_buyutme": "Pixel Zoom (4x / 8x Readability Check):",
        "panel_zoom_32": "32×32 (4x Zoom)",
        "panel_zoom_16": "16×16 (8x Zoom)",
        "panel_tepsi_durumu_gercek": "Tray Status: Native Icon Active (Live Service Running)",
        "panel_tepsi_durumu_gecici": "⚠️ NOTE: Temporary preview active on tray icon: {anahtar} (Service unaffected)",
        "panel_btn_onizle": "🔍  Preview",
        "panel_btn_tepsi_dene": "🚀  Try Temporarily on Tray",
        "panel_btn_gercek_durum": "🔄  Return to Real State",
        "panel_btn_kapat": "❌  Close",
        "panel_dev_baslik": "⚙️ Live Developer & Simulation Control Center",
        "panel_dev_aciklama": "Test time, weather, and profiles with one click without closing tray menu. Updates apply immediately.",
        "panel_dev_canli_durum_bekleniyor": "Reading Live Status...",
        "panel_dev_saat_baslik": "Time Simulation:",
        "panel_dev_hava_baslik": "Weather Simulation:",
        "panel_dev_profil_baslik": "Manual Profiles & Actions:",
        "panel_btn_sim_sifirla": "🔄  Reset Simulations",
        "panel_btn_verileri_guncelle": "⚡  Refresh Data",
        "panel_btn_log_ac": "📝  Open Log File",
        "panel_mevcut": "Available",
        "panel_yok": "Missing",
        "panel_hata": "Preview Error: {hata}",
        "panel_canli_durum": "• Hardware: {mevcut}% | Target: {hedef}% ({mod}) | Profile: {profil}\n• Time: {saat_sim} | Weather: {hava_sim} | Active Icon: {simge} (Badge: {rozet})",
        "panel_saat_gercek": "Real Time",
        "panel_saat_0300": "03:00 (Deep Night)",
        "panel_saat_0830": "08:30 (Morning)",
        "panel_saat_1245": "12:45 (Noon)",
        "panel_saat_1530": "15:30 (Peak Sun)",
        "panel_saat_1815": "18:15 (Sunset)",
        "panel_saat_2130": "21:30 (Night)",
        "panel_saat_2345": "23:45 (Transition)",
        "panel_hava_gun_dogumu": "Sunrise",
        "panel_hava_gunduz_acik": "Noon Sun",
        "panel_hava_peak_gunes": "Peak Sun",
        "panel_hava_gun_batimi": "Sunset",
        "panel_hava_gece_acik": "Night Clear",
        "panel_hava_derin_gece": "Deep Night",
        "panel_hava_parcali_bulutlu_gunduz": "Partly Day",
        "panel_hava_parcali_bulutlu_gece": "Partly Night",
        "panel_hava_gun_batimi_parcali_bulutlu": "Sunset Partly",
        "panel_hava_bulutlu": "Overcast",
        "panel_hava_sisli": "Foggy",
        "panel_hava_yagmurlu": "Rainy (Day)",
        "panel_hava_gun_batimi_yagmurlu": "Sunset Rain",
        "panel_hava_gece_yagmurlu": "Night Rain",
        "panel_hava_karli": "Snowy (Day)",
        "panel_hava_gun_batimi_karli": "Sunset Snow",
        "panel_hava_gece_karli": "Night Snow",
        "panel_hava_firtina": "Storm (Day)",
        "panel_hava_gun_batimi_firtina": "Sunset Storm",
        "panel_hava_gece_firtina": "Night Storm",
        "panel_hava_cevrimdisi": "Offline",
        "panel_hava_sabah": "Morning (Dev)",
        "panel_rozet_otomatik_ad": "Automatic",
        "panel_rozet_otomatik_aciklama": "Clean (No Badge)",
        "panel_rozet_manuel_ayar_ad": "Manual Slider",
        "panel_rozet_manuel_ayar_aciklama": "Cyan Slider",
        "panel_rozet_manuel_profil_ad": "Manual Profile",
        "panel_rozet_manuel_profil_aciklama": "Emerald Check",
        "panel_rozet_duraklatildi_ad": "Paused",
        "panel_rozet_duraklatildi_aciklama": "Amber (||)",
        "panel_rozet_cevrimdisi_ad": "Offline",
        "panel_rozet_cevrimdisi_aciklama": "Gray Bar",
        "panel_rozet_hata_ad": "Critical Error",
        "panel_rozet_hata_aciklama": "Red (!)",
        "panel_rozet_oyun_bonusu_ad": "Game Bonus",
        "panel_rozet_oyun_bonusu_aciklama": "Purple Gamepad",
        "profil_ders": "Study / Reading (+%3 / +%5)",
        "etiket_ders": "Study/Reading",
        "etiket_ders_bonus": "Study Bonus",
        "menu_ders_aktif": "📖 Study / Reading Mode Active",
        "menu_ders_durum_aktif_on_plan": "Study Status: Active - Foreground{exe}",
        "menu_ders_durum_aktif_arka_plan": "Study Status: Active - Background{exe}",
        "menu_ders_durum_pasif": "Study Status: Inactive",
        "menu_ders_bonusu_aktif": "Study Bonus: Applied (+%{bonus})",
        "menu_ders_bonusu_pasif": "Study Bonus: Inactive",
        "menu_ders_bonuslu_hedef": "Target with Study Bonus: %{hedef}",
        "mod_ders_ekle": "{mod} + Study +%{bonus}",
        "rozet_ders_bonusu": "Study Bonus",
        "panel_rozet_ders_bonusu_ad": "Study Bonus",
        "panel_rozet_ders_bonusu_aciklama": "Sky Blue Book",
    }
}

def ceviri(_anahtar_, dil=None, varsayilan=None, **kwargs):
    """
    Merkezi çeviri fonksiyonu.
    - dil: 'tr' veya 'en'. Belirtilmezse VARSAYILAN_DIL kullanılır.
    - kwargs: Metin parametrelerini biçimlendirir.
    - Eksik anahtar durumunda önce Türkçe fallback yapar; bulunamazsa anahtar adını döndürür.
    """
    secili_dil = dil if dil in DIL_DESTEGI else VARSAYILAN_DIL
    metin = CEVIRILER.get(secili_dil, {}).get(_anahtar_)
    if metin is None and secili_dil != "tr":
        metin = CEVIRILER.get("tr", {}).get(_anahtar_)
    if metin is None:
        metin = varsayilan if varsayilan is not None else _anahtar_
    if kwargs:
        try:
            return metin.format(**kwargs)
        except Exception:
            return metin
    return metin


_AYAR_DOSYA_KILIDI = threading.RLock()


VARSAYILAN_AYARLAR = {
    "dil": VARSAYILAN_DIL,
    "aktif_oyun": None,
    "oyun_beyaz_liste": [],
    "koordinatlar": {"enlem": 41.0082, "boylam": 28.9784},
    "parlaklik_ofseti": 0,
    "oyun_bonusu_gunduz": 12,
    "oyun_bonusu_gece": 8,
    "ders_bonusu_gunduz": 5,
    "ders_bonusu_gece": 3,
    "ders_beyaz_liste": ["epicpen.exe", "acrobat.exe", "acrord32.exe", "sumatrapdf.exe", "foxitpdfreader.exe", "pdfxedit.exe"],
    "ders_tarayici_listesi": ["msedge.exe", "chrome.exe", "brave.exe", "firefox.exe"],
    "gecis_suresi": 2.0,
}


def ayar_oku(dosya_yolu=None):
    """ayarlar.json dosyasından ayarları okur. Dosya yoksa veya bozuksa güvenli varsayılanları döndürür."""
    with _AYAR_DOSYA_KILIDI:
        hedef = dosya_yolu or ayarlar_dosya_yolu()
        varsayilan = copy.deepcopy(VARSAYILAN_AYARLAR)
        if not hedef or not os.path.isfile(hedef):
            return varsayilan
        try:
            with open(hedef, "r", encoding="utf-8") as f:
                veri = json.load(f)
            if not isinstance(veri, dict):
                return varsayilan
            for k, v in varsayilan.items():
                if k not in veri:
                    veri[k] = v
            dil = veri.get("dil")
            if dil not in DIL_DESTEGI:
                veri["dil"] = VARSAYILAN_DIL
            return veri
        except Exception:
            return varsayilan


def ayar_kaydet(ayarlar_dict, dosya_yolu=None):
    """ayarlar.json dosyasına verileri iş parçacığı güvenli ve atomik şekilde yazar."""
    if not isinstance(ayarlar_dict, dict):
        return False
    with _AYAR_DOSYA_KILIDI:
        hedef = dosya_yolu or ayarlar_dosya_yolu()
        if not hedef:
            return False
        gecici = None
        try:
            klasor = os.path.dirname(os.path.abspath(hedef))
            if klasor:
                os.makedirs(klasor, exist_ok=True)
            mevcut = copy.deepcopy(VARSAYILAN_AYARLAR)
            if os.path.isfile(hedef):
                try:
                    with open(hedef, "r", encoding="utf-8") as f:
                        okunan = json.load(f)
                    if isinstance(okunan, dict):
                        mevcut.update(okunan)
                except Exception:
                    pass
            mevcut.update(ayarlar_dict)
            gecici = f"{hedef}.{os.getpid()}.{threading.get_ident()}.{time.time_ns()}.tmp"
            with open(gecici, "w", encoding="utf-8") as f:
                json.dump(mevcut, f, ensure_ascii=False, indent=2)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass

            basarili = False
            for _ in range(5):
                try:
                    os.replace(gecici, hedef)
                    basarili = True
                    break
                except (PermissionError, OSError):
                    time.sleep(0.05)

            if not basarili:
                try:
                    with open(hedef, "w", encoding="utf-8") as f:
                        json.dump(mevcut, f, ensure_ascii=False, indent=2)
                    basarili = True
                except Exception:
                    pass

            return basarili
        except Exception:
            return False
        finally:
            if gecici and os.path.exists(gecici):
                try:
                    os.remove(gecici)
                except Exception:
                    pass


def mod_metni_cevir(mod_str, dil="tr"):
    """parlaklik_hesapla'dan gelen mod stringini hedef dile çevirir."""
    if dil == "tr" or not mod_str:
        return mod_str
    dev_prefix = "DEV:" if mod_str.startswith("DEV:") else ""
    saf_mod = mod_str[4:] if mod_str.startswith("DEV:") else mod_str
    eslesmeler = {
        "Sabah": ceviri("mod_sabah", dil=dil),
        "Gündüz": ceviri("mod_gunduz", dil=dil),
        "Öğleden Sonra": ceviri("mod_ogleden_sonra", dil=dil),
        "Akşamüstü": ceviri("mod_aksamustu", dil=dil),
        "Gece Modu": ceviri("mod_gece_modu", dil=dil),
        "Gece Geçişi": ceviri("mod_gece_gecisi", dil=dil),
        "Derin Gece": ceviri("mod_derin_gece", dil=dil),
        "Odaya Güneş Vuruyor": ceviri("mod_gunes_vuruyor", dil=dil),
        "İnternet Yok (Sınırlı Mod)": ceviri("mod_internet_yok", dil=dil),
    }
    ekler = {
        " (Fırtınalı)": ceviri("ek_firtinali", dil=dil),
        " (Kar Yağışlı)": ceviri("ek_kar_yagisli", dil=dil),
        " (Yağışlı)": ceviri("ek_yagisli", dil=dil),
        " (Sisli)": ceviri("ek_sisli", dil=dil),
        " (Bulutlu)": ceviri("ek_bulutlu", dil=dil),
    }
    sonuc = saf_mod
    for tr_k, en_v in eslesmeler.items():
        if tr_k in sonuc:
            sonuc = sonuc.replace(tr_k, en_v)
            break
    for tr_e, en_e in ekler.items():
        if tr_e in sonuc:
            sonuc = sonuc.replace(tr_e, en_e)
    return f"{dev_prefix}{sonuc}"


def profil_adi_cevir(profil_adi, dil="tr"):
    """Profil adını hedef dile çevirir."""
    if dil == "tr" or not profil_adi:
        return profil_adi
    harita = {
        "Güneş": ceviri("profil_adi_gunes", dil=dil),
        "Gündüz": ceviri("profil_adi_gunduz", dil=dil),
        "Bulutlu": ceviri("profil_adi_bulutlu", dil=dil),
        "Sabah": ceviri("profil_adi_sabah", dil=dil),
        "Gece": ceviri("profil_adi_gece", dil=dil),
        "Derin Gece": ceviri("profil_adi_derin_gece", dil=dil),
        "Oyun Modu": ceviri("profil_adi_oyun_modu", dil=dil),
        "Duraklatıldı": ceviri("profil_adi_duraklatildi", dil=dil),
        "Manuel Ayar": ceviri("profil_adi_manuel_ayar", dil=dil),
        "Yok (Otomatik)": ceviri("profil_adi_yok", dil=dil),
    }
    if profil_adi in harita:
        return harita[profil_adi]
    s_ad = str(profil_adi)
    if s_ad.startswith("Kısayol"):
        kisayol_ceviri = ceviri("etiket_kisayol", dil=dil)
        return s_ad.replace("Kısayol", kisayol_ceviri, 1)
    if s_ad.startswith("Oyun ("):
        return s_ad.replace("Oyun", "Game", 1)
    if s_ad.startswith("Ders ("):
        return s_ad.replace("Ders", "Study", 1)
    if s_ad.startswith("Ders / Okuma"):
        return s_ad.replace("Ders / Okuma", "Study / Reading", 1)
    return profil_adi
