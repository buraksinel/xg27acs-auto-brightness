"""
XG27ACS Akıllı Parlaklık — Oyun Adı Çözümleme ve Oturum Önbellekleme Modülü

Algılanan oyun sürecinin ham EXE adını kullanıcıya göstermek yerine resmi veya yaygın
bilinen oyun adını belirler. İsim çözümleme öncelik sırası:
1. Güvenilir yerel oyun adı eşleştirmesi (kullanıcı tanımlı + yerleşik tablo)
2. Launcher manifesti / yerel kurulum metadata bilgisi (Steam, Epic Games, GOG)
3. Windows EXE sürüm kaynakları (version.dll: ProductName, FileDescription)
4. Güvenli geri dönüş: Çözülemezse None döner (çağıran katman "Oyun Oynanıyor" /
   "Playing Game" gösterir; ham EXE adı veya tahmin edilen uydurma ad asla gösterilmez).
"""

import ctypes
from ctypes import wintypes
import json
import os
import re
import threading
import time

# ================= WINDOWS API (SÜREÇ YOLU VE DOSYA SÜRÜM BİLGİSİ) =================
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.QueryFullProcessImageNameW.argtypes = (
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
)
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

try:
    _version = ctypes.WinDLL("version", use_last_error=True)
    _version.GetFileVersionInfoSizeW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD))
    _version.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    _version.GetFileVersionInfoW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
    _version.GetFileVersionInfoW.restype = wintypes.BOOL
    _version.VerQueryValueW.argtypes = (
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.UINT),
    )
    _version.VerQueryValueW.restype = wintypes.BOOL
except Exception:
    _version = None


