"""
XG27ACS Akıllı Parlaklık — Saf Hesaplama ve Parlaklık Eğrisi Modülü
Donanım, Windows API veya GUI bağımlılığı içermez.
"""

from typing import NamedTuple, Optional, Tuple
import math
from datetime import date, datetime

# ================= TEMEL SABİTLER =================
LATITUDE = 41.0082
LONGITUDE = 28.9784
_VARSAYILAN_ACIK_ISINIM = (600.0, 400.0)
VARSAYILAN_DOGUM = 7.0
VARSAYILAN_BATIM = 19.5
OFFLINE_PARLAKLIK = 68         # İnternet yokken gündüz için güvenlik tavanı
KISA_DALGA_ALT_ESIK = 280.0    # W/m²: küresel kısa dalga ışınım alt eşiği
KISA_DALGA_TAM_ESIK = 520.0    # W/m²: küresel kısa dalga ışınım tam güç eşiği
DIREKT_ISINIM_ALT_ESIK = 160.0 # W/m²: doğrudan güneş ışınımı alt eşiği
DIREKT_ISINIM_TAM_ESIK = 360.0 # W/m²: doğrudan güneş ışınımı tam güç eşiği

OYUN_BONUSU_GUNDUZ = 12
OYUN_BONUSU_GECE = 8
DERS_BONUSU_GUNDUZ = 5
DERS_BONUSU_GECE = 3

PROFILLER = [
    ("Güneş", 85, "profil_gunes", "profil_adi_gunes"),
    ("Gündüz", 75, "profil_gunduz", "profil_adi_gunduz"),
    ("Bulutlu", 71, "profil_bulutlu", "profil_adi_bulutlu"),
    ("Sabah", 65, "profil_sabah", "profil_adi_sabah"),
    ("Gece", 65, "profil_gece", "profil_adi_gece"),
    ("Derin Gece", 60, "profil_derin_gece", "profil_adi_derin_gece"),
    ("Oyun Modu", None, "profil_oyun", "profil_adi_oyun_modu"),
]
PROFIL_DEGERLERI = {ad: val for ad, val, _, _ in PROFILLER if val is not None}


class HavaVerisi(NamedTuple):
    """Hava durumu verisi için 7 elemanlı, tuple uyumlu veri yapısı."""
    online: bool
    bulut: int
    yagis: float
    sicaklik: float
    gun_dogumu: float
    gun_batimi: float
    w_code: int

    @property
    def hava_kodu(self):
        return self.w_code


def noaa_gunes_saatleri(tarih=None, enlem=41.0082, boylam=28.9784, utc_ofset=None):
    """
    NOAA Solar Calculations algoritmasıyla yerel gün doğumu ve gün batımı saatlerini
    ondalık saat (0.0 - 24.0) olarak hesaplar.
    Kutup bölgesi veya hesaplama hatası durumunda (VARSAYILAN_DOGUM, VARSAYILAN_BATIM) döner.
    """
    try:
        if tarih is None:
            tarih = datetime.now().date()
        elif isinstance(tarih, datetime):
            tarih = tarih.date()

        if utc_ofset is None:
            yerel_ofset = datetime.now().astimezone().utcoffset()
            utc_ofset = round(yerel_ofset.total_seconds() / 3600.0) if yerel_ofset is not None else 3.0

        day_of_year = tarih.timetuple().tm_yday
        gamma = 2.0 * math.pi / 365.0 * (day_of_year - 1)

        eqtime = 229.18 * (
            0.000075
            + 0.001868 * math.cos(gamma)
            - 0.032077 * math.sin(gamma)
            - 0.014615 * math.cos(2.0 * gamma)
            - 0.040849 * math.sin(2.0 * gamma)
        )

        decl = (
            0.006918
            - 0.399912 * math.cos(gamma)
            + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2.0 * gamma)
            + 0.000907 * math.sin(2.0 * gamma)
            - 0.002697 * math.cos(3.0 * gamma)
            + 0.00148 * math.sin(3.0 * gamma)
        )

        zenith = math.radians(90.833)
        lat_rad = math.radians(enlem)

        cos_ha = (math.cos(zenith) / (math.cos(lat_rad) * math.cos(decl))) - (math.tan(lat_rad) * math.tan(decl))

        if cos_ha > 1.0 or cos_ha < -1.0:
            return VARSAYILAN_DOGUM, VARSAYILAN_BATIM

        ha = math.acos(cos_ha)
        ha_deg = math.degrees(ha)

        solar_noon_min = 720.0 - (4.0 * boylam) - eqtime + (utc_ofset * 60.0)
        sunrise_min = solar_noon_min - (ha_deg * 4.0)
        sunset_min = solar_noon_min + (ha_deg * 4.0)

        sunrise_hour = round(sunrise_min / 60.0, 2)
        sunset_hour = round(sunset_min / 60.0, 2)

        if not (0.0 <= sunrise_hour < sunset_hour <= 24.0):
            return VARSAYILAN_DOGUM, VARSAYILAN_BATIM

        return sunrise_hour, sunset_hour
    except Exception:
        return VARSAYILAN_DOGUM, VARSAYILAN_BATIM


