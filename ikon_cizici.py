"""
XG27ACS Akıllı Parlaklık — İkon Çizim ve Görsel Varlık Motoru (Pillow & SVG)
Bu modül 512x512 tuval üzerinde 2D dinamik raster ikon çizimlerini, durum rozetlerini,
çok boyutlu .ico dosyası üretimini ve vektörel SVG şablonlarını yönetir.
"""

import os
import sys
import math
import threading
import logging
from datetime import datetime
from PIL import Image, ImageDraw


def kayit(anahtar, mesaj, **kwargs):
    """Test ve çalışma zamanında xg27acs_servis.kayit fonksiyonuna dinamik köprü sağlar."""
    for mod_ad in ("xg27acs_servis", "xg27acs_servis_test", "xg27acs_tek_ornek_test"):
        m = sys.modules.get(mod_ad)
        if m and hasattr(m, "kayit"):
            return m.kayit(anahtar, mesaj, **kwargs)
    logging.warning(f"[{anahtar}] {mesaj}")

TEMEL_HAVA_IKONLARI = (
    "gunduz_acik",
    "peak_gunes",
    "gun_dogumu",
    "gun_batimi",
    "gece_acik",
    "derin_gece",
    "parcali_bulutlu_gunduz",
    "gun_batimi_parcali_bulutlu",
    "bulutlu",
    "yagmurlu",
    "gun_batimi_yagmurlu",
    "gece_yagmurlu",
    "karli",
    "gun_batimi_karli",
    "gece_karli",
    "firtina",
    "gun_batimi_firtina",
    "gece_firtina",
    "sisli",
    "parcali_bulutlu_gece",
    "cevrimdisi",
    "sabah",
)

UYGULAMA_DURUM_ROZETLERI = (
    "otomatik",
    "manuel_ayar",
    "manuel_profil",
    "duraklatildi",
    "cevrimdisi",
    "hata",
    "oyun_bonusu",
    "ders_bonusu",
)

ICO_BOYUTLARI = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def _get_datetime():
    """Testlerde xg27acs_servis modülü üzerinde datetime patch yapılmışsa öncelikle onu çözer."""
    for mod_ad in ("xg27acs_servis", "xg27acs_servis_test", "xg27acs_tek_ornek_test"):
        m = sys.modules.get(mod_ad)
        if m and hasattr(m, "datetime"):
            return m.datetime
    return datetime