# ================= 1. YEREL BİLİNEN OYUN ADLARI TABLOSU =================
# Yalnızca ayırt edici ve tekil oyun EXE adları yer alır.
# "game.exe", "shipping.exe", "launcher.exe", "acs.exe" gibi belirsiz/jenerik EXE adları
# kasıtlı olarak bu tabloya eklenmez; onlar manifest ve EXE ürün bilgisinden çözülür.
BILINEN_OYUN_ADLARI = {
    # Assassin's Creed serisi
    "acblackflag.exe": "Assassin's Creed Black Flag",
    "ac4bfsp.exe": "Assassin's Creed Black Flag",
    "ac4bfmp.exe": "Assassin's Creed Black Flag",
    "acbsp.exe": "Assassin's Creed Brotherhood",
    "acrsp.exe": "Assassin's Creed Revelations",
    "ac3sp.exe": "Assassin's Creed III",
    "acu.exe": "Assassin's Creed Unity",
    "acorigins.exe": "Assassin's Creed Origins",
    "acodyssey.exe": "Assassin's Creed Odyssey",
    "acvalhalla.exe": "Assassin's Creed Valhalla",
    "acvalhalla_plus.exe": "Assassin's Creed Valhalla",
    "acmirage.exe": "Assassin's Creed Mirage",
    "acshadows.exe": "Assassin's Creed Shadows",

    # Yaygın PC oyunları
    "witcher3.exe": "The Witcher 3: Wild Hunt",
    "cyberpunk2077.exe": "Cyberpunk 2077",
    "rdr2.exe": "Red Dead Redemption 2",
    "gta5.exe": "Grand Theft Auto V",
    "gta5_be.exe": "Grand Theft Auto V",
    "eldenring.exe": "Elden Ring",
    "nightreign.exe": "Elden Ring Nightreign",
    "sekiro.exe": "Sekiro: Shadows Die Twice",
    "darksoulsiii.exe": "Dark Souls III",
    "armoredcore6.exe": "Armored Core VI: Fires of Rubicon",
    "bg3.exe": "Baldur's Gate 3",
    "bg3_dx11.exe": "Baldur's Gate 3",
    "cs2.exe": "Counter-Strike 2",
    "csgo.exe": "Counter-Strike: Global Offensive",
    "dota2.exe": "Dota 2",
    "valorant-win64-shipping.exe": "VALORANT",
    "valorant.exe": "VALORANT",
    "league of legends.exe": "League of Legends",
    "overwatch.exe": "Overwatch 2",
    "r5apex.exe": "Apex Legends",
    "r5apex_dx12.exe": "Apex Legends",
    "tslgame.exe": "PUBG: Battlegrounds",
    "fortniteclient-win64-shipping.exe": "Fortnite",
    "rocketleague.exe": "Rocket League",
    "rainbowsix.exe": "Tom Clancy's Rainbow Six Siege",
    "rainbowsix_vulkan.exe": "Tom Clancy's Rainbow Six Siege",
    "helldivers2.exe": "HELLDIVERS 2",
    "palworld-win64-shipping.exe": "Palworld",
    "rustclient.exe": "Rust",
    "deadbydaylight-win64-shipping.exe": "Dead by Daylight",
    "genshinimpact.exe": "Genshin Impact",
    "yuanshen.exe": "Genshin Impact",
    "starrail.exe": "Honkai: Star Rail",
    "zenlesszonezero.exe": "Zenless Zone Zero",
    "skyrimse.exe": "The Elder Scrolls V: Skyrim",
    "tesv.exe": "The Elder Scrolls V: Skyrim",
    "fallout4.exe": "Fallout 4",
    "starfield.exe": "Starfield",
    "doomx64.exe": "DOOM",
    "doometernalx64vk.exe": "DOOM Eternal",
    "hogwartslegacy.exe": "Hogwarts Legacy",
    "tlou-i.exe": "The Last of Us Part I",
    "tlou-ii.exe": "The Last of Us Part II",
    "gow.exe": "God of War",
    "gowr.exe": "God of War Ragnarök",
    "spider-man.exe": "Marvel's Spider-Man Remastered",
    "milesmorales.exe": "Marvel's Spider-Man: Miles Morales",
    "spider-man2.exe": "Marvel's Spider-Man 2",
    "ghostoftsushima.exe": "Ghost of Tsushima",
    "horizonzerodawn.exe": "Horizon Zero Dawn",
    "horizonforbiddenwest.exe": "Horizon Forbidden West",
    "forzahorizon5.exe": "Forza Horizon 5",
    "forzahorizon4.exe": "Forza Horizon 4",
    "fc24.exe": "EA SPORTS FC 24",
    "fc25.exe": "EA SPORTS FC 25",
    "fifa23.exe": "FIFA 23",
    "bf2042.exe": "Battlefield 2042",
    "bfv.exe": "Battlefield V",
    "bf1.exe": "Battlefield 1",
    "diablo iv.exe": "Diablo IV",
    "pathofexile.exe": "Path of Exile",
    "pathofexile_x64.exe": "Path of Exile",
    "pathofexilesteam.exe": "Path of Exile",
    "pathofexile_x64steam.exe": "Path of Exile",
    "eurotrucks2.exe": "Euro Truck Simulator 2",
    "amtrucks.exe": "American Truck Simulator",
    "stellaris.exe": "Stellaris",
    "hoi4.exe": "Hearts of Iron IV",
    "eu4.exe": "Europa Universalis IV",
    "ck3.exe": "Crusader Kings III",
    "civilizationvi.exe": "Sid Meier's Civilization VI",
    "civilizationvi_dx12.exe": "Sid Meier's Civilization VI",
    "terraria.exe": "Terraria",
    "stardew valley.exe": "Stardew Valley",
    "hades.exe": "Hades",
    "hades2.exe": "Hades II",
    "hollow_knight.exe": "Hollow Knight",
    "alanwake2.exe": "Alan Wake 2",
    "control_dx12.exe": "Control",
    "control_dx11.exe": "Control",
    "re2.exe": "Resident Evil 2",
    "re3.exe": "Resident Evil 3",
    "re4.exe": "Resident Evil 4",
    "re8.exe": "Resident Evil Village",
    "monsterhunterworld.exe": "Monster Hunter: World",
    "monsterhunterwilds.exe": "Monster Hunter Wilds",
    "b1-win64-shipping.exe": "Black Myth: Wukong",
    "kingdomcome.exe": "Kingdom Come: Deliverance",
}

# steam_appid.txt bulunduğunda manifest dosyası yoksa yedek olarak kullanılan yaygın AppID eşleştirmesi
BILINEN_STEAM_APPID = {
    242050: "Assassin's Creed Black Flag",
    292030: "The Witcher 3: Wild Hunt",
    1091500: "Cyberpunk 2077",
    1174180: "Red Dead Redemption 2",
    271590: "Grand Theft Auto V",
    1245620: "Elden Ring",
    1086940: "Baldur's Gate 3",
    730: "Counter-Strike 2",
    570: "Dota 2",
    220: "Half-Life 2",
    240: "Counter-Strike: Source",
    400: "Portal",
    4000: "Garry's Mod",
    578080: "PUBG: Battlegrounds",
    1172470: "Apex Legends",
    2357570: "Overwatch 2",
    252490: "Rust",
    553850: "HELLDIVERS 2",
    1623730: "Palworld",
    990080: "Hogwarts Legacy",
    1551360: "Forza Horizon 5",
    1716740: "Starfield",
    489830: "The Elder Scrolls V: Skyrim",
    377160: "Fallout 4",
    814380: "Sekiro: Shadows Die Twice",
    374320: "Dark Souls III",
    1593500: "God of War",
    2322010: "God of War Ragnarök",
    2215430: "Ghost of Tsushima",
    2358720: "Black Myth: Wukong",
    227300: "Euro Truck Simulator 2",
    105600: "Terraria",
    413150: "Stardew Valley",
    1145360: "Hades",
    1145350: "Hades II",
}