def sinirla(x, alt, ust):
    """Değeri [alt, ust] aralığına kırpar."""
    return max(alt, min(ust, x))


def dogrusal(noktalar, x):
    """(zaman, değer) noktaları arasında doğrusal ara değer."""
    if x <= noktalar[0][0]:
        return noktalar[0][1]
    for (x0, y0), (x1, y1) in zip(noktalar, noktalar[1:]):
        if x <= x1:
            if x1 == x0:
                return y1
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return noktalar[-1][1]


def gunluk_egri(saat, dogum, batim):
    """
    Günlük parlaklık eğrisi:
    - 00:00 - 06:00 arası Derin Gece (%60)
    - Sabah uyanış / Gün doğumu - 11:00 arası (%65)
    - 11:00 - 14:30 arası (%65 -> %75 yumuşak geçiş)
    - 14:30 - 17:00 arası baz gündüz (%75, güneş vurursa peak eklenir)
    - 17:00 - Gün batımı (%75 -> %65)
    - Gün batımı - 23:30 arası Gece Modu (%65)
    - 23:30 - 00:00 arası (%65 -> %60 geçiş)
    Tüm gün doğumu senaryolarında noktalar kesinlikle sıralıdır.
    """
    try:
        dogum = float(dogum)
        if not (0.0 <= dogum <= 24.0):
            dogum = VARSAYILAN_DOGUM
    except (TypeError, ValueError):
        dogum = VARSAYILAN_DOGUM

    try:
        batim = float(batim)
        if not (0.0 <= batim <= 24.0):
            batim = VARSAYILAN_BATIM
    except (TypeError, ValueError):
        batim = VARSAYILAN_BATIM

    sabah_uyan = min(6.0, max(0.5, dogum))
    sabah_bas = max(0.0, sabah_uyan - 0.5)
    aksam_bitis = max(17.5, min(23.0, batim))

    noktalar = [
        (0.0, 60.0),
        (sabah_bas, 60.0),
        (sabah_uyan, 65.0),
        (11.0, 65.0),
        (14.5, 75.0),
        (17.0, 75.0),
        (aksam_bitis, 65.0),
        (23.5, 65.0),
        (24.0, 60.0),
    ]
    return dogrusal(noktalar, saat)


def parlaklik_hesapla(saat, bulut, yagis, sicaklik, dogum, batim, w_code=0, isinim=None):
    """(hedef parlaklık, mod metni) döndürür."""
    ham = gunluk_egri(saat, dogum, batim)
    gece = saat >= batim or saat < dogum

    if gece:
        if saat < 6.0:
            mod = "Derin Gece"
        elif saat >= 23.5:
            mod = "Gece Geçişi"
        else:
            mod = "Gece Modu"
        return int(sinirla(round(ham), 60, 100)), mod

    if saat < 11.0:
        mod = "Sabah"
    elif saat < 14.5:
        mod = "Gündüz"
    elif saat <= 17.0:
        mod = "Öğleden Sonra"
    else:
        mod = "Akşamüstü"

    # Bulut / yağış / hava durumu filtresi: Sabah 65'in altına düşürmez, öğleden sonra abartısız kırpar
    net = ham
    if bulut > 0 or yagis > 0:
        taban = 65.0
        kisma = (bulut / 100.0) * 0.25
        if yagis > 0:
            kisma = min(0.40, kisma + 0.12)
        net = taban + max(0.0, ham - taban) * (1.0 - kisma)

    kar_mi = w_code in (71, 73, 75, 77, 85, 86)
    firtina_mi = (w_code in (96, 99)) or (w_code == 95 and yagis >= 0.5)
    yagis_var_mi = (
        (yagis > 0 and not kar_mi and not firtina_mi)
        or (w_code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82))
        or (w_code == 95 and yagis < 0.5)
    )
    sis_mi = w_code in (45, 48)

    if firtina_mi:
        mod += " (Fırtınalı)"
    elif kar_mi:
        mod += " (Kar Yağışlı)"
    elif yagis_var_mi or yagis > 0:
        mod += " (Yağışlı)"
    elif sis_mi:
        mod += " (Sisli)"
    elif bulut >= 50 or w_code == 3:
        mod += " (Bulutlu)"

    # Güneş eve vuruyor (peak): 14:00'te yükselmeye başlar, 14:30 - 17:00 arası tam güçte
    # açık gökte ve güçlü ışınımda 80 taban, sıcaklığa göre max 85
    pencere_bitis = min(17.5, batim - 0.75)
    zaman_w = sinirla((saat - 14.0) / 0.5, 0.0, 1.0) * sinirla((pencere_bitis - saat) / 0.5, 0.0, 1.0)
    yagis_w = 0.0 if yagis > 0 else 1.0
    gok_w = sinirla((50.0 - bulut) / 20.0, 0.0, 1.0)    # bulut %30 altı tam, %50'de sıfır
    kod_w = 1.0 if w_code in (0, 1) else (0.6 if w_code == 2 else 0.0)
    if isinim is None:
        isinim_w = 0.0
    else:
        kisa_dalga, direkt_isinim = isinim
        if kisa_dalga is None or direkt_isinim is None:
            isinim_w = 0.0
        else:
            kisa_w = sinirla(
                (kisa_dalga - KISA_DALGA_ALT_ESIK) / (KISA_DALGA_TAM_ESIK - KISA_DALGA_ALT_ESIK),
                0.0, 1.0,
            )
            direkt_w = sinirla(
                (direkt_isinim - DIREKT_ISINIM_ALT_ESIK) / (DIREKT_ISINIM_TAM_ESIK - DIREKT_ISINIM_ALT_ESIK),
                0.0, 1.0,
            )
            isinim_w = min(kisa_w, direkt_w)
    sic_w = sinirla((sicaklik - 14.0) / 2.0, 0.0, 1.0)  # 14°C'de sıfır, 16°C'de tam
    w = zaman_w * yagis_w * gok_w * kod_w * isinim_w * sic_w
    if w > 0:
        sicaklik_puani = sinirla((sicaklik - 16.0) / 12.0, 0.0, 1.0) * 5.0
        peak = sinirla(80.0 + sicaklik_puani, 80.0, 85.0)
        net = net + (peak - net) * w
        if w >= 0.5:
            mod = "Odaya Güneş Vuruyor"

    return int(sinirla(round(net), 60, 100)), mod


