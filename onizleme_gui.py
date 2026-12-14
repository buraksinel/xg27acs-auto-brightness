"""
XG27ACS Akıllı Parlaklık — Tkinter Önizleme ve Geliştirici Kontrol Paneli
Bu modül dinamik simülasyonları, 22 ikon stilinin önizlemesini ve geliştirici
araçlarını barındıran modern koyu temalı Tkinter arayüzünü yönetir.
"""

import os
import sys
import threading
import logging


def kayit(anahtar, mesaj, **kwargs):
    """Test ve çalışma zamanında xg27acs_servis.kayit fonksiyonuna dinamik köprü sağlar."""
    for mod_ad in ("xg27acs_servis", "xg27acs_servis_test", "xg27acs_tek_ornek_test"):
        m = sys.modules.get(mod_ad)
        if m and hasattr(m, "kayit"):
            return m.kayit(anahtar, mesaj, **kwargs)
    logging.warning(f"[{anahtar}] {mesaj}")

try:
    import tkinter as tk
    from tkinter import ttk
    from PIL import Image, ImageTk
except Exception:
    pass


class OnizlemeGuiMixin:
    """
    ParlaklikOtomasyonu sınıfına Tkinter önizleme penceresi ve geliştirici
    arayüzü yeteneklerini sağlayan mixin sınıfı.
    """
    def menu_ikon_onizleme_ac(self, icon=None, item=None):
        """Geliştirici menüsünden 'İkon Önizleme ve Test...' seçildiğinde pencereyi ayrı thread'de açar."""
        threading.Thread(target=self.ikon_onizleme_penceresi_ac, daemon=True).start()

    def ikon_onizleme_penceresi_ac(self):
        """İkon önizleme, boyut karşılaştırması ve canlı simülasyon kontrol panelini açar."""
        with self._onizleme_kilit:
            if self._onizleme_penceresi is not None:
                try:
                    if self._onizleme_penceresi.winfo_exists():
                        self._onizleme_penceresi.deiconify()
                        self._onizleme_penceresi.lift()
                        self._onizleme_penceresi.focus_force()
                        return
                except Exception:
                    self._onizleme_penceresi = None

        try:
            import tkinter as tk
            from tkinter import ttk
            from PIL import ImageTk
        except Exception as e:
            kayit("onizleme_penceresi", f"Tkinter yüklenemedi: {e}", hata=True)
            return

        self._onizleme_kapat_event.clear()

        try:
            root = tk.Tk()
        except Exception as e:
            kayit("onizleme_penceresi", f"Pencere oluşturulamadı: {e}", hata=True)
            return

        with self._onizleme_kilit:
            self._onizleme_penceresi = root

        root.title(self.t("panel_baslik"))
        root.geometry("1060x820")
        root.minsize(980, 720)
        root.configure(bg="#0B132B")

        try:
            root.eval('tk::PlaceWindow . center')
        except Exception:
            pass

        BG_ANA = "#0B132B"
        BG_KART = "#1C2541"
        BG_GIRIS = "#243254"
        BG_BUTON = "#2D3E66"
        BG_BUTON_AKTIF = "#3A5080"
        BORDER = "#3A506B"
        TXT_BEYAZ = "#F8FAFC"
        TXT_GRI = "#94A3B8"
        CYAN = "#00B0D4"
        YESIL = "#10B981"
        AMBER = "#F59E0B"
        KIRMIZI = "#EF4444"

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure("TNotebook", background=BG_ANA, borderwidth=0)
        style.configure("TNotebook.Tab", background=BG_KART, foreground=TXT_GRI, padding=[16, 8], font=("Segoe UI", 11, "bold"))
        style.map("TNotebook.Tab", background=[("selected", BG_BUTON)], foreground=[("selected", TXT_BEYAZ)])
        style.configure("TFrame", background=BG_ANA)
        style.configure("Card.TFrame", background=BG_KART, relief="solid", borderwidth=1)

        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True, padx=12, pady=12)

        sekme_ikon = tk.Frame(notebook, bg=BG_ANA)
        sekme_dev = tk.Frame(notebook, bg=BG_ANA)
        notebook.add(sekme_ikon, text=self.t("panel_sekme_ikon"))
        notebook.add(sekme_dev, text=self.t("panel_sekme_dev"))

        secili_hava = tk.StringVar(value=self.mevcut_ikon_tipi or "gunduz_acik")
        secili_rozet = tk.StringVar(value=self.mevcut_durum_rozeti or "otomatik")
        _resim_referanslari = {}

        # ----------------- SEKME 1: İKON ÖNİZLEME -----------------
        pnl_ust = tk.Frame(sekme_ikon, bg=BG_KART, highlightbackground=BORDER, highlightthickness=1)
        pnl_ust.pack(fill="x", padx=10, pady=(10, 6))

        tk.Label(
            pnl_ust, text=self.t("panel_ust_baslik"),
            font=("Segoe UI", 13, "bold"), fg=TXT_BEYAZ, bg=BG_KART
        ).pack(anchor="w", padx=14, pady=(10, 2))
        tk.Label(
            pnl_ust, text=self.t("panel_ust_aciklama"),
            font=("Segoe UI", 9), fg=TXT_GRI, bg=BG_KART
        ).pack(anchor="w", padx=14, pady=(0, 10))

        # A) Temel Hava Durumu İkonları
        pnl_hava = tk.Frame(sekme_ikon, bg=BG_KART, highlightbackground=BORDER, highlightthickness=1)
        pnl_hava.pack(fill="x", padx=10, pady=6)

        tk.Label(
            pnl_hava, text=self.t("panel_hava_baslik"),
            font=("Segoe UI", 10, "bold"), fg=CYAN, bg=BG_KART
        ).pack(anchor="w", padx=12, pady=(8, 4))

        izgara_hava = tk.Frame(pnl_hava, bg=BG_KART)
        izgara_hava.pack(fill="x", padx=10, pady=(0, 8))

        hava_etiketleri = [
            ("gun_dogumu", self.t("panel_hava_gun_dogumu")),
            ("gunduz_acik", self.t("panel_hava_gunduz_acik")),
            ("peak_gunes", self.t("panel_hava_peak_gunes")),
            ("gun_batimi", self.t("panel_hava_gun_batimi")),
            ("gece_acik", self.t("panel_hava_gece_acik")),
            ("derin_gece", self.t("panel_hava_derin_gece")),
            ("parcali_bulutlu_gunduz", self.t("panel_hava_parcali_bulutlu_gunduz")),
            ("parcali_bulutlu_gece", self.t("panel_hava_parcali_bulutlu_gece")),
            ("gun_batimi_parcali_bulutlu", self.t("panel_hava_gun_batimi_parcali_bulutlu")),
            ("bulutlu", self.t("panel_hava_bulutlu")),
            ("sisli", self.t("panel_hava_sisli")),
            ("yagmurlu", self.t("panel_hava_yagmurlu")),
            ("gun_batimi_yagmurlu", self.t("panel_hava_gun_batimi_yagmurlu")),
            ("gece_yagmurlu", self.t("panel_hava_gece_yagmurlu")),
            ("karli", self.t("panel_hava_karli")),
            ("gun_batimi_karli", self.t("panel_hava_gun_batimi_karli")),
            ("gece_karli", self.t("panel_hava_gece_karli")),
            ("firtina", self.t("panel_hava_firtina")),
            ("gun_batimi_firtina", self.t("panel_hava_gun_batimi_firtina")),
            ("gece_firtina", self.t("panel_hava_gece_firtina")),
            ("cevrimdisi", self.t("panel_hava_cevrimdisi")),
            ("sabah", self.t("panel_hava_sabah")),
        ]

        def _hava_butonu_tikla(kod):
            secili_hava.set(kod)
            _guncelle_onizleme()

        for idx, (h_kod, h_ad) in enumerate(hava_etiketleri):
            c = tk.Frame(izgara_hava, bg=BG_GIRIS, highlightbackground=BORDER, highlightthickness=1)
            c.grid(row=idx // 6, column=idx % 6, padx=4, pady=3, sticky="nsew")
            izgara_hava.grid_columnconfigure(idx % 6, weight=1)

            try:
                im = self.temel_hava_ikonu_olustur(h_kod, boyut=34)
                tk_im = ImageTk.PhotoImage(im, master=root)
                _resim_referanslari[f"h_{h_kod}"] = tk_im
                btn = tk.Button(
                    c, image=tk_im, text=f" {h_ad}\n({h_kod})", compound="top",
                    command=lambda k=h_kod: _hava_butonu_tikla(k),
                    bg=BG_GIRIS, fg=TXT_BEYAZ, activebackground=BG_BUTON_AKTIF, activeforeground=TXT_BEYAZ,
                    relief="flat", font=("Segoe UI", 8), cursor="hand2"
                )
                btn.pack(fill="both", expand=True, padx=2, pady=2)
            except Exception:
                btn = tk.Button(c, text=h_kod, command=lambda k=h_kod: _hava_butonu_tikla(k), bg=BG_GIRIS, fg=TXT_BEYAZ)
                btn.pack(fill="both", expand=True)

        # B) Durum Rozetleri
        pnl_rozet = tk.Frame(sekme_ikon, bg=BG_KART, highlightbackground=BORDER, highlightthickness=1)
        pnl_rozet.pack(fill="x", padx=10, pady=6)

        tk.Label(
            pnl_rozet, text=self.t("panel_rozet_baslik"),
            font=("Segoe UI", 10, "bold"), fg=YESIL, bg=BG_KART
        ).pack(anchor="w", padx=12, pady=(8, 4))

        izgara_rozet = tk.Frame(pnl_rozet, bg=BG_KART)
        izgara_rozet.pack(fill="x", padx=10, pady=(0, 8))

        rozet_tanimlari = [
            ("otomatik", self.t("panel_rozet_otomatik_ad"), self.t("panel_rozet_otomatik_aciklama"), TXT_GRI),
            ("manuel_ayar", self.t("panel_rozet_manuel_ayar_ad"), self.t("panel_rozet_manuel_ayar_aciklama"), CYAN),
            ("manuel_profil", self.t("panel_rozet_manuel_profil_ad"), self.t("panel_rozet_manuel_profil_aciklama"), YESIL),
            ("duraklatildi", self.t("panel_rozet_duraklatildi_ad"), self.t("panel_rozet_duraklatildi_aciklama"), AMBER),
            ("cevrimdisi", self.t("panel_rozet_cevrimdisi_ad"), self.t("panel_rozet_cevrimdisi_aciklama"), TXT_GRI),
            ("hata", self.t("panel_rozet_hata_ad"), self.t("panel_rozet_hata_aciklama"), KIRMIZI),
            ("oyun_bonusu", self.t("panel_rozet_oyun_bonusu_ad"), self.t("panel_rozet_oyun_bonusu_aciklama"), "#8B5CF6"),
            ("ders_bonusu", self.t("panel_rozet_ders_bonusu_ad"), self.t("panel_rozet_ders_bonusu_aciklama"), "#0EA5E9"),
        ]

        def _rozet_butonu_tikla(kod):
            secili_rozet.set(kod)
            _guncelle_onizleme()

        for idx, (r_kod, r_ad, r_aciklama, r_renk) in enumerate(rozet_tanimlari):
            c = tk.Frame(izgara_rozet, bg=BG_GIRIS, highlightbackground=BORDER, highlightthickness=1)
            c.grid(row=0, column=idx, padx=4, pady=3, sticky="nsew")
            izgara_rozet.grid_columnconfigure(idx, weight=1)

            try:
                im = self.ikon_olustur("parcali_bulutlu_gunduz", r_kod, boyut=34)
                tk_im = ImageTk.PhotoImage(im, master=root)
                _resim_referanslari[f"r_{r_kod}"] = tk_im
                btn = tk.Button(
                    c, image=tk_im, text=f" {r_ad}\n{r_aciklama}", compound="top",
                    command=lambda k=r_kod: _rozet_butonu_tikla(k),
                    bg=BG_GIRIS, fg=r_renk, activebackground=BG_BUTON_AKTIF, activeforeground=r_renk,
                    relief="flat", font=("Segoe UI", 8, "bold"), cursor="hand2"
                )
                btn.pack(fill="both", expand=True, padx=2, pady=2)
            except Exception:
                btn = tk.Button(c, text=r_ad, command=lambda k=r_kod: _rozet_butonu_tikla(k), bg=BG_GIRIS, fg=r_renk)
                btn.pack(fill="both", expand=True)

        # C) Kombinasyon Seçimi & Detay Bilgisi & Master Önizleme
        pnl_detay = tk.Frame(sekme_ikon, bg=BG_KART, highlightbackground=BORDER, highlightthickness=1)
        pnl_detay.pack(fill="x", padx=10, pady=6)

        col_sol = tk.Frame(pnl_detay, bg=BG_KART)
        col_sol.pack(side="left", fill="both", expand=True, padx=14, pady=10)

        tk.Label(col_sol, text=self.t("panel_lbl_hava_kodu"), font=("Segoe UI", 9, "bold"), fg=TXT_BEYAZ, bg=BG_KART).pack(anchor="w")
        cb_hava = ttk.Combobox(col_sol, textvariable=secili_hava, values=[h[0] for h in hava_etiketleri], state="readonly", width=24)
        cb_hava.pack(anchor="w", pady=(2, 6))
        cb_hava.bind("<<ComboboxSelected>>", lambda e: _guncelle_onizleme())

        tk.Label(col_sol, text=self.t("panel_lbl_durum_rozeti"), font=("Segoe UI", 9, "bold"), fg=TXT_BEYAZ, bg=BG_KART).pack(anchor="w")
        cb_rozet = ttk.Combobox(col_sol, textvariable=secili_rozet, values=[r[0] for r in rozet_tanimlari], state="readonly", width=24)
        cb_rozet.pack(anchor="w", pady=(2, 8))
        cb_rozet.bind("<<ComboboxSelected>>", lambda e: _guncelle_onizleme())

        lbl_bilgi_anahtar = tk.Label(col_sol, text=self.t("panel_lbl_anahtar", anahtar="-"), font=("Consolas", 9, "bold"), fg=CYAN, bg=BG_KART, anchor="w", justify="left")
        lbl_bilgi_anahtar.pack(anchor="w", pady=1)

        lbl_bilgi_ico = tk.Label(col_sol, text=self.t("panel_lbl_ico", ico="-", durum="-"), font=("Segoe UI", 8), fg=TXT_GRI, bg=BG_KART, anchor="w", justify="left")
        lbl_bilgi_ico.pack(anchor="w", pady=1)

        lbl_bilgi_png = tk.Label(col_sol, text=self.t("panel_lbl_png", h="-", r="-"), font=("Segoe UI", 8), fg=TXT_GRI, bg=BG_KART, anchor="w", justify="left")
        lbl_bilgi_png.pack(anchor="w", pady=1)

        tk.Label(
            col_sol, text=self.t("panel_lbl_kisayol_salt_okunur"),
            font=("Segoe UI", 8, "italic"), fg=TXT_GRI, bg=BG_KART, justify="left"
        ).pack(anchor="w", pady=(6, 0))

        # Orta Kolon: 256x256 Master Önizleme
        col_orta = tk.Frame(pnl_detay, bg=BG_KART)
        col_orta.pack(side="left", padx=20, pady=10)

        tk.Label(col_orta, text=self.t("panel_lbl_master_onizleme"), font=("Segoe UI", 10, "bold"), fg=TXT_BEYAZ, bg=BG_KART).pack(pady=(0, 4))
        f_master = tk.Frame(col_orta, bg="#000000", highlightbackground=BORDER, highlightthickness=1, width=152, height=152)
        f_master.pack_propagate(False)
        f_master.pack()
        lbl_master_img = tk.Label(f_master, bg="#000000")
        lbl_master_img.pack(expand=True)

        # Sağ Kolon: Boyut Karşılaştırmaları (48, 32, 24, 16)
        col_sag = tk.Frame(pnl_detay, bg=BG_KART)
        col_sag.pack(side="left", fill="both", expand=True, padx=14, pady=10)

        tk.Label(col_sag, text=self.t("panel_lbl_coklu_boyut"), font=("Segoe UI", 10, "bold"), fg=TXT_BEYAZ, bg=BG_KART).pack(anchor="w", pady=(0, 4))

        f_boyutlar = tk.Frame(col_sag, bg=BG_KART)
        f_boyutlar.pack(anchor="w", pady=2)

        lbl_48 = tk.Label(f_boyutlar, bg="#000000", width=6, height=3)
        lbl_48.grid(row=0, column=0, padx=6)
        tk.Label(f_boyutlar, text=self.t("panel_boyut_48"), font=("Segoe UI", 8), fg=TXT_GRI, bg=BG_KART).grid(row=1, column=0)

        lbl_32 = tk.Label(f_boyutlar, bg="#000000", width=4, height=2)
        lbl_32.grid(row=0, column=1, padx=6)
        tk.Label(f_boyutlar, text=self.t("panel_boyut_32"), font=("Segoe UI", 8), fg=TXT_GRI, bg=BG_KART).grid(row=1, column=1)

        lbl_24 = tk.Label(f_boyutlar, bg="#000000", width=3, height=2)
        lbl_24.grid(row=0, column=2, padx=6)
        tk.Label(f_boyutlar, text=self.t("panel_boyut_24"), font=("Segoe UI", 8), fg=TXT_GRI, bg=BG_KART).grid(row=1, column=2)

        lbl_16 = tk.Label(f_boyutlar, bg="#000000", width=2, height=1)
        lbl_16.grid(row=0, column=3, padx=6)
        tk.Label(f_boyutlar, text=self.t("panel_boyut_16"), font=("Segoe UI", 8), fg=TXT_GRI, bg=BG_KART).grid(row=1, column=3)

        tk.Label(col_sag, text=self.t("panel_lbl_piksel_buyutme"), font=("Segoe UI", 9, "bold"), fg=TXT_BEYAZ, bg=BG_KART).pack(anchor="w", pady=(10, 2))

        f_zoom = tk.Frame(col_sag, bg=BG_KART)
        f_zoom.pack(anchor="w")

        lbl_zoom32 = tk.Label(f_zoom, bg="#000000")
        lbl_zoom32.grid(row=0, column=0, padx=6)
        tk.Label(f_zoom, text=self.t("panel_zoom_32"), font=("Segoe UI", 8), fg=TXT_GRI, bg=BG_KART).grid(row=1, column=0)

        lbl_zoom16 = tk.Label(f_zoom, bg="#000000")
        lbl_zoom16.grid(row=0, column=1, padx=6)
        tk.Label(f_zoom, text=self.t("panel_zoom_16"), font=("Segoe UI", 8), fg=TXT_GRI, bg=BG_KART).grid(row=1, column=1)

        # E) Canlı Kontroller ve Durum Çubuğu
        pnl_alt = tk.Frame(sekme_ikon, bg=BG_KART, highlightbackground=BORDER, highlightthickness=1)
        pnl_alt.pack(fill="x", padx=10, pady=(4, 10))

        lbl_durum_seridi = tk.Label(
            pnl_alt, text=self.t("panel_tepsi_durumu_gercek"),
            font=("Segoe UI", 10, "bold"), fg=YESIL, bg=BG_KART
        )
        lbl_durum_seridi.pack(anchor="w", padx=14, pady=(8, 4))

        f_butonlar = tk.Frame(pnl_alt, bg=BG_KART)
        f_butonlar.pack(fill="x", padx=10, pady=(2, 8))

        def _guncelle_onizleme():
            h = secili_hava.get()
            r = secili_rozet.get()
            anahtar = f"{h}__{r}"
            lbl_bilgi_anahtar.config(text=self.t("panel_lbl_anahtar", anahtar=anahtar))

            ico_ad = f"{anahtar}.ico"
            ico_yol = os.path.join(self.ikon_klasoru, "ico", ico_ad)
            ico_var = os.path.isfile(ico_yol)
            ico_durum_metni = self.t("panel_mevcut") if ico_var else self.t("panel_yok")
            lbl_bilgi_ico.config(text=self.t("panel_lbl_ico", ico=ico_ad, durum=ico_durum_metni), fg=YESIL if ico_var else KIRMIZI)
            lbl_bilgi_png.config(text=self.t("panel_lbl_png", h=h, r=r))

            try:
                base_img = self.ikon_olustur(h, r, boyut=256)
                m_img = base_img.resize((150, 150), Image.Resampling.LANCZOS)
                tk_m = ImageTk.PhotoImage(m_img, master=root)
                lbl_master_img.config(image=tk_m)
                _resim_referanslari["master"] = tk_m

                for b_boyut, lbl_w in ((48, lbl_48), (32, lbl_32), (24, lbl_24), (16, lbl_16)):
                    b_im = base_img.resize((b_boyut, b_boyut), Image.Resampling.LANCZOS)
                    tk_b = ImageTk.PhotoImage(b_im, master=root)
                    lbl_w.config(image=tk_b)
                    _resim_referanslari[f"sz_{b_boyut}"] = tk_b

                z32 = base_img.resize((32, 32), Image.Resampling.LANCZOS).resize((72, 72), Image.Resampling.NEAREST)
                tk_z32 = ImageTk.PhotoImage(z32, master=root)
                lbl_zoom32.config(image=tk_z32)
                _resim_referanslari["zoom32"] = tk_z32

                z16 = base_img.resize((16, 16), Image.Resampling.LANCZOS).resize((72, 72), Image.Resampling.NEAREST)
                tk_z16 = ImageTk.PhotoImage(z16, master=root)
                lbl_zoom16.config(image=tk_z16)
                _resim_referanslari["zoom16"] = tk_z16
            except Exception as e:
                lbl_bilgi_ico.config(text=self.t("panel_hata", hata=str(e)), fg=KIRMIZI)

        _after_id = [None]
        _kapanis_after_id = [None]
        _durum_calisiyor = [False]
        _kapatildi = [False]

        def _durum_etiketi_yenile(tek_seferlik=False):
            if _durum_calisiyor[0]:
                return
            _durum_calisiyor[0] = True
            try:
                # GUI iş parçacığını DDC/CI bloklamasından korumak için donanım sorgusu yerine son ayar kullanılır
                with self.gecis_kilit:
                    mevcut = self.son_ayarlanan if self.son_ayarlanan is not None else 65
                    profil = self.secili_profil_adi or "Yok (Otomatik)"
                hedef, bulut, yagis, sicaklik, mod, online, ikon_tipi = self.hedef_parlaklik_hesapla(salt_okunur=True)
                saat_sim = f"{self.dev_sim_saat:.2f}" if self.dev_sim_saat is not None else self.t("panel_saat_gercek")
                hava_sim = self.dev_sim_hava[5] if self.dev_sim_hava else self.t("dev_hava_canli")
                mod_yerel = mod_metni_cevir(mod, dil=self.dil)
                profil_yerel = profil_adi_cevir(profil, dil=self.dil)
                simge_kod = self.mevcut_ikon_tipi or "gece_acik"
                rozet_kod = self.mevcut_durum_rozeti or "otomatik"
                lbl_canli_durum.config(
                    text=self.t(
                        "panel_canli_durum",
                        mevcut=mevcut,
                        hedef=hedef,
                        mod=mod_yerel,
                        profil=profil_yerel,
                        saat_sim=saat_sim,
                        hava_sim=hava_sim,
                        simge=simge_kod,
                        rozet=rozet_kod,
                    )
                )
            except Exception:
                pass
            finally:
                _durum_calisiyor[0] = False

            if _after_id[0] is not None:
                try:
                    root.after_cancel(_after_id[0])
                except Exception:
                    pass
                _after_id[0] = None

            if not tek_seferlik:
                try:
                    if root.winfo_exists():
                        _after_id[0] = root.after(2000, lambda: _durum_etiketi_yenile(tek_seferlik=False))
                except Exception:
                    pass

        def _gecici_dene():
            h = secili_hava.get()
            r = secili_rozet.get()
            if self.gecici_tepsi_ikonu_ayarla(h, r):
                lbl_durum_seridi.config(
                    text=self.t("panel_tepsi_durumu_gecici", anahtar=f"{h}__{r}"),
                    fg=AMBER
                )

        def _gercek_duruma_don():
            self.gecici_onizlemeden_don()
            lbl_durum_seridi.config(
                text=self.t("panel_tepsi_durumu_gercek"),
                fg=YESIL
            )

        def _pencere_kapat():
            if _kapatildi[0]:
                return
            _kapatildi[0] = True

            if _kapanis_after_id[0] is not None:
                try:
                    root.after_cancel(_kapanis_after_id[0])
                except Exception:
                    pass
                _kapanis_after_id[0] = None

            if _after_id[0] is not None:
                try:
                    root.after_cancel(_after_id[0])
                except Exception:
                    pass
                _after_id[0] = None

            if self._gecici_onizleme_aktif:
                try:
                    self.gecici_onizlemeden_don()
                except Exception:
                    pass

            with self._onizleme_kilit:
                self._onizleme_penceresi = None

            _resim_referanslari.clear()

            try:
                root.destroy()
            except Exception:
                pass

        def _kapanis_denetle():
            if self._onizleme_kapat_event.is_set() or not self.calisiyor:
                _pencere_kapat()
                return
            try:
                if root.winfo_exists():
                    _kapanis_after_id[0] = root.after(200, _kapanis_denetle)
            except Exception:
                pass

        btn_onizle = tk.Button(f_butonlar, text=self.t("panel_btn_onizle"), command=_guncelle_onizleme, bg=BG_BUTON, fg=TXT_BEYAZ, activebackground=BG_BUTON_AKTIF, activeforeground=TXT_BEYAZ, font=("Segoe UI", 9, "bold"), padx=12, pady=5, relief="flat", cursor="hand2")
        btn_onizle.pack(side="left", padx=4)

        btn_dene = tk.Button(f_butonlar, text=self.t("panel_btn_tepsi_dene"), command=_gecici_dene, bg="#0284C7", fg=TXT_BEYAZ, activebackground="#0369A1", activeforeground=TXT_BEYAZ, font=("Segoe UI", 9, "bold"), padx=12, pady=5, relief="flat", cursor="hand2")
        btn_dene.pack(side="left", padx=4)

        btn_don = tk.Button(f_butonlar, text=self.t("panel_btn_gercek_durum"), command=_gercek_duruma_don, bg="#059669", fg=TXT_BEYAZ, activebackground="#047857", activeforeground=TXT_BEYAZ, font=("Segoe UI", 9, "bold"), padx=12, pady=5, relief="flat", cursor="hand2")
        btn_don.pack(side="left", padx=4)

        btn_kapat = tk.Button(f_butonlar, text=self.t("panel_btn_kapat"), command=_pencere_kapat, bg="#475569", fg=TXT_BEYAZ, activebackground="#334155", activeforeground=TXT_BEYAZ, font=("Segoe UI", 9), padx=12, pady=5, relief="flat", cursor="hand2")
        btn_kapat.pack(side="right", padx=4)

        # ----------------- SEKME 2: GELİŞTİRİCİ & CANLI SİMÜLASYON KONTROLLERİ -----------------
        pnl_dev_bilgi = tk.Frame(sekme_dev, bg=BG_KART, highlightbackground=BORDER, highlightthickness=1)
        pnl_dev_bilgi.pack(fill="x", padx=10, pady=10)

        tk.Label(
            pnl_dev_bilgi, text=self.t("panel_dev_baslik"),
            font=("Segoe UI", 12, "bold"), fg=TXT_BEYAZ, bg=BG_KART
        ).pack(anchor="w", padx=12, pady=(8, 2))
        tk.Label(
            pnl_dev_bilgi, text=self.t("panel_dev_aciklama"),
            font=("Segoe UI", 9), fg=TXT_GRI, bg=BG_KART
        ).pack(anchor="w", padx=12, pady=(0, 8))

        lbl_canli_durum = tk.Label(
            pnl_dev_bilgi, text=self.t("panel_dev_canli_durum_bekleniyor"),
            font=("Consolas", 9), fg=CYAN, bg=BG_KART, justify="left"
        )
        lbl_canli_durum.pack(anchor="w", padx=12, pady=(0, 8))

        # Saat Simülasyonu
        pnl_saat = tk.Frame(sekme_dev, bg=BG_KART, highlightbackground=BORDER, highlightthickness=1)
        pnl_saat.pack(fill="x", padx=10, pady=6)
        tk.Label(pnl_saat, text=self.t("panel_dev_saat_baslik"), font=("Segoe UI", 10, "bold"), fg=AMBER, bg=BG_KART).pack(anchor="w", padx=12, pady=(6, 4))
        f_saat_btn = tk.Frame(pnl_saat, bg=BG_KART)
        f_saat_btn.pack(fill="x", padx=10, pady=(0, 8))

        saat_listesi = [
            (self.t("panel_saat_gercek"), None),
            (self.t("panel_saat_0300"), 3.0),
            (self.t("panel_saat_0830"), 8.5),
            (self.t("panel_saat_1245"), 12.75),
            (self.t("panel_saat_1530"), 15.5),
            (self.t("panel_saat_1815"), 18.25),
            (self.t("panel_saat_2130"), 21.5),
            (self.t("panel_saat_2345"), 23.75),
        ]
        for idx, (s_ad, s_val) in enumerate(saat_listesi):
            btn = tk.Button(
                f_saat_btn, text=s_ad,
                command=lambda v=s_val: [self.dev_saat_sec(v)(None, None), _durum_etiketi_yenile()],
                bg=BG_GIRIS, fg=TXT_BEYAZ, activebackground=BG_BUTON_AKTIF, activeforeground=TXT_BEYAZ,
                font=("Segoe UI", 8), padx=6, pady=4, relief="flat", cursor="hand2"
            )
            btn.grid(row=idx // 4, column=idx % 4, padx=4, pady=3, sticky="ew")
            f_saat_btn.grid_columnconfigure(idx % 4, weight=1)

        # Hava Simülasyonu
        pnl_hava_dev = tk.Frame(sekme_dev, bg=BG_KART, highlightbackground=BORDER, highlightthickness=1)
        pnl_hava_dev.pack(fill="x", padx=10, pady=6)
        tk.Label(pnl_hava_dev, text=self.t("panel_dev_hava_baslik"), font=("Segoe UI", 10, "bold"), fg=CYAN, bg=BG_KART).pack(anchor="w", padx=12, pady=(6, 4))
        f_hava_btn = tk.Frame(pnl_hava_dev, bg=BG_KART)
        f_hava_btn.pack(fill="x", padx=10, pady=(0, 8))

        hava_sim_listesi = [
            (self.t("dev_hava_canli"), None),
            (self.t("dev_hava_acik_ilik"), (True, 0, 0.0, 20.0, 0, "Açık 20°C")),
            (self.t("dev_hava_kavurucu_gunes"), (True, 0, 0.0, 30.0, 0, "Sıcak 30°C")),
            (self.t("dev_hava_kapali_bulutlu"), (True, 85, 0.0, 15.0, 3, "Bulutlu")),
            (self.t("dev_hava_yagmurlu"), (True, 95, 3.5, 13.0, 63, "Yağmurlu")),
            (self.t("dev_hava_kar_yagisi"), (True, 95, 2.5, 0.0, 73, "Kar Yağışlı")),
            (self.t("dev_hava_kar_saganagi"), (True, 100, 4.0, -2.0, 85, "Kar Sağanağı")),
            (self.t("dev_hava_firtina"), (True, 100, 5.0, 14.0, 95, "Fırtına")),
            (self.t("dev_hava_offline"), (False, 0, 0.0, 0.0, 0, "Offline")),
        ]
        for idx, (h_ad, h_val) in enumerate(hava_sim_listesi):
            btn = tk.Button(
                f_hava_btn, text=h_ad,
                command=lambda v=h_val: [self.dev_hava_sec(v)(None, None), _durum_etiketi_yenile()],
                bg=BG_GIRIS, fg=TXT_BEYAZ, activebackground=BG_BUTON_AKTIF, activeforeground=TXT_BEYAZ,
                font=("Segoe UI", 8), padx=6, pady=4, relief="flat", cursor="hand2"
            )
            btn.grid(row=idx // 4, column=idx % 4, padx=4, pady=3, sticky="ew")
            f_hava_btn.grid_columnconfigure(idx % 4, weight=1)

        # Manuel Profiller
        pnl_prof_dev = tk.Frame(sekme_dev, bg=BG_KART, highlightbackground=BORDER, highlightthickness=1)
        pnl_prof_dev.pack(fill="x", padx=10, pady=6)
        tk.Label(pnl_prof_dev, text=self.t("panel_dev_profil_baslik"), font=("Segoe UI", 10, "bold"), fg=YESIL, bg=BG_KART).pack(anchor="w", padx=12, pady=(6, 4))
        f_prof_btn = tk.Frame(pnl_prof_dev, bg=BG_KART)
        f_prof_btn.pack(fill="x", padx=10, pady=(0, 8))

        profil_listesi = [
            (self.t("profil_otomatik"), lambda: self.otomatige_don()),
            (self.t("profil_gunes"), lambda: self.profil_sec("Güneş", 85)(None, None)),
            (self.t("profil_gunduz"), lambda: self.profil_sec("Gündüz", 75)(None, None)),
            (self.t("profil_bulutlu"), lambda: self.profil_sec("Bulutlu", 71)(None, None)),
            (self.t("profil_sabah"), lambda: self.profil_sec("Sabah", 65)(None, None)),
            (self.t("profil_gece"), lambda: self.profil_sec("Gece", 65)(None, None)),
            (self.t("profil_derin_gece"), lambda: self.profil_sec("Derin Gece", 60)(None, None)),
            (self.t("profil_oyun"), lambda: self.profil_sec("Oyun Modu", None)(None, None)),
            (self.t("menu_duraklat"), lambda: self.bir_saat_duraklat(None, None)),
        ]
        for idx, (p_ad, p_fn) in enumerate(profil_listesi):
            btn = tk.Button(
                f_prof_btn, text=p_ad,
                command=lambda fn=p_fn: [fn(), _durum_etiketi_yenile()],
                bg=BG_GIRIS, fg=TXT_BEYAZ, activebackground=BG_BUTON_AKTIF, activeforeground=TXT_BEYAZ,
                font=("Segoe UI", 8), padx=6, pady=4, relief="flat", cursor="hand2"
            )
            btn.grid(row=idx // 5, column=idx % 5, padx=4, pady=3, sticky="ew")
            f_prof_btn.grid_columnconfigure(idx % 5, weight=1)

        # Alt Hızlı Eylemler
        pnl_dev_alt = tk.Frame(sekme_dev, bg=BG_KART, highlightbackground=BORDER, highlightthickness=1)
        pnl_dev_alt.pack(fill="x", padx=10, pady=(4, 10))
        f_dev_alt_btn = tk.Frame(pnl_dev_alt, bg=BG_KART)
        f_dev_alt_btn.pack(fill="x", padx=10, pady=8)

        tk.Button(
            f_dev_alt_btn, text=self.t("panel_btn_sim_sifirla"),
            command=lambda: [self.dev_sifirla(None, None), _durum_etiketi_yenile()],
            bg=KIRMIZI, fg=TXT_BEYAZ, font=("Segoe UI", 9, "bold"), padx=12, pady=5, relief="flat", cursor="hand2"
        ).pack(side="left", padx=4)

        tk.Button(
            f_dev_alt_btn, text=self.t("panel_btn_verileri_guncelle"),
            command=lambda: [self.verileri_guncelle(), _durum_etiketi_yenile()],
            bg=CYAN, fg=TXT_BEYAZ, font=("Segoe UI", 9, "bold"), padx=12, pady=5, relief="flat", cursor="hand2"
        ).pack(side="left", padx=4)

        tk.Button(
            f_dev_alt_btn, text=self.t("panel_btn_log_ac"),
            command=lambda: self.dev_log_ac(None, None),
            bg=BG_BUTON, fg=TXT_BEYAZ, font=("Segoe UI", 9), padx=12, pady=5, relief="flat", cursor="hand2"
        ).pack(side="left", padx=4)

        tk.Button(
            f_dev_alt_btn, text=self.t("panel_btn_kapat"),
            command=_pencere_kapat,
            bg="#475569", fg=TXT_BEYAZ, font=("Segoe UI", 9), padx=12, pady=5, relief="flat", cursor="hand2"
        ).pack(side="right", padx=4)

        _guncelle_onizleme()
        _durum_etiketi_yenile()
        _kapanis_denetle()
        root.protocol("WM_DELETE_WINDOW", _pencere_kapat)

        try:
            root.mainloop()
        finally:
            with self._onizleme_kilit:
                self._onizleme_penceresi = None
            self._onizleme_kapat_event.clear()