# Steam ortak yeniden dağıtılabilir paketleri oyun değildir
_STEAM_YOKSAY_APPID = {228980}

# EXE sürüm bilgisinden veya manifestten gelebilecek jenerik motor/sistem ifadeleri
_GECERSIZ_ISIMLER = {
    "application",
    "bootstrap packaged game",
    "bootstrappackagedgame",
    "client",
    "crashhandler",
    "crashreporter",
    "electron",
    "executable",
    "battleye launcher",
    "cryengine",
    "easy anti-cheat",
    "easyanticheat",
    "fmod",
    "godot engine",
    "game",
    "gameapplication",
    "gameclient",
    "gamelauncher",
    "installer",
    "java(tm) platform se binary",
    "javaw",
    "launcher",
    "main",
    "microsoft windows",
    "microsoft windows operating system",
    "microsoft(r) windows(r) operating system",
    "microsoft windows işletim sistemi",
    "windows işletim sistemi",
    "windows gezgini",
    "uygulama",
    "kurulum",
    "nwjs",
    "openjdk platform binary",
    "play",
    "player",
    "python",
    "setup",
    "shipping",
    "start",
    "steamworks common redistributables",
    "testgame",
    "todo: <file description>",
    "todo: <product name>",
    "ue4game",
    "ue5game",
    "uninstaller",
    "unity",
    "unity web player",
    "unityplayer",
    "unknown",
    "unreal engine",
    "unrealcefsubp",
    "unrealgame",
    "windows",
    "windows operating system",
}

_GECERSIZ_DESENLER = (
    re.compile(r"^v?\d+(?:\.\d+)+$", re.IGNORECASE),
    re.compile(r"^unreal\s*engine\b", re.IGNORECASE),
    re.compile(r"^unity\s*(?:player|engine)?$", re.IGNORECASE),
    re.compile(r"^microsoft\b.*\b(?:operating system|işletim sistemi|isletim sistemi)$", re.IGNORECASE),
    re.compile(r"^todo:\s*<.*>$", re.IGNORECASE),
    re.compile(r"^.+-(?:win64|win32)-shipping$", re.IGNORECASE),
)

_SON_EK_TEMIZLE = (
    re.compile(r"\s*\((?:64-bit|32-bit|x64|x86|dx11|dx12|vulkan)\)\s*$", re.IGNORECASE),
    re.compile(r"\s+-\s*(?:win64|win32)?\s*shipping\s*$", re.IGNORECASE),
    re.compile(r"\s+(?:executable|application)\s*$", re.IGNORECASE),
)

_GENEL_UST_DUR_KLASORLERI = {
    "", "games", "gog games", "gog galaxy", "common", "steamapps",
    "program files", "program files (x86)", "windows", "users", "appdata",
    "downloads", "desktop", "temp", "tmp", "local", "roaming", "programdata",
}
_GOG_DUR_KLASORLERI = _GENEL_UST_DUR_KLASORLERI | {"binaries", "bin", "win64", "x64"}

_ACF_KV_RE = re.compile(r'"([^"]+)"\s+"([^"]*)"')
_MAX_MANIFEST_BOYUTU = 128 * 1024
_MAX_DENEME_SAYISI = 2
_TEKRAR_BEKLEME_SN = 30.0


def surec_tam_yolu(pid):
    """PID değerinden çalışan sürecin tam yürütülebilir dosya yolunu döndürür; okunamazsa '' döner."""
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return ""
    if pid_int <= 0:
        return ""

    h = _kernel32.OpenProcess(0x1000, False, pid_int)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        boyut = wintypes.DWORD(1024)
        if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(boyut)):
            return buf.value or ""
    except Exception:
        return ""
    finally:
        try:
            _kernel32.CloseHandle(h)
        except Exception:
            pass
    return ""