_ESKI_MOD_HAVA_EKLERI = (
    " (Fırtınalı)",
    " (Kar Yağışlı)",
    " (Yağışlı)",
    " (Sisli)",
    " (Bulutlu)",
)

_PROFIL_ANAHTAR_HARITASI = {
    "Sabah": "mod_sabah",
    "Gündüz": "mod_gunduz",
    "Öğleden Sonra": "mod_ogleden_sonra",
    "Akşamüstü": "mod_aksamustu",
    "Gece Modu": "mod_gece_modu",
    "Gece Geçişi": "mod_gece_gecisi",
    "Derin Gece": "mod_derin_gece",
    "Odaya Güneş Vuruyor": "mod_gunes_vuruyor",
}


def hava_durumu_anahtari(w_code=0, bulut=0, yagis=0.0, sicaklik=None):
    """
    Gerçek API verilerinden (weather_code, bulutluluk, yağış, sıcaklık) baskın hava durumu
    çeviri anahtarını döndürür. Saat diliminden bağımsızdır (gece ve gündüz aynı çalışır).

    Baskınlık sırası:
      1. Fırtına (hava_firtinali)
      2. Kar / kar sağanağı (hava_kar_yagisli)
      3. Yağmur / sağanak / çisenti (hava_yagmurlu)
      4. Sis (hava_sisli)
      5. Bulutlu / Parçalı Bulutlu (hava_bulutlu, hava_parcali_bulutlu)
      6. Açık (hava_acik)
    """
    kod = int(w_code or 0)
    bulut_deger = float(bulut or 0)
    yagis_deger = float(yagis or 0.0)

    firtina_mi = (kod in (96, 99)) or (kod == 95 and yagis_deger >= 0.5)
    if firtina_mi:
        return "hava_firtinali"

    kar_kodlari = (71, 73, 75, 77, 85, 86)
    yagmur_kodlari = (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82)

    if kod in kar_kodlari:
        return "hava_kar_yagisli"

    if yagis_deger > 0 and kod not in yagmur_kodlari and kod != 95:
        if sicaklik is not None and float(sicaklik) <= 0.0:
            return "hava_kar_yagisli"

    if kod in yagmur_kodlari or (kod == 95 and yagis_deger < 0.5) or yagis_deger > 0:
        return "hava_yagmurlu"

    if kod in (45, 48):
        return "hava_sisli"

    # Gökyüzü kapalılığı: weather_code ile bulut yüzdesi çelişirse ihtiyatlı uzlaştırma yapılır
    if bulut_deger >= 60:
        return "hava_bulutlu"
    if kod == 3:
        return "hava_parcali_bulutlu" if bulut_deger < 20 else "hava_bulutlu"
    if bulut_deger >= 20 or kod == 2:
        return "hava_parcali_bulutlu"

    return "hava_acik"


def zaman_profili_ayikla(mod_str, online=True):
    """
    parlaklik_hesapla / hedef_parlaklik_hesapla tarafından döndürülen mod dizgesinden
    hava durumu eklerini ayıklayarak saf (dev_onek, profil_anahtari_veya_metin) döndürür.
    """
    metin = str(mod_str or "")
    dev_onek = "DEV:" if metin.startswith("DEV:") else ""
    saf = metin[4:] if dev_onek else metin

    if not online or saf == "İnternet Yok (Sınırlı Mod)":
        return dev_onek, "profil_sinirli_mod"

    for ek in _ESKI_MOD_HAVA_EKLERI:
        if saf.endswith(ek):
            saf = saf[: -len(ek)]
            break

    anahtar = _PROFIL_ANAHTAR_HARITASI.get(saf)
    return dev_onek, (anahtar or saf)