class IkonCiziciMixin:
    """
    ParlaklikOtomasyonu sınıfına dinamik hava ve rozet ikonu çizim yeteneklerini
    sağlayan mixin sınıfı.
    """
    # ---------------- İKON ÇİZİMLERİ VE DURUM SİSTEMİ ----------------
    _TEMEL_IKON_ONBELLEK = {}
    _ROZET_IKON_ONBELLEK = {}
    _BILESIK_IKON_ONBELLEK = {}

    def _ciz_kart_zemin(self, img):
        """512x512 tuval üzerine lacivert/gece mavisi modern yuvarlatılmış zemin kartı çizer."""
        d = ImageDraw.Draw(img)
        # Dış gölge / çerçeve ve ana lacivert gövde
        d.rounded_rectangle([16, 16, 496, 496], radius=108, fill=(11, 24, 56, 255), outline=(42, 76, 142, 255), width=8)
        d.rounded_rectangle([24, 24, 488, 488], radius=100, fill=(17, 36, 80, 255))
        # Üst yarıda hafif gece mavisi aydınlatma katmanı
        ust = Image.new("RGBA", img.size, (0, 0, 0, 0))
        du = ImageDraw.Draw(ust)
        du.rounded_rectangle([28, 28, 484, 270], radius=96, fill=(28, 58, 120, 95))
        img.alpha_composite(ust)

    def _ciz_gunes(self, d, cx=256, cy=256, r=92, isin_uzunluk=44, isin_kalinlik=22):
        # Sıcak kehribar dış hale
        d.ellipse([cx - r - 28, cy - r - 28, cx + r + 28, cy + r + 28], fill=(255, 180, 0, 48))
        for angle in range(0, 360, 45):
            rad = math.radians(angle)
            r1 = r + 22
            r2 = r + 22 + isin_uzunluk
            x1 = cx + r1 * math.cos(rad)
            y1 = cy + r1 * math.sin(rad)
            x2 = cx + r2 * math.cos(rad)
            y2 = cy + r2 * math.sin(rad)
            d.line([x1, y1, x2, y2], fill=(255, 183, 3, 255), width=isin_kalinlik)
            kr = isin_kalinlik / 2.0
            d.ellipse([x1 - kr, y1 - kr, x1 + kr, y1 + kr], fill=(255, 183, 3, 255))
            d.ellipse([x2 - kr, y2 - kr, x2 + kr, y2 + kr], fill=(255, 183, 3, 255))
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 206, 38, 255), outline=(242, 138, 8, 255), width=10)
        hr = int(r * 0.62)
        d.ellipse([cx - hr - 10, cy - hr - 10, cx + hr - 10, cy + hr - 10], fill=(255, 232, 110, 160))

    def _ciz_yildiz(self, d, cx, cy, r=18):
        noktalar = []
        for i in range(8):
            aci = math.radians(i * 45)
            uz = r if i % 2 == 0 else r * 0.36
            noktalar.append((cx + uz * math.cos(aci), cy + uz * math.sin(aci)))
        d.polygon(noktalar, fill=(255, 238, 138, 255))

    def _ciz_dolunay(self, img, cx=256, cy=246, r=108, yildizlar=True):
        ay_katman = Image.new("RGBA", img.size, (0, 0, 0, 0))
        da = ImageDraw.Draw(ay_katman)
        kes_x = cx + int(r * 0.44)
        kes_y = cy - int(r * 0.22)
        kes_r = int(r * 0.84)
        da.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(232, 241, 255, 255), outline=(168, 194, 234, 255), width=8)
        # Hilal oyuğu (ayrı katmanda kesilir, arka plan kartını delmez)
        da.ellipse([kes_x - kes_r, kes_y - kes_r, kes_x + kes_r, kes_y + kes_r], fill=(0, 0, 0, 0))
        img.alpha_composite(ay_katman)
        if yildizlar:
            d = ImageDraw.Draw(img)
            self._ciz_yildiz(d, cx + int(r * 0.78), cy - int(r * 0.55), r=24)
            self._ciz_yildiz(d, cx - int(r * 0.95), cy - int(r * 0.42), r=18)
            self._ciz_yildiz(d, cx + int(r * 0.92), cy + int(r * 0.22), r=15)

    def _ciz_bulut(self, img, cx=256, cy=278, olcek=1.0, stil="acik"):
        paletler = {
            "acik": ((242, 248, 255, 255), (204, 224, 250, 255), (144, 178, 224, 255)),
            "kapali": ((214, 228, 248, 255), (174, 198, 230, 255), (118, 150, 196, 255)),
            "firtina": ((142, 166, 200, 255), (106, 130, 166, 255), (78, 102, 138, 255)),
            "arka": ((132, 160, 204, 235), (108, 136, 180, 235), (92, 120, 164, 235)),
            "cevrimdisi": ((148, 166, 192, 245), (118, 136, 164, 245), (94, 112, 140, 255)),
        }
        govde, alt_golge, dis_cizgi = paletler.get(stil, paletler["acik"])
        katman = Image.new("RGBA", img.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(katman)
        s = olcek
        sol_x, sol_y, sol_r = cx - int(86 * s), cy + int(10 * s), int(64 * s)
        orta_x, orta_y, orta_r = cx - int(10 * s), cy - int(28 * s), int(84 * s)
        sag_x, sag_y, sag_r = cx + int(82 * s), cy + int(14 * s), int(60 * s)
        taban_ust = cy - int(6 * s)
        taban_alt = cy + int(74 * s)

        d.rounded_rectangle(
            [sol_x - sol_r, taban_ust, sag_x + sag_r, taban_alt],
            radius=int(40 * s), fill=govde, outline=dis_cizgi, width=max(4, int(6 * s))
        )
        for bx, by, br in ((sol_x, sol_y, sol_r), (sag_x, sag_y, sag_r), (orta_x, orta_y, orta_r)):
            d.ellipse([bx - br, by - br, bx + br, by + br], fill=govde, outline=dis_cizgi, width=max(4, int(6 * s)))
        # İç birleşim çizgilerini temizle ve alt gölge katmanı ekle
        d.rounded_rectangle(
            [sol_x - sol_r + int(8 * s), cy - int(10 * s), sag_x + sag_r - int(8 * s), taban_alt - int(6 * s)],
            radius=int(32 * s), fill=govde
        )
        for bx, by, br in ((sol_x, sol_y, sol_r - int(5 * s)), (sag_x, sag_y, sag_r - int(5 * s)), (orta_x, orta_y, orta_r - int(5 * s))):
            d.ellipse([bx - br, by - br, bx + br, by + br], fill=govde)
        d.rounded_rectangle(
            [sol_x - sol_r + int(14 * s), cy + int(34 * s), sag_x + sag_r - int(14 * s), taban_alt - int(8 * s)],
            radius=int(22 * s), fill=alt_golge
        )
        img.alpha_composite(katman)

    def _ciz_yagmur(self, d, cx=256, cy=392):
        renk = (56, 182, 255, 255)
        parlak = (145, 218, 255, 255)
        for dx in (-82, 0, 82):
            x_ust, y_ust = cx + dx + 14, cy - 34
            x_alt, y_alt = cx + dx - 14, cy + 38
            d.line([x_ust, y_ust, x_alt, y_alt], fill=renk, width=22)
            d.ellipse([x_ust - 11, y_ust - 11, x_ust + 11, y_ust + 11], fill=renk)
            d.ellipse([x_alt - 11, y_alt - 11, x_alt + 11, y_alt + 11], fill=renk)
            d.line([x_ust - 2, y_ust + 4, x_alt + 2, y_alt - 4], fill=parlak, width=8)

    def _ciz_simsek(self, d, cx=256, cy=366, olcek=1.0):
        s = olcek
        noktalar = [
            (cx + int(18 * s), cy - int(82 * s)),
            (cx - int(48 * s), cy + int(6 * s)),
            (cx + int(4 * s), cy + int(6 * s)),
            (cx - int(26 * s), cy + int(96 * s)),
            (cx + int(58 * s), cy - int(14 * s)),
            (cx + int(4 * s), cy - int(14 * s)),
        ]
        d.polygon(noktalar, fill=(255, 214, 10, 255), outline=(230, 115, 0, 255))

    def _ciz_sis(self, d, cx=256, cy=368):
        cubuklar = [
            (cx - 128, cy - 34, cx + 128, cy - 10, (220, 236, 255, 255)),
            (cx - 104, cy + 6, cx + 140, cy + 30, (184, 210, 244, 255)),
            (cx - 136, cy + 46, cx + 96, cy + 70, (148, 182, 226, 255)),
        ]
        for x1, y1, x2, y2, renk in cubuklar:
            d.rounded_rectangle([x1, y1, x2, y2], radius=12, fill=renk)

    def _ciz_cevrimdisi_sembol(self, d, cx=256, cy=258):
        # Bulut üzerinde nötr bağlantı kesik (çapraz çizgi ve halka) sembolü
        d.ellipse([cx - 42, cy - 42, cx + 42, cy + 42], fill=(62, 82, 112, 255), outline=(220, 232, 248, 255), width=8)
        d.line([cx - 22, cy - 22, cx + 22, cy + 22], fill=(255, 196, 88, 255), width=12)

    def _ciz_kar(self, d, cx=256, cy=392):
        """Bulutun altına 3 adet simetrik, net beyaz/açık mavi kar kristali çizer."""
        def _kristal(px, py, r=24):
            beyaz = (255, 255, 255, 255)
            r2 = int(r * 0.707)
            d.line([px - r, py, px + r, py], fill=beyaz, width=8)
            d.line([px, py - r, px, py + r], fill=beyaz, width=8)
            d.line([px - r2, py - r2, px + r2, py + r2], fill=beyaz, width=7)
            d.line([px - r2, py + r2, px + r2, py - r2], fill=beyaz, width=7)
            d.ellipse([px - 5, py - 5, px + 5, py + 5], fill=beyaz)

        _kristal(cx - 72, cy - 8, r=22)
        _kristal(cx, cy + 12, r=26)
        _kristal(cx + 72, cy - 8, r=22)

    def _ciz_gun_dogumu(self, d, cx=256, cy=280):
        """Güneşin yalnızca üst yarısının net yatay ufuk çizgisi üzerinden yükseldiği sabah görüntüsü."""
        for aci_deg in [200, 235, 270, 305, 340]:
            aci = math.radians(aci_deg)
            x1, y1 = cx + math.cos(aci) * 94, cy + math.sin(aci) * 94
            x2, y2 = cx + math.cos(aci) * 140, cy + math.sin(aci) * 140
            d.line([x1, y1, x2, y2], fill=(255, 206, 38, 255), width=20)
        d.pieslice([cx - 86, cy - 86, cx + 86, cy + 86], 180, 360, fill=(255, 206, 38, 255), outline=(245, 158, 11, 255), width=4)
        d.rounded_rectangle([64, cy - 6, 448, cy + 12], radius=8, fill=(255, 168, 38, 255))
        d.rounded_rectangle([104, cy + 28, 408, cy + 42], radius=7, fill=(79, 195, 247, 220))
        d.rounded_rectangle([148, cy + 58, 364, cy + 70], radius=6, fill=(41, 121, 255, 180))

    def _ciz_peak_gunes_akkor_tac(self, d, cx=256, cy=256):
        """Mevcut akkor taç tasarımı (yedek ve geri alınabilir olarak korunur)."""
        d.ellipse([cx - 146, cy - 146, cx + 146, cy + 146], fill=(255, 140, 0, 75))
        for i in range(16):
            aci = i * (math.pi / 8)
            cos_a, sin_a = math.cos(aci), math.sin(aci)
            uzunluk = 62 if i % 2 == 0 else 38
            kalinlik = 24 if i % 2 == 0 else 16
            renk = (255, 160, 0, 255) if i % 2 == 0 else (255, 214, 10, 255)
            x1, y1 = cx + cos_a * 102, cy + sin_a * 102
            x2, y2 = cx + cos_a * (102 + uzunluk), cy + sin_a * (102 + uzunluk)
            d.line([x1, y1, x2, y2], fill=renk, width=kalinlik)
        d.ellipse([cx - 96, cy - 96, cx + 96, cy + 96], fill=(255, 200, 0, 255), outline=(230, 81, 0, 255), width=6)
        d.ellipse([cx - 48, cy - 48, cx + 48, cy + 48], fill=(255, 252, 220, 255))

    def _ciz_peak_gunes(self, d, cx=256, cy=256):
        """Kalıcı Peak Güneş tasarımı: Sade, geometrik elmas ışınlar ve yüksek kontrast (16x16'da ultra okunaklı)."""
        d.ellipse([cx - 150, cy - 150, cx + 150, cy + 150], fill=(255, 152, 0, 60))
        for i in range(8):
            aci = i * (math.pi / 4)
            uzunluk = 190 if i % 2 == 0 else 155
            taban_genislik = 32 if i % 2 == 0 else 24
            tx = cx + math.cos(aci) * uzunluk
            ty = cy + math.sin(aci) * uzunluk
            p_aci = aci + math.pi / 2
            bx1 = cx + math.cos(aci) * 75 + math.cos(p_aci) * (taban_genislik / 2)
            by1 = cy + math.sin(aci) * 75 + math.sin(p_aci) * (taban_genislik / 2)
            bx2 = cx + math.cos(aci) * 75 - math.cos(p_aci) * (taban_genislik / 2)
            by2 = cy + math.sin(aci) * 75 - math.sin(p_aci) * (taban_genislik / 2)
            renk = (255, 179, 0, 255) if i % 2 == 0 else (255, 214, 10, 255)
            d.polygon([(bx1, by1), (tx, ty), (bx2, by2)], fill=renk)
        d.ellipse([cx - 88, cy - 88, cx + 88, cy + 88], fill=(255, 214, 10, 255), outline=(230, 81, 0, 255), width=7)
        d.ellipse([cx - 44, cy - 44, cx + 44, cy + 44], fill=(255, 255, 235, 255))

    def _ciz_peak_gunes_alt1(self, d, cx=256, cy=256):
        """Alternatif 1: Sade ve Elmas Işınlar (Kalıcı Peak Güneş metodunu çağırır)."""
        self._ciz_peak_gunes(d, cx=cx, cy=cy)

    def _ciz_peak_gunes_alt2(self, d, cx=256, cy=256):
        """Alternatif 2: Çok katmanlı alevli korona ve güçlü radyal ışınım (Güneş patlaması etkisi)."""
        d.ellipse([cx - 175, cy - 175, cx + 175, cy + 175], fill=(255, 87, 34, 45))
        d.ellipse([cx - 142, cy - 142, cx + 142, cy + 142], fill=(255, 152, 0, 80))
        for i in range(12):
            aci = i * (math.pi / 6)
            is_cardinal = (i % 3 == 0)
            uzunluk = 196 if is_cardinal else (160 if i % 2 == 0 else 140)
            kalinlik = 28 if is_cardinal else 18
            renk = (255, 110, 0, 255) if is_cardinal else (255, 193, 7, 255)
            x1, y1 = cx + math.cos(aci) * 92, cy + math.sin(aci) * 92
            x2, y2 = cx + math.cos(aci) * uzunluk, cy + math.sin(aci) * uzunluk
            d.line([x1, y1, x2, y2], fill=renk, width=kalinlik)
            if is_cardinal:
                d.ellipse([x2 - 14, y2 - 14, x2 + 14, y2 + 14], fill=(255, 214, 10, 255))
        d.ellipse([cx - 96, cy - 96, cx + 96, cy + 96], fill=(255, 140, 0, 255), outline=(216, 67, 21, 255), width=6)
        d.ellipse([cx - 82, cy - 82, cx + 82, cy + 82], fill=(255, 214, 10, 255))
        d.ellipse([cx - 48, cy - 48, cx + 48, cy + 48], fill=(255, 255, 240, 255))

    def _ciz_gun_batimi(self, d, cx=256, cy=280):
        """Ufkun altına inen sıcak kızıl/turuncu alacakaranlık ve gün batımı görüntüsü (Ay/hilal içermez)."""
        d.ellipse([cx - 150, cy - 130, cx + 150, cy + 90], fill=(230, 60, 40, 45))
        d.ellipse([cx - 110, cy - 100, cx + 110, cy + 60], fill=(255, 110, 0, 65))
        for aci_deg in [205, 235, 270, 305, 335]:
            aci = math.radians(aci_deg)
            x1, y1 = cx + math.cos(aci) * 96, cy + math.sin(aci) * 96
            x2, y2 = cx + math.cos(aci) * 142, cy + math.sin(aci) * 142
            d.line([x1, y1, x2, y2], fill=(255, 110, 20, 255), width=20)
        r = 86
        d.pieslice([cx - r, cy - r, cx + r, cy + r], 180, 360, fill=(255, 112, 16, 255), outline=(216, 44, 0, 255), width=5)
        r_core = 48
        d.pieslice([cx - r_core, cy - r_core, cx + r_core, cy + r_core], 180, 360, fill=(255, 183, 3, 255))
        d.rounded_rectangle([60, cy - 8, 452, cy + 12], radius=9, fill=(255, 130, 30, 255), outline=(216, 44, 0, 255), width=2)
        d.rounded_rectangle([100, cy + 28, 412, cy + 44], radius=8, fill=(194, 24, 91, 230))
        d.rounded_rectangle([144, cy + 58, 368, cy + 72], radius=7, fill=(123, 31, 162, 190))
        d.rounded_rectangle([190, cy + 84, 322, cy + 96], radius=6, fill=(69, 39, 160, 160))

    def _ciz_derin_gece(self, tuval, cx=190, cy=265):
        """Derin Gece: Dinlenen hilal ve sağ üstte süzülen Zzz uyku glifleri."""
        r = 92
        ay_katman = Image.new("RGBA", tuval.size, (0, 0, 0, 0))
        da = ImageDraw.Draw(ay_katman)
        da.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(207, 226, 255, 255), outline=(125, 178, 245, 255), width=7)
        kes_x = cx + int(r * 0.48)
        kes_y = cy - int(r * 0.20)
        kes_r = int(r * 0.82)
        da.ellipse([kes_x - kes_r, kes_y - kes_r, kes_x + kes_r, kes_y + kes_r], fill=(0, 0, 0, 0))
        tuval.alpha_composite(ay_katman)

        d = ImageDraw.Draw(tuval)
        def ciz_z(zx, zy, genislik, yukseklik, cizgi_k):
            renk = (165, 243, 252, 255)
            d.line([zx, zy, zx + genislik, zy], fill=renk, width=cizgi_k)
            d.line([zx + genislik, zy, zx, zy + yukseklik], fill=renk, width=cizgi_k)
            d.line([zx, zy + yukseklik, zx + genislik, zy + yukseklik], fill=renk, width=cizgi_k)
            hr = cizgi_k // 2
            d.ellipse([zx - hr, zy - hr, zx + hr, zy + hr], fill=renk)
            d.ellipse([zx + genislik - hr, zy - hr, zx + genislik + hr, zy + hr], fill=renk)
            d.ellipse([zx - hr, zy + yukseklik - hr, zx + hr, zy + yukseklik + hr], fill=renk)
            d.ellipse([zx + genislik - hr, zy + yukseklik - hr, zx + genislik + hr, zy + yukseklik + hr], fill=renk)

        ciz_z(330, 96, genislik=68, yukseklik=62, cizgi_k=16)
        ciz_z(276, 172, genislik=46, yukseklik=42, cizgi_k=12)
        ciz_z(232, 230, genislik=30, yukseklik=28, cizgi_k=9)

        def nokta_yildiz(px, py, rad=5):
            d.ellipse([px - rad, py - rad, px + rad, py + rad], fill=(224, 242, 254, 255))
            d.line([px - rad * 2, py, px + rad * 2, py], fill=(224, 242, 254, 200), width=2)
            d.line([px, py - rad * 2, px, py + rad * 2], fill=(224, 242, 254, 200), width=2)

        nokta_yildiz(84, 136, rad=6)
        nokta_yildiz(134, 82, rad=4)
        nokta_yildiz(92, 340, rad=5)

    def temel_hava_ikonu_olustur(self, hava_kodu="gunduz_acik", boyut=256):
        """Hava durumu koduna ait temel ikonu (rozetsiz) üretir ve önbellekten döndürür."""
        if hava_kodu not in TEMEL_HAVA_IKONLARI and hava_kodu not in ("peak_gunes_alt1", "peak_gunes_alt2"):
            hava_kodu = "gunduz_acik"
        anahtar = (hava_kodu, int(boyut))
        if anahtar in self._TEMEL_IKON_ONBELLEK:
            return self._TEMEL_IKON_ONBELLEK[anahtar].copy()

        tuval = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
        self._ciz_kart_zemin(tuval)
        d = ImageDraw.Draw(tuval)

        if hava_kodu == "gunduz_acik":
            self._ciz_gunes(d, cx=256, cy=256, r=92, isin_uzunluk=44, isin_kalinlik=20)
        elif hava_kodu == "gun_dogumu":
            self._ciz_gun_dogumu(d, cx=256, cy=280)
        elif hava_kodu == "sabah":
            self._ciz_gunes(d, cx=256, cy=286, r=84, isin_uzunluk=40, isin_kalinlik=20)
            d.rounded_rectangle([84, 318, 428, 344], radius=13, fill=(255, 168, 38, 255))
            d.rounded_rectangle([116, 358, 396, 382], radius=12, fill=(79, 195, 247, 255))
        elif hava_kodu == "peak_gunes":
            self._ciz_peak_gunes(d, cx=256, cy=256)
        elif hava_kodu == "peak_gunes_alt1":
            self._ciz_peak_gunes_alt1(d, cx=256, cy=256)
        elif hava_kodu == "peak_gunes_alt2":
            self._ciz_peak_gunes_alt2(d, cx=256, cy=256)
        elif hava_kodu == "gun_batimi":
            self._ciz_gun_batimi(d, cx=256, cy=284)
        elif hava_kodu == "derin_gece":
            self._ciz_derin_gece(tuval, cx=190, cy=265)
        elif hava_kodu == "parcali_bulutlu_gunduz":
            self._ciz_gunes(d, cx=190, cy=190, r=70, isin_uzunluk=32, isin_kalinlik=18)
            self._ciz_bulut(tuval, cx=282, cy=292, olcek=0.96, stil="acik")
        elif hava_kodu == "gun_batimi_parcali_bulutlu":
            self._ciz_gun_batimi(d, cx=210, cy=230)
            self._ciz_bulut(tuval, cx=282, cy=292, olcek=0.96, stil="acik")
        elif hava_kodu == "bulutlu":
            self._ciz_bulut(tuval, cx=300, cy=218, olcek=0.78, stil="arka")
            self._ciz_bulut(tuval, cx=238, cy=286, olcek=1.02, stil="kapali")
        elif hava_kodu == "yagmurlu":
            self._ciz_bulut(tuval, cx=256, cy=224, olcek=0.98, stil="kapali")
            d = ImageDraw.Draw(tuval)
            self._ciz_yagmur(d, cx=256, cy=388)
        elif hava_kodu == "gun_batimi_yagmurlu":
            self._ciz_gun_batimi(d, cx=256, cy=220)
            self._ciz_bulut(tuval, cx=256, cy=236, olcek=0.92, stil="kapali")
            d = ImageDraw.Draw(tuval)
            self._ciz_yagmur(d, cx=256, cy=392)
        elif hava_kodu == "gece_yagmurlu":
            self._ciz_dolunay(tuval, cx=346, cy=166, r=66, yildizlar=False)
            self._ciz_bulut(tuval, cx=244, cy=232, olcek=0.94, stil="firtina")
            d = ImageDraw.Draw(tuval)
            self._ciz_yagmur(d, cx=256, cy=388)
        elif hava_kodu == "karli":
            self._ciz_bulut(tuval, cx=256, cy=224, olcek=0.98, stil="kapali")
            d = ImageDraw.Draw(tuval)
            self._ciz_kar(d, cx=256, cy=392)
        elif hava_kodu == "gun_batimi_karli":
            self._ciz_gun_batimi(d, cx=256, cy=220)
            self._ciz_bulut(tuval, cx=256, cy=236, olcek=0.92, stil="kapali")
            d = ImageDraw.Draw(tuval)
            self._ciz_kar(d, cx=256, cy=392)
        elif hava_kodu == "gece_karli":
            self._ciz_dolunay(tuval, cx=346, cy=166, r=66, yildizlar=False)
            self._ciz_bulut(tuval, cx=244, cy=232, olcek=0.94, stil="firtina")
            d = ImageDraw.Draw(tuval)
            self._ciz_kar(d, cx=256, cy=392)
        elif hava_kodu == "firtina":
            self._ciz_bulut(tuval, cx=256, cy=218, olcek=0.98, stil="firtina")
            d = ImageDraw.Draw(tuval)
            self._ciz_yagmur(d, cx=256, cy=388)
            self._ciz_simsek(d, cx=256, cy=366, olcek=1.0)
        elif hava_kodu == "gun_batimi_firtina":
            self._ciz_gun_batimi(d, cx=256, cy=220)
            self._ciz_bulut(tuval, cx=256, cy=230, olcek=0.94, stil="firtina")
            d = ImageDraw.Draw(tuval)
            self._ciz_simsek(d, cx=256, cy=370, olcek=0.96)
        elif hava_kodu == "gece_firtina":
            self._ciz_dolunay(tuval, cx=346, cy=166, r=66, yildizlar=False)
            self._ciz_bulut(tuval, cx=244, cy=232, olcek=0.94, stil="firtina")
            d = ImageDraw.Draw(tuval)
            self._ciz_simsek(d, cx=256, cy=370, olcek=0.96)
        elif hava_kodu == "sisli":
            self._ciz_bulut(tuval, cx=256, cy=214, olcek=0.90, stil="kapali")
            d = ImageDraw.Draw(tuval)
            self._ciz_sis(d, cx=256, cy=366)
        elif hava_kodu == "gece_acik":
            self._ciz_dolunay(tuval, cx=248, cy=252, r=108, yildizlar=True)
        elif hava_kodu == "parcali_bulutlu_gece":
            self._ciz_dolunay(tuval, cx=202, cy=192, r=78, yildizlar=True)
            self._ciz_bulut(tuval, cx=282, cy=296, olcek=0.95, stil="acik")
        elif hava_kodu == "cevrimdisi":
            self._ciz_bulut(tuval, cx=256, cy=256, olcek=0.98, stil="cevrimdisi")
            d = ImageDraw.Draw(tuval)
            self._ciz_cevrimdisi_sembol(d, cx=256, cy=262)

        sonuc = tuval.resize((int(boyut), int(boyut)), Image.Resampling.LANCZOS)
        self._TEMEL_IKON_ONBELLEK[anahtar] = sonuc
        return sonuc.copy()

    def durum_rozeti_olustur(self, rozet_kodu="otomatik", boyut=256):
        """Uygulama çalışma durumuna ait sağ-alt köşe rozet katmanını (RGBA) üretir."""
        if not rozet_kodu or rozet_kodu == "otomatik" or rozet_kodu not in UYGULAMA_DURUM_ROZETLERI:
            return Image.new("RGBA", (int(boyut), int(boyut)), (0, 0, 0, 0))
        anahtar = (rozet_kodu, int(boyut))
        if anahtar in self._ROZET_IKON_ONBELLEK:
            return self._ROZET_IKON_ONBELLEK[anahtar].copy()

        katman = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
        d = ImageDraw.Draw(katman)
        cx, cy, r = 388, 388, 94
        # Koyu lacivert ayırıcı dış halka
        d.ellipse([cx - r - 14, cy - r - 14, cx + r + 14, cy + r + 14], fill=(10, 22, 48, 255))

        renkler = {
            "manuel_ayar": ((0, 176, 212, 255), (180, 244, 255, 255)),
            "manuel_profil": ((16, 185, 129, 255), (186, 250, 224, 255)),
            "duraklatildi": ((245, 158, 11, 255), (255, 232, 178, 255)),
            "cevrimdisi": ((84, 110, 122, 255), (207, 216, 220, 255)),
            "hata": ((229, 57, 53, 255), (255, 205, 210, 255)),
            "oyun_bonusu": ((124, 58, 237, 255), (221, 214, 254, 255)),
            "ders_bonusu": ((14, 165, 233, 255), (224, 242, 254, 255)),
        }
        dolgu, cerceve = renkler[rozet_kodu]
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=dolgu, outline=cerceve, width=8)

        beyaz = (255, 255, 255, 255)
        if rozet_kodu == "manuel_ayar":
            # Parlaklık sürgüsü (slider) sembolü
            d.rounded_rectangle([cx - 52, cy - 10, cx + 52, cy + 10], radius=10, fill=beyaz)
            d.ellipse([cx + 4, cy - 28, cx + 44, cy + 28], fill=beyaz, outline=(0, 120, 150, 255), width=6)
        elif rozet_kodu == "manuel_profil":
            # Seçili profil onay (checkmark) sembolü
            d.line([cx - 42, cy + 2, cx - 12, cy + 32], fill=beyaz, width=18)
            d.line([cx - 14, cy + 32, cx + 44, cy - 28], fill=beyaz, width=18)
        elif rozet_kodu == "duraklatildi":
            # Duraklatma (||) sembolü
            d.rounded_rectangle([cx - 36, cy - 40, cx - 10, cy + 40], radius=8, fill=beyaz)
            d.rounded_rectangle([cx + 10, cy - 40, cx + 36, cy + 40], radius=8, fill=beyaz)
        elif rozet_kodu == "cevrimdisi":
            # Çevrimdışı çapraz kesik çizgi ve nokta
            d.arc([cx - 46, cy - 36, cx + 46, cy + 46], 210, 330, fill=beyaz, width=14)
            d.ellipse([cx - 12, cy + 14, cx + 12, cy + 38], fill=beyaz)
            d.line([cx - 42, cy - 38, cx + 42, cy + 42], fill=(255, 213, 79, 255), width=16)
        elif rozet_kodu == "hata":
            # Ünlem (!) sembolü
            d.rounded_rectangle([cx - 12, cy - 46, cx + 12, cy + 8], radius=10, fill=beyaz)
            d.ellipse([cx - 13, cy + 22, cx + 13, cy + 48], fill=beyaz)
        elif rozet_kodu == "oyun_bonusu":
            # Gamepad sembolü
            d.rounded_rectangle([cx - 52, cy - 29, cx + 52, cy + 29], radius=18, fill=beyaz)
            mor = (124, 58, 237, 255)
            # Sol D-Pad (artı)
            d.rounded_rectangle([cx - 30, cy - 15, cx - 22, cy + 15], radius=2, fill=mor)
            d.rounded_rectangle([cx - 38, cy - 7, cx - 14, cy + 7], radius=2, fill=mor)
            # Sağ 4 aksiyon butonu (elmas)
            for bx, by in [(cx + 26, cy - 10), (cx + 26, cy + 10), (cx + 16, cy), (cx + 36, cy)]:
                d.ellipse([bx - 4, by - 4, bx + 4, by + 4], fill=mor)
        elif rozet_kodu == "ders_bonusu":
            # Kullanıcının referans açık kitap ikonografisi (Kuş kanadı yok; dik, katmanlı açık kitap)
            beyaz = (255, 255, 255, 255)
            acik_mavi = (224, 242, 254, 255)

            # 1. Sol ve Sağ Dış Kapak (L-biçimli sert kapak ve taban)
            sol_kapak = [
                (cx - 68, cy - 27),
                (cx - 68, cy + 44),
                (cx - 10, cy + 44),
                (cx - 30, cy + 38),
                (cx - 62, cy + 33),
                (cx - 62, cy - 27)
            ]
            sag_kapak = [
                (cx + 68, cy - 27),
                (cx + 62, cy - 27),
                (cx + 62, cy + 33),
                (cx + 30, cy + 38),
                (cx + 10, cy + 44),
                (cx + 68, cy + 44)
            ]
            d.polygon(sol_kapak, fill=acik_mavi)
            d.polygon(sag_kapak, fill=acik_mavi)

            # 2. Sol ve Sağ Ara Sayfa Yaprakları (Açılan dikey ara sayfalar)
            sol_ara = [
                (cx - 56, cy - 38),
                (cx - 56, cy + 32),
                (cx - 24, cy + 35),
                (cx - 50, cy + 29),
                (cx - 50, cy - 38)
            ]
            sag_ara = [
                (cx + 56, cy - 38),
                (cx + 50, cy - 38),
                (cx + 50, cy + 29),
                (cx + 24, cy + 35),
                (cx + 56, cy + 32)
            ]
            d.polygon(sol_ara, fill=acik_mavi)
            d.polygon(sag_ara, fill=acik_mavi)

            # 3. Sol ve Sağ Ana Sayfalar (Ön plandaki iki büyük açık sayfa)
            sol_ana = [
                (cx - 45, cy - 44),
                (cx - 45, cy + 23),
                (cx - 34, cy + 29),
                (cx - 19, cy + 34),
                (cx - 3, cy + 41),
                (cx - 3, cy - 22),
                (cx - 11, cy - 31),
                (cx - 24, cy - 37),
                (cx - 41, cy - 44)
            ]
            sag_ana = [
                (cx + 45, cy - 44),
                (cx + 41, cy - 44),
                (cx + 24, cy - 37),
                (cx + 11, cy - 31),
                (cx + 3, cy - 22),
                (cx + 3, cy + 41),
                (cx + 19, cy + 34),
                (cx + 34, cy + 29),
                (cx + 45, cy + 23)
            ]
            d.polygon(sol_ana, fill=beyaz)
            d.polygon(sag_ana, fill=beyaz)
        sonuc = katman.resize((int(boyut), int(boyut)), Image.Resampling.LANCZOS)
        self._ROZET_IKON_ONBELLEK[anahtar] = sonuc
        return sonuc.copy()

    def ikon_olustur(self, durum_kodu="gunduz_acik", rozet_kodu=None, boyut=256):
        """
        Temel hava durumu ikonu ile uygulama durum rozetini birleştirerek RGBA PIL.Image döndürür.
        durum_kodu 'hava__rozet' birleşik biçiminde verilirse otomatik ayrıştırılır.
        Bellek içi önbellekleme ile aynı kombinasyon için gereksiz çizim yapılmasını önler.
        """
        hava_kodu = durum_kodu or "gunduz_acik"
        if "__" in str(hava_kodu) and rozet_kodu is None:
            hava_kodu, rozet_kodu = str(hava_kodu).split("__", 1)
        if rozet_kodu is None:
            rozet_kodu = "otomatik"

        anahtar = (str(hava_kodu), str(rozet_kodu), int(boyut))
        if anahtar in self._BILESIK_IKON_ONBELLEK:
            return self._BILESIK_IKON_ONBELLEK[anahtar].copy()

        temel = self.temel_hava_ikonu_olustur(hava_kodu, boyut=boyut)
        if rozet_kodu and rozet_kodu != "otomatik":
            rozet = self.durum_rozeti_olustur(rozet_kodu, boyut=boyut)
            temel = Image.alpha_composite(temel, rozet)
        self._BILESIK_IKON_ONBELLEK[anahtar] = temel
        return temel.copy()

    def ikon_tipi_belirle(self, saat, gun_dogumu, gun_batimi, bulut, yagis, w_code, online):
        if self.dev_zorla_ikon:
            return self.dev_zorla_ikon

        gece_mi = (saat >= gun_batimi or saat < gun_dogumu)
        firtina_mi = (w_code in (96, 99)) or (w_code == 95 and yagis >= 0.5)
        kar_mi = w_code in (71, 73, 75, 77, 85, 86)
        yagis_var_mi = (
            (yagis > 0 and not kar_mi and not firtina_mi)
            or (w_code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82))
            or (w_code == 95 and yagis < 0.5)
        )
        sis_mi = w_code in (45, 48)

        # Gün batımı geçiş penceresi: Batımdan 45 dk önce başlar, batımdan 30 dk sonra (alacakaranlık sonu) biter
        batis_baslangic = gun_batimi - 0.75
        batis_bitis = gun_batimi + 0.5
        gun_batimi_penceresi = (batis_baslangic <= saat < batis_bitis)
        gece_penceresi = (saat >= batis_bitis or saat < gun_dogumu)

        # 1. Hava olayları varsa (fırtına, kar, yağmur, sis, bulut) hava ve zaman bağlamı birlikte değerlendirilir
        if firtina_mi:
            if gun_batimi_penceresi:
                return "gun_batimi_firtina"
            return "gece_firtina" if gece_penceresi else "firtina"
        if kar_mi:
            if gun_batimi_penceresi:
                return "gun_batimi_karli"
            return "gece_karli" if gece_penceresi else "karli"
        if yagis_var_mi:
            if gun_batimi_penceresi:
                return "gun_batimi_yagmurlu"
            if gece_penceresi:
                return "gece_yagmurlu"
            return "yagmurlu"
        if sis_mi:
            return "sisli"
        if bulut >= 60 or w_code == 3:
            return "bulutlu"
        if bulut >= 20 or w_code == 2:
            if gun_batimi_penceresi:
                return "gun_batimi_parcali_bulutlu"
            return "parcali_bulutlu_gece" if gece_penceresi else "parcali_bulutlu_gunduz"

        # 2. Gökyüzü açık veya çevrimdışı durumda 6 farklı zaman dilimi simgesi seçilir:
        if saat < 4.0 or saat >= 23.5:
            return "derin_gece"

        if gun_batimi_penceresi:
            return "gun_batimi"

        if gece_penceresi:
            return "gece_acik"

        if saat < 10.0:
            return "gun_dogumu"

        if 13.5 <= saat < batis_baslangic:
            return "peak_gunes"

        return "gunduz_acik"

    def cevrimici_mi(self):
        """Ağ/API bağlantısının aktif ve güncel olup olmadığını belirler (A1)."""
        if self.dev_sim_hava is not None:
            return bool(self.dev_sim_hava[0])
        if self.son_api_basarisiz is not None or self.api_verisi is None:
            return False
        return bool(self.api_verisi[0])

    def uygulama_durumu_belirle(self, online=None, hata=None):
        """
        Mevcut durum değişkenlerinden uygulama çalışma durumu rozetini belirler.
        Öncelik sırası: hata > duraklatildi > manuel_ayar > manuel_profil > cevrimdisi > oyun_bonusu > otomatik.
        """
        with self.gecis_kilit:
            kritik = self.kritik_hata if hata is None else bool(hata)
            bitis = self.manuel_bitis_zamani
            profil_adi = self.secili_profil_adi
            if bitis is not None:
                now_val = self._dt_now() if hasattr(self, "_dt_now") else _get_datetime().now()
                manuel_aktif = (bitis - now_val).total_seconds() > 0
            else:
                manuel_aktif = profil_adi is not None

        if kritik:
            return "hata"
        if manuel_aktif and profil_adi:
            if profil_adi == "Duraklatıldı":
                return "duraklatildi"
            if profil_adi == "Manuel Ayar" or str(profil_adi).startswith("Kısayol"):
                return "manuel_ayar"
            return "manuel_profil"

        if online is None:
            online = self.cevrimici_mi()
        if not online:
            return "cevrimdisi"

        if getattr(self, "oyun_acik_mi", False) and getattr(self, "aktif_oyun_on_planda", False):
            return "oyun_bonusu"

        if getattr(self, "ders_acik_mi", False):
            return "ders_bonusu"

        if getattr(self, "oyun_acik_mi", False):
            return "oyun_bonusu"

        return "otomatik"

    def ikon_durum_anahtari_olustur(self, hava_kodu=None, durum_kodu=None, online=None, hata=None):
        """(kanonik_anahtar_str, hava_kodu, durum_rozet_kodu) üçlüsünü döndürür; HTTP isteği yapmaz."""
        if hava_kodu is not None and "__" in str(hava_kodu) and durum_kodu is None:
            hava_kodu, durum_kodu = str(hava_kodu).split("__", 1)

        if hava_kodu is None or (online is None and durum_kodu is None):
            saat = self.aktif_saat_ondalik()
            online_c, bulut, yagis, _, dogum, batim, w_code = self.hava_durumu_getir(salt_okunur=True)
            if online is None:
                online = self.cevrimici_mi()
            if hava_kodu is None:
                hava_kodu = self.ikon_tipi_belirle(saat, dogum, batim, bulut, yagis, w_code, online)

        if hava_kodu not in TEMEL_HAVA_IKONLARI:
            hava_kodu = "cevrimdisi" if online is False else "gunduz_acik"

        if durum_kodu is None:
            durum_kodu = self.uygulama_durumu_belirle(online=online, hata=hata)
        elif durum_kodu not in UYGULAMA_DURUM_ROZETLERI:
            durum_kodu = "otomatik"

        return f"{hava_kodu}__{durum_kodu}", hava_kodu, durum_kodu

    def ikon_dosyasi_hazirla(self, hava_kodu, rozet_kodu="otomatik"):
        """
        (hava_kodu, rozet_kodu) kombinasyonuna ait çok boyutlu .ico dosyasının yolunu döndürür.
        Dosya zaten mevcutsa yeniden diske yazmaz; yoksa güvenli biçimde oluşturur.
        """
        if "__" in str(hava_kodu) and (not rozet_kodu or rozet_kodu == "otomatik"):
            hava_kodu, rozet_kodu = str(hava_kodu).split("__", 1)
        if hava_kodu not in TEMEL_HAVA_IKONLARI and hava_kodu not in ("peak_gunes_alt1", "peak_gunes_alt2"):
            hava_kodu = "gunduz_acik"
        if not rozet_kodu or rozet_kodu not in UYGULAMA_DURUM_ROZETLERI:
            rozet_kodu = "otomatik"

        ico_klasor = os.path.join(self.ikon_klasoru or IKON_ANA_KLASOR, "ico")
        ico_yolu = os.path.abspath(os.path.join(ico_klasor, f"{hava_kodu}__{rozet_kodu}.ico"))
        if os.path.isfile(ico_yolu) and os.path.getsize(ico_yolu) > 0:
            return ico_yolu

        try:
            os.makedirs(ico_klasor, exist_ok=True)
            img_256 = self.ikon_olustur(hava_kodu, rozet_kodu=rozet_kodu, boyut=256)
            gecici_yol = f"{ico_yolu}.{os.getpid()}.{threading.get_ident()}.tmp"
            img_256.save(gecici_yol, format="ICO", sizes=ICO_BOYUTLARI)
            os.replace(gecici_yol, ico_yolu)
            return ico_yolu
        except Exception:
            kayit("ico_uret", f"İkon dosyası oluşturulamadı: {ico_yolu}", hata=True)
            return None


    def _svg_kaynak_metni_uret(self, kod, rozet_mi=False):
        """Verilen temel hava durumu veya durum rozeti kodu için vektör SVG kaynak metni döndürür."""
        if rozet_mi:
            renk_harita = {
                "manuel_ayar": ("#00B0D4", "#B4F4FF", '<rect x="148" y="190" width="104" height="20" rx="10" fill="#FFF"/><circle cx="224" cy="200" r="26" fill="#FFF" stroke="#007896" stroke-width="6"/>'),
                "manuel_profil": ("#10B981", "#BAFAE0", '<polyline points="158,202 188,232 244,172" fill="none" stroke="#FFF" stroke-width="18" stroke-linecap="round" stroke-linejoin="round"/>'),
                "duraklatildi": ("#F59E0B", "#FFE8B2", '<rect x="168" y="162" width="24" height="76" rx="8" fill="#FFF"/><rect x="208" y="162" width="24" height="76" rx="8" fill="#FFF"/>'),
                "cevrimdisi": ("#546E7A", "#CFD8DC", '<circle cx="200" cy="216" r="11" fill="#FFF"/><line x1="162" y1="164" x2="238" y2="238" stroke="#FFD54F" stroke-width="15" stroke-linecap="round"/>'),
                "hata": ("#E53935", "#FFCDD2", '<rect x="188" y="156" width="24" height="52" rx="10" fill="#FFF"/><circle cx="200" cy="228" r="13" fill="#FFF"/>'),
                "oyun_bonusu": ("#7C3AED", "#DDD6FE", '<rect x="156" y="178" width="88" height="44" rx="16" fill="#FFF"/><rect x="172" y="190" width="8" height="20" rx="2" fill="#7C3AED"/><rect x="166" y="196" width="20" height="8" rx="2" fill="#7C3AED"/><circle cx="218" cy="192" r="3.5" fill="#7C3AED"/><circle cx="218" cy="208" r="3.5" fill="#7C3AED"/><circle cx="210" cy="200" r="3.5" fill="#7C3AED"/><circle cx="226" cy="200" r="3.5" fill="#7C3AED"/>'),
                "ders_bonusu": (
                    "#0EA5E9", "#E0F2FE",
                    '<polygon points="167,187 167,222 195,222 185,219 170,217 170,187" fill="#E0F2FE"/>'
                    '<polygon points="233,187 230,187 230,217 215,219 205,222 233,222" fill="#E0F2FE"/>'
                    '<polygon points="173,181 173,216 188,218 176,215 176,181" fill="#E0F2FE"/>'
                    '<polygon points="227,181 224,181 224,215 212,218 227,216" fill="#E0F2FE"/>'
                    '<polygon points="178,178 178,211 183,214 191,217 198,220 198,189 194,185 188,182 180,178" fill="#FFF"/>'
                    '<polygon points="222,178 220,178 212,182 206,185 202,189 202,220 209,217 217,214 222,211" fill="#FFF"/>'
                ),
            }
            dolgu, cerceve, icerik = renk_harita.get(kod, renk_harita["manuel_ayar"])
            return (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">\n'
                f'  <circle cx="200" cy="200" r="52" fill="#0A1630"/>\n'
                f'  <circle cx="200" cy="200" r="45" fill="{dolgu}" stroke="{cerceve}" stroke-width="4"/>\n'
                f'  {icerik}\n'
                '</svg>\n'
            )

        sembol_svg = {
            "gunduz_acik": '<circle cx="128" cy="128" r="46" fill="#FFCE26" stroke="#F28A08" stroke-width="5"/>',
            "peak_gunes": '<circle cx="128" cy="128" r="75" fill="#FF9800" opacity="0.25"/><polygon points="128,32 136,88 128,94 120,88" fill="#FFB300"/><polygon points="128,224 136,168 128,162 120,168" fill="#FFB300"/><polygon points="32,128 88,120 94,128 88,136" fill="#FFB300"/><polygon points="224,128 168,120 162,128 168,136" fill="#FFB300"/><polygon points="60,60 100,88 94,94 88,100" fill="#FFD60A"/><polygon points="196,60 156,88 162,94 168,100" fill="#FFD60A"/><polygon points="60,196 100,168 94,162 88,156" fill="#FFD60A"/><polygon points="196,196 156,168 162,162 168,156" fill="#FFD60A"/><circle cx="128" cy="128" r="44" fill="#FFD60A" stroke="#E65100" stroke-width="4"/><circle cx="128" cy="128" r="22" fill="#FFFFEB"/>',
            "peak_gunes_akkor_tac": '<circle cx="128" cy="128" r="74" fill="#FF8F00" opacity="0.35"/><circle cx="128" cy="128" r="48" fill="#FFC107" stroke="#E65100" stroke-width="5"/><circle cx="128" cy="128" r="24" fill="#FFF9C4"/>',
            "peak_gunes_alt1": '<circle cx="128" cy="128" r="75" fill="#FF9800" opacity="0.25"/><polygon points="128,32 136,88 128,94 120,88" fill="#FFB300"/><polygon points="128,224 136,168 128,162 120,168" fill="#FFB300"/><polygon points="32,128 88,120 94,128 88,136" fill="#FFB300"/><polygon points="224,128 168,120 162,128 168,136" fill="#FFB300"/><polygon points="60,60 100,88 94,94 88,100" fill="#FFD60A"/><polygon points="196,60 156,88 162,94 168,100" fill="#FFD60A"/><polygon points="60,196 100,168 94,162 88,156" fill="#FFD60A"/><polygon points="196,196 156,168 162,162 168,156" fill="#FFD60A"/><circle cx="128" cy="128" r="44" fill="#FFD60A" stroke="#E65100" stroke-width="4"/><circle cx="128" cy="128" r="22" fill="#FFFFEB"/>',
            "peak_gunes_alt2": '<circle cx="128" cy="128" r="88" fill="#FF5722" opacity="0.2"/><circle cx="128" cy="128" r="71" fill="#FF9800" opacity="0.35"/><g stroke="#FF6F00" stroke-width="14" stroke-linecap="round"><line x1="128" y1="30" x2="128" y2="98"/><line x1="128" y1="226" x2="128" y2="158"/><line x1="30" y1="128" x2="98" y2="128"/><line x1="226" y1="128" x2="158" y2="128"/></g><g stroke="#FFC107" stroke-width="9" stroke-linecap="round"><line x1="59" y1="59" x2="96" y2="96"/><line x1="197" y1="59" x2="160" y2="96"/><line x1="59" y1="197" x2="96" y2="160"/><line x1="197" y1="197" x2="160" y2="160"/></g><circle cx="128" cy="128" r="48" fill="#FF8F00" stroke="#D84315" stroke-width="4"/><circle cx="128" cy="128" r="41" fill="#FFD60A"/><circle cx="128" cy="128" r="24" fill="#FFFFF0"/>',
            "gun_dogumu": '<g stroke="#FFCE26" stroke-width="7" stroke-linecap="round"><line x1="68" y1="126" x2="52" y2="120"/><line x1="88" y1="102" x2="74" y2="88"/><line x1="128" y1="92" x2="128" y2="72"/><line x1="168" y1="102" x2="182" y2="88"/><line x1="188" y1="126" x2="204" y2="120"/></g><path d="M 85,140 A 43,43 0 0,1 171,140 Z" fill="#FFCE26" stroke="#F59E0B" stroke-width="3"/><rect x="32" y="140" width="192" height="10" rx="5" fill="#FFA826"/><rect x="52" y="156" width="152" height="8" rx="4" fill="#4FC3F7"/><rect x="74" y="172" width="108" height="6" rx="3" fill="#2979FF"/>',
            "gun_batimi": '<ellipse cx="128" cy="140" rx="75" ry="55" fill="#E63C28" opacity="0.25"/><ellipse cx="128" cy="140" rx="55" ry="40" fill="#FF6E00" opacity="0.35"/><g stroke="#FF6E14" stroke-width="7" stroke-linecap="round"><line x1="68" y1="126" x2="52" y2="120"/><line x1="88" y1="102" x2="74" y2="88"/><line x1="128" y1="92" x2="128" y2="72"/><line x1="168" y1="102" x2="182" y2="88"/><line x1="188" y1="126" x2="204" y2="120"/></g><path d="M 85,140 A 43,43 0 0,1 171,140 Z" fill="#FF7010" stroke="#D82C00" stroke-width="3"/><path d="M 104,140 A 24,24 0 0,1 152,140 Z" fill="#FFB703"/><rect x="30" y="136" width="196" height="10" rx="5" fill="#FF821E" stroke="#D82C00" stroke-width="1"/><rect x="50" y="154" width="156" height="8" rx="4" fill="#C2185B"/><rect x="72" y="169" width="112" height="7" rx="3.5" fill="#7B1FA2"/><rect x="95" y="182" width="66" height="6" rx="3" fill="#4527A0"/>',
            "sabah": '<g stroke="#FFCE26" stroke-width="7" stroke-linecap="round"><line x1="68" y1="126" x2="52" y2="120"/><line x1="88" y1="102" x2="74" y2="88"/><line x1="128" y1="92" x2="128" y2="72"/><line x1="168" y1="102" x2="182" y2="88"/><line x1="188" y1="126" x2="204" y2="120"/></g><path d="M 85,140 A 43,43 0 0,1 171,140 Z" fill="#FFCE26" stroke="#F59E0B" stroke-width="3"/><rect x="32" y="140" width="192" height="10" rx="5" fill="#FFA826"/><rect x="52" y="156" width="152" height="8" rx="4" fill="#4FC3F7"/><rect x="74" y="172" width="108" height="6" rx="3" fill="#2979FF"/>',
            "derin_gece": '<circle cx="96" cy="142" r="46" fill="#CFE2FF" stroke="#7DB2F5" stroke-width="4"/><circle cx="118" cy="132" r="38" fill="#0B1838"/><g stroke="#A5F3FC" stroke-linecap="round" stroke-linejoin="round"><path d="M 165,48 L 208,48 L 165,92 L 208,92" stroke-width="12" fill="none"/><path d="M 138,98 L 168,98 L 138,128 L 168,128" stroke-width="9" fill="none"/><path d="M 116,136 L 136,136 L 116,156 L 136,156" stroke-width="7" fill="none"/></g><circle cx="48" cy="74" r="3" fill="#E0F2FE"/><circle cx="76" cy="46" r="2.5" fill="#E0F2FE"/><circle cx="52" cy="180" r="2.5" fill="#E0F2FE"/>',
            "parcali_bulutlu_gunduz": '<circle cx="96" cy="96" r="35" fill="#FFCE26"/><rect x="76" y="122" width="128" height="58" rx="28" fill="#F2F8FF" stroke="#90B2E0" stroke-width="3"/>',
            "gun_batimi_parcali_bulutlu": '<g stroke="#FF6E14" stroke-width="6" stroke-linecap="round"><line x1="68" y1="126" x2="52" y2="120"/><line x1="88" y1="102" x2="74" y2="88"/><line x1="128" y1="92" x2="128" y2="72"/><line x1="168" y1="102" x2="182" y2="88"/></g><path d="M 85,140 A 43,43 0 0,1 171,140 Z" fill="#FF7010" stroke="#D82C00" stroke-width="3"/><rect x="76" y="122" width="128" height="58" rx="28" fill="#F2F8FF" stroke="#90B2E0" stroke-width="3"/>',
            "bulutlu": '<rect x="88" y="92" width="110" height="48" rx="24" fill="#84A0CC"/><rect x="56" y="118" width="136" height="62" rx="30" fill="#D6E4F8" stroke="#7696C4" stroke-width="3"/>',
            "yagmurlu": '<rect x="60" y="92" width="136" height="60" rx="28" fill="#D6E4F8"/><line x1="92" y1="170" x2="78" y2="206" stroke="#38B6FF" stroke-width="11" stroke-linecap="round"/><line x1="128" y1="170" x2="114" y2="206" stroke="#38B6FF" stroke-width="11" stroke-linecap="round"/><line x1="164" y1="170" x2="150" y2="206" stroke="#38B6FF" stroke-width="11" stroke-linecap="round"/>',
            "gun_batimi_yagmurlu": '<g stroke="#FF6E14" stroke-width="6" stroke-linecap="round"><line x1="88" y1="90" x2="76" y2="76"/><line x1="128" y1="80" x2="128" y2="62"/><line x1="168" y1="90" x2="180" y2="76"/></g><path d="M 96,118 A 32,32 0 0,1 160,118 Z" fill="#FF7010" stroke="#D82C00" stroke-width="2"/><rect x="44" y="116" width="168" height="8" rx="4" fill="#FF821E"/><rect x="60" y="94" width="136" height="58" rx="28" fill="#D6E4F8"/><line x1="92" y1="170" x2="78" y2="206" stroke="#38B6FF" stroke-width="11" stroke-linecap="round"/><line x1="128" y1="170" x2="114" y2="206" stroke="#38B6FF" stroke-width="11" stroke-linecap="round"/><line x1="164" y1="170" x2="150" y2="206" stroke="#38B6FF" stroke-width="11" stroke-linecap="round"/>',
            "gece_yagmurlu": '<circle cx="172" cy="80" r="32" fill="#E8F1FF"/><circle cx="186" cy="74" r="26" fill="#112450"/><rect x="56" y="96" width="132" height="56" rx="28" fill="#8EA6C8"/><line x1="92" y1="170" x2="78" y2="206" stroke="#38B6FF" stroke-width="11" stroke-linecap="round"/><line x1="128" y1="170" x2="114" y2="206" stroke="#38B6FF" stroke-width="11" stroke-linecap="round"/><line x1="164" y1="170" x2="150" y2="206" stroke="#38B6FF" stroke-width="11" stroke-linecap="round"/>',
            "karli": '<rect x="60" y="88" width="136" height="58" rx="28" fill="#D6E4F8" stroke="#90B2E0" stroke-width="3"/><g stroke="#FFFFFF" stroke-width="6" stroke-linecap="round"><line x1="92" y1="168" x2="92" y2="198"/><line x1="77" y1="183" x2="107" y2="183"/><line x1="81" y1="172" x2="103" y2="194"/><line x1="81" y1="194" x2="103" y2="172"/><line x1="136" y1="182" x2="136" y2="216"/><line x1="119" y1="199" x2="153" y2="199"/><line x1="124" y1="187" x2="148" y2="211"/><line x1="124" y1="211" x2="148" y2="187"/><line x1="176" y1="168" x2="176" y2="198"/><line x1="161" y1="183" x2="191" y2="183"/><line x1="165" y1="172" x2="187" y2="194"/><line x1="165" y1="194" x2="187" y2="172"/></g>',
            "gun_batimi_karli": '<g stroke="#FF6E14" stroke-width="6" stroke-linecap="round"><line x1="88" y1="90" x2="76" y2="76"/><line x1="128" y1="80" x2="128" y2="62"/><line x1="168" y1="90" x2="180" y2="76"/></g><path d="M 96,118 A 32,32 0 0,1 160,118 Z" fill="#FF7010" stroke="#D82C00" stroke-width="2"/><rect x="44" y="116" width="168" height="8" rx="4" fill="#FF821E"/><rect x="60" y="88" width="136" height="58" rx="28" fill="#D6E4F8" stroke="#90B2E0" stroke-width="3"/><g stroke="#FFFFFF" stroke-width="6" stroke-linecap="round"><line x1="92" y1="168" x2="92" y2="198"/><line x1="77" y1="183" x2="107" y2="183"/><line x1="136" y1="182" x2="136" y2="216"/><line x1="119" y1="199" x2="153" y2="199"/><line x1="176" y1="168" x2="176" y2="198"/><line x1="161" y1="183" x2="191" y2="183"/></g>',
            "gece_karli": '<circle cx="172" cy="80" r="32" fill="#E8F1FF"/><circle cx="186" cy="74" r="26" fill="#112450"/><rect x="56" y="96" width="132" height="56" rx="28" fill="#8EA6C8"/><g stroke="#FFFFFF" stroke-width="6" stroke-linecap="round"><line x1="92" y1="170" x2="92" y2="200"/><line x1="77" y1="185" x2="107" y2="185"/><line x1="81" y1="174" x2="103" y2="196"/><line x1="81" y1="196" x2="103" y2="174"/><line x1="136" y1="184" x2="136" y2="218"/><line x1="119" y1="201" x2="153" y2="201"/><line x1="124" y1="189" x2="148" y2="213"/><line x1="124" y1="213" x2="148" y2="189"/><line x1="176" y1="170" x2="176" y2="200"/><line x1="161" y1="185" x2="191" y2="185"/><line x1="165" y1="174" x2="187" y2="196"/><line x1="165" y1="196" x2="187" y2="174"/></g>',
            "firtina": '<rect x="60" y="88" width="136" height="60" rx="28" fill="#8EA6C8"/><polygon points="136,144 104,186 130,186 116,228 156,176 130,176" fill="#FFD60A" stroke="#E67300" stroke-width="2"/>',
            "gun_batimi_firtina": '<g stroke="#FF6E14" stroke-width="6" stroke-linecap="round"><line x1="88" y1="90" x2="76" y2="76"/><line x1="128" y1="80" x2="128" y2="62"/><line x1="168" y1="90" x2="180" y2="76"/></g><path d="M 96,118 A 32,32 0 0,1 160,118 Z" fill="#FF7010" stroke="#D82C00" stroke-width="2"/><rect x="44" y="116" width="168" height="8" rx="4" fill="#FF821E"/><rect x="60" y="88" width="136" height="60" rx="28" fill="#8EA6C8"/><polygon points="136,144 104,186 130,186 116,228 156,176 130,176" fill="#FFD60A" stroke="#E67300" stroke-width="2"/>',
            "gece_firtina": '<circle cx="172" cy="84" r="32" fill="#E8F1FF"/><rect x="56" y="96" width="132" height="58" rx="28" fill="#8EA6C8"/><polygon points="136,148 104,188 130,188 116,228 156,178 130,178" fill="#FFD60A"/>',
            "sisli": '<rect x="64" y="86" width="128" height="54" rx="26" fill="#D6E4F8"/><rect x="64" y="164" width="128" height="12" rx="6" fill="#DCE8FA"/><rect x="76" y="184" width="122" height="12" rx="6" fill="#B8D2F4"/><rect x="60" y="204" width="116" height="12" rx="6" fill="#94B6E2"/>',
            "gece_acik": '<circle cx="124" cy="126" r="54" fill="#E8F1FF"/><circle cx="148" cy="112" r="44" fill="#112450"/>',
            "parcali_bulutlu_gece": '<circle cx="102" cy="96" r="38" fill="#E8F1FF"/><circle cx="118" cy="86" r="30" fill="#112450"/><rect x="76" y="124" width="128" height="58" rx="28" fill="#F2F8FF"/>',
            "cevrimdisi": '<rect x="60" y="104" width="136" height="62" rx="30" fill="#94A6C0"/><circle cx="128" cy="132" r="20" fill="#3E5270" stroke="#DCE8F8" stroke-width="4"/><line x1="116" y1="120" x2="140" y2="144" stroke="#FFC458" stroke-width="6"/>',
        }.get(kod, "")
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">\n'
            '  <rect x="8" y="8" width="240" height="240" rx="54" fill="#112450" stroke="#2A4C8E" stroke-width="4"/>\n'
            f'  {sembol_svg}\n'
            '</svg>\n'
        )

    def ikon_kaynaklarini_uret(self, hedef_ana_klasor=None, zorla=False):
        """
        Kaynak SVG çizimlerini (kaynak_svg/), yüksek çözünürlüklü PNG bileşenlerini (png_256/)
        ve çok boyutlu Windows .ico dosyalarını (ico/) düzenli klasör yapısında üretir.
        """
        ana = hedef_ana_klasor or self.ikon_klasoru or IKON_ANA_KLASOR
        svg_klasor = os.path.join(ana, "kaynak_svg")
        png_klasor = os.path.join(ana, "png_256")
        ico_klasor = os.path.join(ana, "ico")
        os.makedirs(svg_klasor, exist_ok=True)
        os.makedirs(png_klasor, exist_ok=True)
        os.makedirs(ico_klasor, exist_ok=True)

        uretilen = {"svg": [], "png": [], "ico": []}

        for hava_kodu in TEMEL_HAVA_IKONLARI:
            svg_metni = self._svg_kaynak_metni_uret(hava_kodu, rozet_mi=False)
            svg_yolu = os.path.join(svg_klasor, f"temel_{hava_kodu}.svg")
            svg_yolu_kisa = os.path.join(svg_klasor, f"{hava_kodu}.svg")
            if zorla or not os.path.isfile(svg_yolu):
                with open(svg_yolu, "w", encoding="utf-8") as f:
                    f.write(svg_metni)
            if zorla or not os.path.isfile(svg_yolu_kisa):
                with open(svg_yolu_kisa, "w", encoding="utf-8") as f:
                    f.write(svg_metni)
            uretilen["svg"].append(svg_yolu)

            png_yolu = os.path.join(png_klasor, f"temel_{hava_kodu}.png")
            if zorla or not os.path.isfile(png_yolu):
                self.temel_hava_ikonu_olustur(hava_kodu, boyut=256).save(png_yolu, format="PNG")
            uretilen["png"].append(png_yolu)

        for rozet_kodu in UYGULAMA_DURUM_ROZETLERI:
            if rozet_kodu == "otomatik":
                continue
            svg_yolu = os.path.join(svg_klasor, f"rozet_{rozet_kodu}.svg")
            if zorla or not os.path.isfile(svg_yolu):
                with open(svg_yolu, "w", encoding="utf-8") as f:
                    f.write(self._svg_kaynak_metni_uret(rozet_kodu, rozet_mi=True))
            uretilen["svg"].append(svg_yolu)

            png_yolu = os.path.join(png_klasor, f"rozet_{rozet_kodu}.png")
            if zorla or not os.path.isfile(png_yolu):
                self.durum_rozeti_olustur(rozet_kodu, boyut=256).save(png_yolu, format="PNG")
            uretilen["png"].append(png_yolu)

        eski_klasor = self.ikon_klasoru
        self.ikon_klasoru = ana
        try:
            for hava_kodu in TEMEL_HAVA_IKONLARI:
                for rozet_kodu in UYGULAMA_DURUM_ROZETLERI:
                    ico_yolu = os.path.join(ico_klasor, f"{hava_kodu}__{rozet_kodu}.ico")
                    if zorla and os.path.isfile(ico_yolu):
                        try:
                            os.remove(ico_yolu)
                        except OSError:
                            pass
                    hazir = self.ikon_dosyasi_hazirla(hava_kodu, rozet_kodu=rozet_kodu)
                    if hazir:
                        uretilen["ico"].append(hazir)
        finally:
            self.ikon_klasoru = eski_klasor

        return uretilen