def oyun_adi_temizle(aday, kaynak_exe=None, pe_kaynagi=False):
    """
    Aday oyun adını temizler ve doğrular.
    Geçerli, okunabilir bir oyun adıysa temizlenmiş metni; motor/sistem/jenerik metin
    veya ham EXE adıysa None döndürür.
    """
    if not aday or not isinstance(aday, str):
        return None

    metin = aday.replace("\x00", " ").replace("®", "").replace("™", "").replace("©", "")
    metin = re.sub(r"\s+", " ", metin).strip()
    if not metin:
        return None

    # PE sürüm bilgisinde ham .exe dosya adı yazılmışsa gerçek oyun adı değildir
    if metin.lower().endswith(".exe"):
        if pe_kaynagi:
            return None
        metin = metin[:-4].strip()

    for desen in _SON_EK_TEMIZLE:
        yeni = desen.sub("", metin).strip(" -_·|")
        if len(yeni) >= 2:
            metin = yeni

    if len(metin) < 2 or len(metin) > 90:
        return None

    # Dosya yolu veya sistem kütüphanesi görünümündeyse reddet
    if "\\" in metin or "/" in metin or metin.lower().endswith((".dll", ".sys", ".bat", ".cmd")):
        return None

    if not any(ch.isalpha() for ch in metin):
        return None

    kucuk = metin.lower()
    if kucuk in _GECERSIZ_ISIMLER:
        return None

    for desen in _GECERSIZ_DESENLER:
        if desen.match(metin):
            return None

    # PE sürüm bilgisinden gelen metin yalnızca teknik EXE kök adının aynısıysa uydurma isim üretme
    if pe_kaynagi and kaynak_exe:
        exe_kok = os.path.splitext(os.path.basename(str(kaynak_exe).strip()))[0].strip()
        if exe_kok and kucuk == exe_kok.lower():
            if " " not in metin and (
                "_" in metin
                or "-" in metin
                or metin.islower()
                or metin.isupper()
                or any(c.isdigit() for c in metin)
                or any(c.isupper() for c in metin[1:])
            ):
                return None

    return metin


