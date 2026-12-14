# XG27ACS Akıllı Parlaklık Otomasyonu

Windows üzerinde **DDC/CI** protokolünü kullanarak monitör parlaklığını günün saatine, güneş konumuna, canlı hava durumu / güneş ışınımı verilerine ve aktif kullanım senaryosuna (oyun, ders/PDF okuma) göre otomatik olarak yöneten sistem tepsisi uygulamasıdır.

## Amaç

Monitör parlaklığını manuel olarak sürekli ayarlama ihtiyacını ortadan kaldırmak; gündüzleri ortam ışığıyla uyumlu net bir görüntü sunarken akşam ve gece saatlerinde göz yorgunluğunu azaltacak yumuşak geçişler sağlamaktır.

## Temel Özellikler

- **DDC/CI Donanım Kontrolü ve Sinematik Geçişler:** Monitör parlaklığını doğrudan donanım üzerinden okur ve hedef değere adım adım yumuşak geçişle uygular. Fiziksel OSD joystick müdahalelerini algılayarak manuel ayarı korur.
- **Open-Meteo Hava Durumu ve Işınım Entegrasyonu:** Bulutluluk, yağış, sıcaklık, WMO hava kodu ile saatlik küresel kısa dalga (`shortwave_radiation`) ve doğrudan güneş ışınımı (`direct_radiation`) verilerini değerlendirir. İnternet bağlantısı olmadığında yerel NOAA güneş saatleri hesabıyla güvenli sınırlı moda geçer.
- **Akıllı Oyun ve Ders/PDF Modu Algılama:**
  - Tam ekran veya beyaz listedeki oyunları tanır ve oyunun bilinen adını çözümleyerek tepsi ipucunda gösterir; arka planda çalışan oyunlarda bonusu korur.
  - Chromium/Electron tabanlı uygulamaları (ör. sohbet, editör, müzik uygulamaları) ve sistem pencerelerini oyun olarak yanlış algılamaz.
  - PDF okuyucuları, tarayıcıdaki açık PDF sekmelerini (bölünmüş ekran dahil) ve ekran üstü çizim araçlarını algılayarak okuma/ders bonusu uygular.
- **Dinamik Sistem Tepsisi ve Masaüstü İkonları:** Saat dilimine, hava durumuna ve aktif duruma (otomatik, oyun, ders, manuel profil, duraklatma, çevrimdışı) göre anlık olarak değişen vektör tabanlı ikonlar ve durum rozetleri sunar.
- **Çift Dil Desteği (TR / EN):** Sistem tepsisi menüsü, durum raporları, ipuçları ve geliştirici önizleme paneli Türkçe ve İngilizce olarak anında değiştirilebilir.

## Mimari Akış Özeti

```text
[Open-Meteo API / NOAA Güneş Hesabı] ──┐
                                       ├──▶ [hesap.py: Parlaklık Eğrisi & Hava Sınıflandırma]
[Win32 Z-Sırası & Süreç Takibi] ───────┘              │
  ├─ oyun_adi.py (Manifest / PE Ad Çözümleme)         ▼
  └─ PDF / Ekran Bölme / Electron Filtresi    [xg27acs_servis.pyw: Ana Otomasyon Döngüsü]
                                                      │
        ┌─────────────────────────────────────────────┼────────────────────────────────┐
        ▼                                             ▼                                ▼
[DDC/CI: monitorcontrol]                 [ikon_cizici.py + kisayol_yonetici.py]   [onizleme_gui.py]
 (Sinematik Geçiş)                        (Dinamik Tepsi İkonu & .lnk Güncelleme) (Geliştirici Paneli)
```

- `xg27acs_servis.pyw`: Ana servis, tek-örnek (Mutex/Event) koruması, sistem tepsisi ve otomasyon döngüsü
- `hesap.py`: Parlaklık eğrisi, NOAA güneş saatleri ve hava durumu sınıflandırması
- `i18n.py`: Türkçe / İngilizce çeviri sözlükleri ve atomik ayar yönetimi
- `ikon_cizici.py`: Dinamik 512→64 supersampled ikon, durum rozeti ve `.ico` oluşturucu
- `oyun_adi.py`: Yerel manifest (Steam, Epic, GOG) ve PE sürüm bilgisinden oyun adı çözümleyici
- `kisayol_yonetici.py`: Windows Shell / `IShellLinkW` COM üzerinden masaüstü kısayolu yönetimi
- `onizleme_gui.py`: Tkinter tabanlı geliştirici ikon önizleme ve simülasyon paneli
- `tests/test_xg27acs.py`: İzole `unittest` doğrulama paketi

## Kullanılan Teknolojiler

- **Python 3.10+** (Windows)
- **monitorcontrol:** DDC/CI üzerinden monitör parlaklığını okuma ve yazma
- **Open-Meteo API & requests:** Anlık hava durumu, gün doğumu/batımı ve güneş ışınımı verileri
- **pystray & Pillow:** Sistem tepsisi arayüzü ve dinamik çok boyutlu ikon üretimi
- **Win32 API (`ctypes` / `user32` / `kernel32` / `dwmapi` / `shell32`):** Aktif pencere, tam ekran, Z-sırası ve masaüstü kısayolu yönetimi
- **Tkinter & unittest:** Geliştirici önizleme paneli ve izole birim testleri

## Kurulum ve Çalıştırma

1. **Depoyu klonlayın:**
   ```bash
   git clone https://github.com/<kullanici-adi>/xg27acs-auto-brightness.git
   cd xg27acs-auto-brightness
   ```

2. **Bağımlılıkları yükleyin:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Monitörünüzde DDC/CI özelliğinin açık olduğundan emin olun** (Monitör OSD menüsü üzerinden etkinleştirilir).

4. **Uygulamayı başlatın:**
   - Konsol penceresi olmadan arka planda çalıştırmak için:
     ```bash
     pythonw xg27acs_servis.pyw
     ```
   - Hata çıktısı görerek çalıştırmak için:
     ```bash
     python xg27acs_servis.pyw
     ```

5. **Testleri çalıştırın:**
   ```bash
   python -m unittest discover -s tests
   ```

6. **Konum ve Özelleştirme:**
   Uygulama ilk çalıştırmada varsayılan olarak İstanbul merkez koordinatlarını (`41.0082, 28.9784`) kullanır. Çalışma dizininde otomatik oluşan `ayarlar.json` dosyası üzerinden koordinatları (`koordinatlar.enlem`, `koordinatlar.boylam`), dil seçimini, oyun/ders listelerini ve parlaklık ofsetini özelleştirebilirsiniz.

## Lisans

Bu proje [MIT Lisansı](LICENSE) altında lisanslanmıştır.