# ================= 2. LAUNCHER MANİFEST ÇÖZÜMLEYİCİLERİ =================
def _dosya_guvenli_oku(yol, maks_boyut=_MAX_MANIFEST_BOYUTU):
    try:
        if not os.path.isfile(yol):
            return None
        if os.path.getsize(yol) > maks_boyut:
            return None
        with open(yol, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except Exception:
        return None


def _steam_acf_coz(icerik):
    if not icerik:
        return None, None, None
    kv = {}
    for anahtar, deger in _ACF_KV_RE.findall(icerik):
        k = anahtar.strip().lower()
        if k in ("appid", "name", "installdir") and k not in kv:
            kv[k] = deger.strip()
    try:
        appid = int(kv["appid"]) if "appid" in kv else None
    except ValueError:
        appid = None
    return appid, kv.get("installdir"), kv.get("name")


def _steamapps_haritasi_yukle(steamapps_dizini, onbellek=None):
    """steamapps dizinindeki appmanifest_*.acf dosyalarını mtime önbellekli olarak okur."""
    try:
        st = os.stat(steamapps_dizini)
        mtime = st.st_mtime_ns
    except Exception:
        return {}, {}

    norm_dizin = os.path.normcase(os.path.abspath(steamapps_dizini))
    if isinstance(onbellek, dict):
        kayitli = onbellek.get(norm_dizin)
        if kayitli and kayitli[0] == mtime:
            return kayitli[1], kayitli[2]

    installdir_haritasi = {}
    appid_haritasi = {}
    try:
        adlar = os.listdir(steamapps_dizini)
    except Exception:
        return {}, {}

    for dosya_adi in adlar[:500]:
        alt = dosya_adi.lower()
        if not (alt.startswith("appmanifest_") and alt.endswith(".acf")):
            continue
        icerik = _dosya_guvenli_oku(os.path.join(steamapps_dizini, dosya_adi))
        appid, installdir, name = _steam_acf_coz(icerik)
        if appid in _STEAM_YOKSAY_APPID:
            continue
        temiz_ad = oyun_adi_temizle(name)
        if not temiz_ad:
            continue
        if installdir:
            installdir_haritasi[installdir.strip().lower()] = temiz_ad
        if appid is not None:
            appid_haritasi[appid] = temiz_ad

    if isinstance(onbellek, dict):
        onbellek[norm_dizin] = (mtime, installdir_haritasi, appid_haritasi)
    return installdir_haritasi, appid_haritasi


def steam_manifestten_coz(exe_yolu, onbellek=None):
    """
    EXE yolu bir Steam kütüphanesi içindeyse (.../steamapps/common/<KurulumKlasörü>/...)
    appmanifest_*.acf dosyasından veya yerel steam_appid.txt kaydından oyun adını döndürür.
    """
    if not exe_yolu or not isinstance(exe_yolu, str):
        return None

    tam = os.path.abspath(exe_yolu)
    parcalar = tam.replace("/", "\\").split("\\")
    alt_parcalar = [p.lower() for p in parcalar]

    steamapps_dizini = None
    for idx in range(len(alt_parcalar) - 2):
        if alt_parcalar[idx] == "steamapps" and alt_parcalar[idx + 1] == "common":
            kurulum_klasoru = parcalar[idx + 2]
            steamapps_dizini = "\\".join(parcalar[: idx + 1])
            install_map, _ = _steamapps_haritasi_yukle(steamapps_dizini, onbellek=onbellek)
            bulunan = install_map.get(kurulum_klasoru.strip().lower())
            if bulunan:
                return bulunan
            break

    # steam_appid.txt kontrolü (oyun klasörü ve en fazla 3 üst klasör)
    mevcut_dizin = os.path.dirname(tam)
    for _ in range(4):
        if not mevcut_dizin:
            break
        if os.path.dirname(mevcut_dizin) == mevcut_dizin:
            break
        baz = os.path.basename(mevcut_dizin).strip().lower()
        if baz in _GENEL_UST_DUR_KLASORLERI:
            break
        appid_yolu = os.path.join(mevcut_dizin, "steam_appid.txt")
        icerik = _dosya_guvenli_oku(appid_yolu, maks_boyut=1024)
        if icerik:
            m = re.search(r"\b(\d{2,10})\b", icerik)
            if m:
                appid = int(m.group(1))
                if appid not in _STEAM_YOKSAY_APPID:
                    if steamapps_dizini:
                        _, appid_map = _steamapps_haritasi_yukle(steamapps_dizini, onbellek=onbellek)
                        if appid in appid_map:
                            return appid_map[appid]
                    if appid in BILINEN_STEAM_APPID:
                        return BILINEN_STEAM_APPID[appid]
                break
        ust = os.path.dirname(mevcut_dizin)
        if ust == mevcut_dizin:
            break
        mevcut_dizin = ust

    return None


def _varsayilan_epic_manifest_dizini():
    prog_data = os.environ.get("ProgramData", r"C:\ProgramData")
    return os.path.join(prog_data, "Epic", "EpicGamesLauncher", "Data", "Manifests")


def epic_manifestten_coz(exe_yolu, manifest_dizini=None, onbellek=None):
    """Epic Games Launcher yerel *.item manifest dosyalarından DisplayName bilgisini çözer."""
    if not exe_yolu or not isinstance(exe_yolu, str):
        return None

    dizin = manifest_dizini or _varsayilan_epic_manifest_dizini()
    try:
        if not os.path.isdir(dizin):
            return None
        mtime = os.stat(dizin).st_mtime_ns
    except Exception:
        return None

    norm_dizin = os.path.normcase(os.path.abspath(dizin))
    kayitlar = None
    if isinstance(onbellek, dict):
        onbellek_degeri = onbellek.get(norm_dizin)
        if onbellek_degeri and onbellek_degeri[0] == mtime:
            kayitlar = onbellek_degeri[1]

    if kayitlar is None:
        kayitlar = []
        try:
            dosyalar = os.listdir(dizin)
        except Exception:
            return None

        for ad in dosyalar[:400]:
            if not ad.lower().endswith(".item"):
                continue
            icerik = _dosya_guvenli_oku(os.path.join(dizin, ad))
            if not icerik:
                continue
            try:
                veri = json.loads(icerik)
            except Exception:
                continue
            if not isinstance(veri, dict):
                continue
            kurulum = veri.get("InstallLocation")
            gorunen = oyun_adi_temizle(veri.get("DisplayName"))
            if not kurulum or not isinstance(kurulum, str) or not gorunen:
                continue
            tam_kurulum = os.path.normcase(os.path.abspath(kurulum))
            if os.path.dirname(tam_kurulum) == tam_kurulum:
                continue
            norm_kurulum = tam_kurulum.rstrip("\\/")
            if not norm_kurulum or os.path.basename(norm_kurulum).strip().lower() in _GENEL_UST_DUR_KLASORLERI:
                continue
            launch_exe = str(veri.get("LaunchExecutable") or "").strip().replace("/", "\\").lower()
            ana_oyun = bool(
                not veri.get("MainGameAppName")
                or veri.get("MainGameAppName") == veri.get("AppName")
            )
            kayitlar.append((norm_kurulum, launch_exe, ana_oyun, gorunen))

        if isinstance(onbellek, dict):
            onbellek[norm_dizin] = (mtime, kayitlar)

    norm_exe = os.path.normcase(os.path.abspath(exe_yolu))
    exe_baz = os.path.basename(norm_exe)
    en_iyi = None
    en_iyi_puan = -1

    for norm_kurulum, launch_exe, ana_oyun, gorunen in kayitlar:
        if norm_exe == norm_kurulum or norm_exe.startswith(norm_kurulum + os.sep):
            puan = len(norm_kurulum)
            if launch_exe and (norm_exe.endswith("\\" + launch_exe) or os.path.basename(launch_exe) == exe_baz):
                puan += 10000
            if ana_oyun:
                puan += 1000
            if puan > en_iyi_puan:
                en_iyi_puan = puan
                en_iyi = gorunen

    return en_iyi


def gog_manifestten_coz(exe_yolu):
    """GOG oyun dizinindeki goggame-*.info JSON dosyasından oyun adını çözer."""
    if not exe_yolu or not isinstance(exe_yolu, str):
        return None

    mevcut_dizin = os.path.dirname(os.path.abspath(exe_yolu))
    for _ in range(4):
        if not mevcut_dizin or not os.path.isdir(mevcut_dizin):
            break
        if os.path.dirname(mevcut_dizin) == mevcut_dizin:
            break
        baz_kontrol = os.path.basename(mevcut_dizin).strip().lower()
        if baz_kontrol in _GENEL_UST_DUR_KLASORLERI:
            break
        try:
            adlar = os.listdir(mevcut_dizin)
        except Exception:
            adlar = []

        for ad in adlar[:200]:
            alt = ad.lower()
            if alt.startswith("goggame-") and alt.endswith(".info"):
                icerik = _dosya_guvenli_oku(os.path.join(mevcut_dizin, ad))
                if not icerik:
                    continue
                try:
                    veri = json.loads(icerik)
                except Exception:
                    continue
                if isinstance(veri, dict):
                    temiz = oyun_adi_temizle(veri.get("name") or veri.get("gameName"))
                    if temiz:
                        return temiz

        ust = os.path.dirname(mevcut_dizin)
        if ust == mevcut_dizin:
            break
        mevcut_dizin = ust

    return None


# ================= 3. WINDOWS EXE SÜRÜM KAYNAĞI (VERSIONINFO) =================
def exe_urun_bilgisi_oku(exe_yolu):
    """
    Windows version.dll aracılığıyla EXE dosyasının (ProductName, FileDescription)
    alanlarını okur. Okunamazsa ('', '') döndürür.
    """
    if _version is None or not exe_yolu or not isinstance(exe_yolu, str):
        return "", ""
    if not os.path.isfile(exe_yolu):
        return "", ""

    try:
        sifir = wintypes.DWORD(0)
        boyut = int(_version.GetFileVersionInfoSizeW(exe_yolu, ctypes.byref(sifir)) or 0)
        if boyut <= 0 or boyut > 4 * 1024 * 1024:
            return "", ""

        tampon = ctypes.create_string_buffer(boyut)
        if not _version.GetFileVersionInfoW(exe_yolu, 0, boyut, tampon):
            return "", ""

        tampon_bas = ctypes.addressof(tampon)
        tampon_son = tampon_bas + boyut

        ceviriler = []
        ptr = ctypes.c_void_p()
        uzunluk = wintypes.UINT(0)
        if _version.VerQueryValueW(tampon, r"\VarFileInfo\Translation", ctypes.byref(ptr), ctypes.byref(uzunluk)):
            adet = min(int(uzunluk.value) // 4, 8)
            if ptr.value and adet > 0 and tampon_bas <= ptr.value <= tampon_son - adet * 4:
                ham = ctypes.string_at(ptr.value, adet * 4)
                for i in range(adet):
                    dil_kodu = int.from_bytes(ham[i * 4 : i * 4 + 2], "little")
                    kod_sayfasi = int.from_bytes(ham[i * 4 + 2 : i * 4 + 4], "little")
                    kod = f"{dil_kodu:04x}{kod_sayfasi:04x}"
                    if kod not in ceviriler:
                        ceviriler.append(kod)

        for yedek_kod in ("040904b0", "040904e4", "041f04b0", "000004b0", "040004b0"):
            if yedek_kod not in ceviriler:
                ceviriler.append(yedek_kod)

        def _alan_sorgula(alan_adi):
            for kod in ceviriler:
                alt_blok = f"\\StringFileInfo\\{kod}\\{alan_adi}"
                deger_ptr = ctypes.c_void_p()
                deger_uz = wintypes.UINT(0)
                if _version.VerQueryValueW(tampon, alt_blok, ctypes.byref(deger_ptr), ctypes.byref(deger_uz)):
                    if deger_ptr.value and deger_uz.value > 0 and tampon_bas <= deger_ptr.value < tampon_son:
                        maks_wchar = min(int(deger_uz.value), (tampon_son - deger_ptr.value) // 2)
                        if maks_wchar <= 0:
                            continue
                        metin = ctypes.wstring_at(deger_ptr.value, maks_wchar).split("\x00", 1)[0]
                        if metin and metin.strip():
                            return metin.strip()
            return ""

        return _alan_sorgula("ProductName"), _alan_sorgula("FileDescription")
    except Exception:
        return "", ""


def exe_urun_bilgisinden_coz(exe_yolu, kaynak_exe=None, surum_okuyucu=None):
    """EXE dosyasının ProductName ve FileDescription alanlarından doğrulanmış oyun adını döndürür."""
    if exe_yolu and isinstance(exe_yolu, str):
        win_kok = os.path.normcase(os.path.abspath(os.environ.get("SystemRoot", r"C:\Windows"))).rstrip("\\/")
        norm_yol = os.path.normcase(os.path.abspath(exe_yolu))
        if win_kok and (norm_yol == win_kok or norm_yol.startswith(win_kok + os.sep)):
            return None
    okuyucu = surum_okuyucu or exe_urun_bilgisi_oku
    urun_adi, dosya_aciklamasi = okuyucu(exe_yolu)
    exe_referans = kaynak_exe or os.path.basename(exe_yolu or "")

    for aday in (urun_adi, dosya_aciklamasi):
        temiz = oyun_adi_temizle(aday, kaynak_exe=exe_referans, pe_kaynagi=True)
        if temiz:
            return temiz
    return None


# ================= 4. ÖNCELİKLİ İSİM ÇÖZÜMLEME VE OTURUM ÖNBELLEĞİ =================
def oyun_adi_detayli_coz(
    exe_adi,
    pid=None,
    exe_yolu=None,
    kullanici_eslestirmeleri=None,
    epic_manifest_dizini=None,
    pid_yol_cozucu=None,
    surum_okuyucu=None,
    steam_onbellek=None,
    epic_onbellek=None,
):
    """
    Verilen oyun süreci için (oyun_adi_veya_None, kaynak_etiketi, yol_incelendi_mi) döndürür.
    Öncelik sırası:
      1. Kullanıcı tanımlı / yerleşik yerel EXE eşleştirme tablosu
      2. Launcher manifesti / kurulum metadata bilgisi (Steam -> Epic Games -> GOG)
      3. Windows EXE ürün bilgileri (ProductName -> FileDescription)
      4. Bulunamazsa (None, "bulunamadi", yol_incelendi_mi)
    """
    exe_norm = os.path.basename(str(exe_adi or "").strip()).lower()
    if not exe_norm:
        return None, "bulunamadi", True

    # 1. Güvenilir yerel oyun adı eşleştirmesi
    if isinstance(kullanici_eslestirmeleri, dict):
        for k, v in kullanici_eslestirmeleri.items():
            k_norm = os.path.basename(str(k or "").strip()).lower()
            if k_norm and (k_norm == exe_norm or f"{k_norm}.exe" == exe_norm):
                temiz_kullanici = oyun_adi_temizle(v)
                if temiz_kullanici:
                    return temiz_kullanici, "kullanici_tablosu", True

    yerlesik = BILINEN_OYUN_ADLARI.get(exe_norm)
    if yerlesik:
        return yerlesik, "yerel_tablo", True

    # Tam yürütülebilir dosya yolunu yalnızca gerektiğinde çöz
    tam_yol = exe_yolu
    if not tam_yol and pid:
        cozucu = pid_yol_cozucu or surec_tam_yolu
        tam_yol = cozucu(pid)

    if not tam_yol:
        yol_kesin_yok = not bool(pid and isinstance(pid, int) and pid > 0)
        return None, "bulunamadi", yol_kesin_yok

    # 2. Launcher manifestleri ve kurulum metadata bilgileri
    steam_adi = steam_manifestten_coz(tam_yol, onbellek=steam_onbellek)
    if steam_adi:
        return steam_adi, "steam_manifest", True

    epic_adi = epic_manifestten_coz(tam_yol, manifest_dizini=epic_manifest_dizini, onbellek=epic_onbellek)
    if epic_adi:
        return epic_adi, "epic_manifest", True

    gog_adi = gog_manifestten_coz(tam_yol)
    if gog_adi:
        return gog_adi, "gog_manifest", True

    # 3. EXE ürün bilgileri (ProductName / FileDescription)
    pe_adi = exe_urun_bilgisinden_coz(tam_yol, kaynak_exe=exe_norm, surum_okuyucu=surum_okuyucu)
    if pe_adi:
        return pe_adi, "exe_urun_bilgisi", True

    # 4/5. Güvenli geri dönüş: Ham EXE adı veya tahmin edilen isim döndürülmez
    return None, "bulunamadi", True


def oyun_adi_coz(
    exe_adi,
    pid=None,
    exe_yolu=None,
    kullanici_eslestirmeleri=None,
    epic_manifest_dizini=None,
    pid_yol_cozucu=None,
    surum_okuyucu=None,
):
    """Tek çağrılık yardımcı: çözümlenen oyun adını (str) veya çözülemezse None döndürür."""
    ad, _, _ = oyun_adi_detayli_coz(
        exe_adi=exe_adi,
        pid=pid,
        exe_yolu=exe_yolu,
        kullanici_eslestirmeleri=kullanici_eslestirmeleri,
        epic_manifest_dizini=epic_manifest_dizini,
        pid_yol_cozucu=pid_yol_cozucu,
        surum_okuyucu=surum_okuyucu,
    )
    return ad


class OyunAdiCozucu:
    """
    Aktif oyun oturumu boyunca (pid, exe) bazlı önbellekleme yapan performanslı çözümleyici.
    - Yeni bir oyun oturumu başladığında önceki oyunun önbelleğini anında temizler.
    - Aynı PID ve EXE devam ettiği sürece her 3 saniyede tekrar disk/manifest/PE taraması yapmaz.
    - İlk denemede süreç tam yolu geçici olarak okunamadıysa en fazla 1 kontrollü tekrar deneme yapar.
    """

    def __init__(self, epic_manifest_dizini=None, pid_yol_cozucu=None, surum_okuyucu=None):
        self.epic_manifest_dizini = epic_manifest_dizini
        self.pid_yol_cozucu = pid_yol_cozucu
        self.surum_okuyucu = surum_okuyucu
        self._kilit = threading.RLock()
        self._steam_onbellek = {}
        self._epic_onbellek = {}
        self._aktif_anahtar = None
        self._aktif_kayit = None

    @property
    def aktif_anahtar(self):
        with self._kilit:
            return self._aktif_anahtar

    def oturum_temizle(self):
        """Oyun kapandığında aktif oturuma ait geçici isim önbelleğini temizler."""
        with self._kilit:
            self._aktif_anahtar = None
            self._aktif_kayit = None

    def oturum_coz(self, pid, exe_adi, kullanici_eslestirmeleri=None, exe_yolu=None, simdi=None):
        """
        Aktif (pid, exe_adi) oturumu için oyun adını döndürür (veya çözülemezse None).
        Aynı oturumda önbellekten çalışır; yeni oturumda eski adı sıfırlayıp bir kez çözer.
        """
        exe_norm = os.path.basename(str(exe_adi or "").strip()).lower()
        if not exe_norm:
            self.oturum_temizle()
            return None

        anahtar = (pid, exe_norm)
        zaman = time.monotonic() if simdi is None else float(simdi)

        with self._kilit:
            if self._aktif_anahtar != anahtar:
                self._aktif_anahtar = anahtar
                self._aktif_kayit = None

            kayit = self._aktif_kayit
            if kayit is not None:
                if kayit["ad"] is not None:
                    return kayit["ad"]
                if (
                    kayit["kalici"]
                    or kayit["deneme"] >= _MAX_DENEME_SAYISI
                    or (zaman - kayit["son_deneme"]) < _TEKRAR_BEKLEME_SN
                ):
                    return None

            onceki_deneme = kayit["deneme"] if kayit else 0
            ad, kaynak, kalici = oyun_adi_detayli_coz(
                exe_adi=exe_norm,
                pid=pid,
                exe_yolu=exe_yolu,
                kullanici_eslestirmeleri=kullanici_eslestirmeleri,
                epic_manifest_dizini=self.epic_manifest_dizini,
                pid_yol_cozucu=self.pid_yol_cozucu,
                surum_okuyucu=self.surum_okuyucu,
                steam_onbellek=self._steam_onbellek,
                epic_onbellek=self._epic_onbellek,
            )
            deneme = onceki_deneme + 1
            self._aktif_kayit = {
                "ad": ad,
                "kaynak": kaynak,
                "deneme": deneme,
                "son_deneme": zaman,
                "kalici": bool(kalici or ad is not None or deneme >= _MAX_DENEME_SAYISI),
            }
            return ad
