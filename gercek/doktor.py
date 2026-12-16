#!/usr/bin/env python3
"""Wi-Fi Doktoru: canlı teşhis + teşhise göre tepki (projenin gerçek cihazdaki karşılığı).

Simülasyondaki yapının aynısı, tek bir bilgisayarda:
  ölçüm (10 Hz)  →  teşhis (eğitilmiş model + kurallar)  →  tepki (bağlantıyı değiştir)

Teşhisler ve tepkiler:
  normal          : bir şey yapma
  wifi_tikali     : Wi-Fi kanalı dolu (modeme gecikme yüksek) → 2.4 GHz'deysek ve aynı ağın 5 GHz
                    yayını görünüyorsa 5 GHz'e geç
  hat_yogun       : Wi-Fi sağlam, internet tarafı yavaş/dolu (modeme gecikme düşük, internete
                    yüksek) → HİÇBİR ŞEY DEĞİŞTİRME (bant değiştirmek işe yaramaz), kullanıcıya söyle
  zayif_sinyal    : sinyal çok zayıf → 5 GHz'deysek menzili daha iyi 2.4 GHz'e geç
  baglanti_yok    : link tamamen sustu (modem/erişim noktası ya da bu cihazın radyosu kapalı)
Alarm kuralı: aynı ham teşhis ALARM_N saniye üst üste çıkınca durum değişir (simülasyondaki
alarm_states ile aynı fikir). Bir eylemden sonra BEKLEME saniye yeni eylem yapılmaz (gidip gelme
olmasın).

Model: gercek/model.py ile gerçek ölçümlerden eğitilir (normal / tıkanıklık / düğüm arızası).
"Wi-Fi mi hat mı" ayrımı ve zayıf sinyal kuraldır: modeme ve internete (1.1.1.1) giden iki ping
karşılaştırılır.

Kullanım:
  .venv/bin/python gercek/doktor.py              # teşhis + tepki, panel: http://localhost:8765
  .venv/bin/python gercek/doktor.py --eylemsiz   # yalnızca teşhis ve öneri
  .venv/bin/python gercek/doktor.py --tekrar   # KAYITTAN OYNAT (sunum: ağ gerekmez)
  .venv/bin/python gercek/doktor.py --tekrar data/gercek/deney_.../01_acik --hiz 2
Kayıt: data/gercek/doktor_<tarih_saat>/ (olcum.csv, ping.csv, ping_inet.csv, karar.csv, eylem.csv)
Bant ayarı değiştirildiyse çıkışta eski hâline (otomatik) döndürülür.
"""
import argparse
import csv
import json
import math
import pickle
import re
import signal
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from olcum import (OLCUM_SUTUN, Pinger, link_bilgisi, link_kalitesi, sh, station_oku,  # noqa: E402
                   varsayilan_ag_gecidi, varsayilan_arayuz)
from ozellik import model_oznitelik, saniyelik  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
MODEL_YOLU = REPO / "ml" / "models" / "doktor_gb.pkl"

ALARM_N = 3            # aynı ham teşhis kaç saniye üst üste → durum değişir
BEKLEME = 60.0         # s, bir eylemden sonra yeni eylem yok
ISINMA = 10.0          # s, başlangıçta eylem yok (taban çizgisi oluşsun)
WIFI_RTT_ESIK = 5.0    # ms, tıkanıklıkta modeme gecikme bunun üstündeyse darboğaz Wi-Fi
HAT_RTT_KAT = 3.0      # internete gecikme tabanın bu katını aşarsa hat yoğun
HAT_TESLIM = 0.7       # internete ping teslimi bunun altındaysa hat sorunlu
ZAYIF_SINYAL = -75.0   # dBm
ALTERNATIF_MIN = 40    # nmcli sinyal yüzdesi: geçilecek yayın en az bu kadar güçlü olmalı

DURUM_TR = {
    "normal": "Normal",
    "wifi_tikali": "Wi-Fi kanalı dolu",
    "hat_yogun": "İnternet hattı yavaş / dolu",
    "zayif_sinyal": "Sinyal zayıf",
    "baglanti_yok": "Bağlantı yok",
    "isiniyor": "Ölçüm başlıyor…",
}
ACIKLAMA = {
    "normal": "Wi-Fi ve internet sağlıklı.",
    "wifi_tikali": "Sinyal iyi ama modeme gecikme yükseldi: bu banttaki kanal dolu.",
    "hat_yogun": "Modeme bağlantı sağlam; yavaşlık internet tarafında (hat dolu ya da servis "
                 "sağlayıcı). Bant/erişim noktası değiştirmek işe yaramaz.",
    "zayif_sinyal": "Modemden uzaktasın ya da arada engel var.",
    "baglanti_yok": "Link tamamen sustu: modem/erişim noktası kapalı ya da bu cihazın Wi-Fi'ı kapalı.",
    "isiniyor": "İlk saniyeler: taban çizgisi oluşturuluyor.",
}


def aktif_baglanti(iface):
    for satir in sh(["nmcli", "-t", "-f", "NAME,DEVICE", "con", "show", "--active"]).splitlines():
        ad, _, dev = satir.rpartition(":")
        if dev == iface:
            return ad.replace("\\:", ":")
    return None


def gorunen_yayinlar(ssid):
    """Aynı SSID'nin görünen yayınları: [(frekans MHz, sinyal %)] (NetworkManager önbelleği)."""
    out = sh(["nmcli", "-t", "-f", "SSID,FREQ,SIGNAL", "dev", "wifi", "list", "--rescan", "no"])
    sonuc = []
    for satir in out.splitlines():
        parca = re.split(r"(?<!\\):", satir)
        if len(parca) >= 3 and parca[0].replace("\\:", ":") == ssid:
            f = re.match(r"(\d+)", parca[1])
            if f and parca[2].isdigit():
                sonuc.append((int(f.group(1)), int(parca[2])))
    return sonuc


def bant_ayarla(baglanti, bant):
    """bant: 'bg' (2.4 GHz) | 'a' (5 GHz) | '' (otomatik). Bağlantıyı yeniden kurar."""
    sh(["nmcli", "connection", "modify", baglanti, "802-11-wireless.band", bant])
    try:
        import subprocess
        subprocess.run(["nmcli", "connection", "up", baglanti], capture_output=True, timeout=40)
    except Exception:
        pass



def oneri_metni(d, freq, alt5=True):
    """Duruma göre kullanıcıya öneri (alt5: aynı ağın 5 GHz yayını görünüyor mu)."""
    freq = freq or 0
    if d == "wifi_tikali":
        if freq < 3000:
            return ("5 GHz yayınına geç (daha geniş ve boş kanal)." if alt5 else
                    "Aynı ağın 5 GHz yayını görünmüyor: modeme yaklaş ya da yoğun saatte büyük "
                    "indirmeleri ertele.")
        return "Kanal dolu: başka bir erişim noktasına geç ya da modemin kanalını değiştir."
    if d == "hat_yogun":
        return ("Wi-Fi'ı değiştirme, sorun hatta. Kendi büyük indirmelerin varsa durdur; sürüyorsa "
                "servis sağlayıcıya/yurt yönetimine bu ölçümle başvur.")
    if d == "zayif_sinyal":
        return ("2.4 GHz'e geç (menzili daha iyi) ya da modeme yaklaş." if freq > 3000
                else "Modeme yaklaş ya da aradaki engeli kaldır.")
    if d == "baglanti_yok":
        return "Wi-Fi'ın açık olduğunu ve modemin çalıştığını kontrol et."
    return ""


def gecmis_satiri(s, r, durum):
    return {"s": s, "signal": _f(r.signal), "rtt": _f(r.rtt), "inet_rtt": _f(r.inet_rtt),
            "rx_mbit": _f(r.rx_mbit), "teslim": _f(r.teslim), "inet_teslim": _f(r.inet_teslim),
            "durum": durum}


def ozet_olustur(zaman, s, ssid, freq, r, ham, olas, durum, oneri, eylem_modu, eylem_suruyor,
                 eylemler, gecmis, kayit=None):
    """Panelin /durum cevabı (canlı ajan ve kayıt oynatıcı aynı biçimi üretir)."""
    freq = None if freq is None or (isinstance(freq, float) and math.isnan(freq)) else int(freq)
    return {
        "zaman": zaman, "s": s, "ssid": ssid, "freq": freq,
        "bant": None if not freq else ("2.4 GHz" if freq < 3000 else "5 GHz"),
        "bagli": _f(r.bagli), "signal": _f(r.signal), "mcs": _f(r.mcs), "rtt": _f(r.rtt),
        "teslim": _f(r.teslim), "inet_rtt": _f(r.inet_rtt), "inet_teslim": _f(r.inet_teslim),
        "rx_mbit": _f(r.rx_mbit), "ham": ham,
        "olasilik": {c: round(float(p), 3) for c, p in olas.items()},
        "durum": durum, "durum_tr": DURUM_TR[durum], "aciklama": ACIKLAMA[durum],
        "oneri": oneri, "eylem_modu": eylem_modu, "eylem_suruyor": eylem_suruyor,
        "eylemler": eylemler[-12:], "gecmis": list(gecmis), "kayit": kayit,
    }


class Ajan:
    def __init__(self, iface=None, gw=None, inet="1.1.1.1", eylem=True, klasor=None,
                 model_yolu=MODEL_YOLU, geri_al=True, yaz=print):
        self.iface = iface or varsayilan_arayuz()
        self.gw = gw or varsayilan_ag_gecidi()
        self.eylem_acik, self.geri_al, self.yaz = eylem, geri_al, yaz
        m = pickle.load(open(model_yolu, "rb"))
        self.model, self.sutunlar, self.siniflar = m["model"], m["sutunlar"], m["siniflar"]
        self.baglanti = aktif_baglanti(self.iface)
        self.lk = link_bilgisi(self.iface) or {"ssid": "", "freq": None}
        self.ssid = self.lk["ssid"]
        self.klasor = Path(klasor) if klasor else REPO / "data" / "gercek" / time.strftime("doktor_%Y%m%d_%H%M%S")
        self.klasor.mkdir(parents=True, exist_ok=True)
        json.dump({"iface": self.iface, "hedef": self.gw, "hedef2": inet, "ssid": self.ssid,
                   "freq": self.lk["freq"], "protokol": "doktor", "eylem": eylem,
                   "baslangic": time.time()}, open(self.klasor / "bilgi.json", "w"), indent=1)
        self.p1 = Pinger(self.gw, self.klasor / "ping.csv")
        self.p2 = Pinger(inet, self.klasor / "ping_inet.csv")
        self.fo = open(self.klasor / "olcum.csv", "w", newline="")
        self.wo = csv.DictWriter(self.fo, OLCUM_SUTUN + ["eylem_suruyor"], extrasaction="ignore")
        self.wo.writeheader()
        self.fk = open(self.klasor / "karar.csv", "w", newline="")
        self.wk = csv.writer(self.fk)
        self.wk.writerow(["t", "s", "freq", "ham"] + [f"p_{c}" for c in self.siniflar]
                         + ["ham_durum", "durum", "rtt3", "inet_rtt3", "inet_taban", "signal3",
                            "eylem_suruyor", "oneri"])
        self.fe = open(self.klasor / "eylem.csv", "w", newline="")
        self.we = csv.writer(self.fe)
        self.we.writerow(["t", "durum", "eylem", "sonuc", "sure_s"])
        self.t0 = time.time()
        self.satirlar = deque(maxlen=300)   # son 30 s'lik 10 Hz ölçüm
        self.son_s = -1
        self.hamlar = deque(maxlen=ALARM_N)
        self.durum = "isiniyor"
        self.inet_taban = deque(maxlen=120)  # normal saniyelerde internete RTT (taban çizgisi)
        self.son_eylem_t = -math.inf
        self.eylem_suruyor = False
        self.bant_degisti = False
        self.eylemler = []
        self.gecmis = deque(maxlen=180)
        self.ozet = {}
        self.son_lk_t = 0.0

    # ------------------------------------------------------------------ ölçüm
    def adim(self):
        """Bir ölçüm (100 ms'de bir çağrılır); saniye dolunca teşhis/karar."""
        simdi = time.time()
        st = station_oku(self.iface)
        if st and simdi - self.son_lk_t > 1.0:
            self.lk = link_bilgisi(self.iface) or self.lk
            self.son_lk_t = simdi
        satir = {"t": simdi, "etiket": "", "adim": 0, "bagli": int(bool(st)),
                 "link_quality": link_kalitesi(self.iface), "freq": self.lk.get("freq") if st else None,
                 "eylem_suruyor": int(self.eylem_suruyor)}
        satir.update({k: v for k, v in st.items() if k in OLCUM_SUTUN})
        self.wo.writerow({k: (f"{v:.3f}" if k == "t" else v) for k, v in satir.items()})
        self.satirlar.append(satir)
        s = int(simdi - self.t0) - 1   # son tamamlanmış saniye (ping yanıtları gelmiş olsun)
        if s > self.son_s and s >= 1:
            self.son_s = s
            self._saniye(s, simdi)

    def _tablo(self):
        o = pd.DataFrame(list(self.satirlar))
        for c in OLCUM_SUTUN:
            if c not in o:
                o[c] = np.nan
        p1 = pd.DataFrame(list(self.p1.son), columns=["t", "rtt_ms"])
        p2 = pd.DataFrame(list(self.p2.son), columns=["t", "rtt_ms"])
        return saniyelik(o, p1, p2, self.t0)

    # ------------------------------------------------------------------ teşhis
    def _saniye(self, s, simdi):
        sec = self._tablo()
        if s not in sec.index:
            return
        X = model_oznitelik(sec).loc[[s], self.sutunlar]
        olas = self.model.predict_proba(X)[0]
        ham = self.siniflar[int(np.argmax(olas))]
        son3 = sec.loc[s - 2:s]
        r = sec.loc[s]
        rtt3 = son3.rtt.mean()
        inet3 = son3.inet_rtt.mean()
        inet_teslim3 = son3.inet_teslim.mean()
        sig3 = son3.signal.mean()
        taban = float(np.median(self.inet_taban)) if len(self.inet_taban) >= 5 else np.nan

        # model teşhisi + kurallar → ham durum
        if ham == "dugum_arizasi":
            hd = "baglanti_yok"
        elif ham == "tikaniklik":
            hd = "wifi_tikali" if rtt3 >= WIFI_RTT_ESIK else "hat_yogun"
        elif (inet_teslim3 < HAT_TESLIM) or (not np.isnan(taban) and inet3 > HAT_RTT_KAT * taban):
            hd = "hat_yogun"
        elif sig3 < ZAYIF_SINYAL:
            hd = "zayif_sinyal"
        else:
            hd = "normal"
        if hd == "normal" and not np.isnan(r.inet_rtt):
            self.inet_taban.append(r.inet_rtt)
        self.hamlar.append(hd)
        if self.eylem_suruyor or simdi - self.son_eylem_t < 3:
            # kendi geçişimizin yarattığı kısa kopukluk arıza değildir: durumu değiştirme
            self.hamlar.clear()
        elif simdi - self.t0 < ISINMA:
            self.durum = "isiniyor"
        elif len(self.hamlar) == ALARM_N and len(set(self.hamlar)) == 1:
            if hd != self.durum:
                self._olay(simdi, hd, "teşhis", DURUM_TR[hd], 0)
            self.durum = hd

        freq = self.lk.get("freq")
        self._karar(simdi)
        oneri = self._oneri()
        self.wk.writerow([f"{simdi:.3f}", s, freq, ham] + [f"{p:.3f}" for p in olas]
                         + [hd, self.durum, rtt3, inet3, taban, sig3, int(self.eylem_suruyor), oneri])
        self.fk.flush()
        self.fo.flush()
        self.gecmis.append(gecmis_satiri(s, r, self.durum))
        self.ozet = ozet_olustur(simdi, s, self.ssid, freq, r, ham,
                                 {c: float(p) for c, p in zip(self.siniflar, olas)}, self.durum, oneri,
                                 self.eylem_acik, self.eylem_suruyor, self.eylemler, self.gecmis)
        self.yaz(f"[{s:4d} s] {freq or '-'} MHz  sinyal {_g(r.signal)}  modem {_g(r.rtt)} ms "
                 f"({_g(100 * r.teslim)}%)  internet {_g(r.inet_rtt)} ms  ↓{_g(r.rx_mbit)} Mbit/s  "
                 f"ham={ham:<13} durum={DURUM_TR[self.durum]}")

    # ------------------------------------------------------------------ tepki
    def _alternatif(self, hedef_5ghz):
        yay = gorunen_yayinlar(self.ssid)
        aday = [(f, sg) for f, sg in yay if (f > 3000) == hedef_5ghz and sg >= ALTERNATIF_MIN]
        return max(aday, key=lambda x: x[1]) if aday else None

    def _oneri(self):
        freq = self.lk.get("freq") or 0
        alt = self._alternatif(True) if self.durum == "wifi_tikali" and freq < 3000 else None
        return oneri_metni(self.durum, freq, alt is not None)

    def _karar(self, simdi):
        if not self.eylem_acik or self.eylem_suruyor or not self.baglanti:
            return
        if simdi - self.t0 < ISINMA or simdi - self.son_eylem_t < BEKLEME:
            return
        freq = self.lk.get("freq") or 0
        hedef = None
        if self.durum == "wifi_tikali" and 0 < freq < 3000 and self._alternatif(True):
            hedef = ("a", "5 GHz'e geçildi")
        elif self.durum == "zayif_sinyal" and freq > 3000 and self._alternatif(False):
            hedef = ("bg", "2.4 GHz'e geçildi")
        if hedef:
            self.son_eylem_t = simdi
            self.eylem_suruyor = True
            threading.Thread(target=self._uygula, args=(hedef, self.durum), daemon=True).start()

    def _uygula(self, hedef, durum):
        bant, metin = hedef
        t = time.time()
        bant_ayarla(self.baglanti, bant)
        self.bant_degisti = True
        sure = time.time() - t
        lk = link_bilgisi(self.iface)
        sonuc = f"{lk['freq']} MHz" if lk else "bağlanamadı"
        self._olay(t, durum, metin, sonuc, sure)
        self.son_eylem_t = time.time()
        self.eylem_suruyor = False

    def _olay(self, t, durum, eylem, sonuc, sure):
        self.we.writerow([f"{t:.3f}", durum, eylem, sonuc, f"{sure:.1f}"])
        self.fe.flush()
        self.eylemler.append({"zaman": t, "s": round(t - self.t0, 1), "durum_tr": DURUM_TR.get(durum, durum),
                              "eylem": eylem, "sonuc": sonuc, "sure": round(sure, 1)})

    def kapat(self):
        while self.eylem_suruyor:  # yarım kalan geçiş bitsin
            time.sleep(0.2)
        if self.geri_al and self.bant_degisti and self.baglanti:
            bant_ayarla(self.baglanti, "")
            self.yaz("Bant ayarı eski hâline (otomatik) döndürüldü.")
        self.p1.kapat()
        self.p2.kapat()
        for f in (self.fo, self.fk, self.fe):
            f.close()


class Oynatici:
    """Kayıttan oynatma: doktor.py'nin kaydettiği bir oturumu (karar.csv + ölçümler) panelde
    gerçek zamanlıymış gibi oynatır. Wi-Fi, internet ya da indirme gerekmez (sunum için).
    Teşhisler/olasılıklar/eylemler kayıttan okunur, yeniden hesaplanmaz: ekranda görünen,
    o anda ajanın gerçekten verdiği karardır."""

    def __init__(self, klasor, dongu=True):
        k = Path(klasor)
        self.ad = k.name if k.parent.name.startswith("data") or k.parent.name == "gercek" else f"{k.parent.name}/{k.name}"
        bilgi = json.load(open(k / "bilgi.json"))
        self.ssid, self.eylem_modu, self.dongu = bilgi.get("ssid", ""), bool(bilgi.get("eylem")), dongu
        self.kar = pd.read_csv(k / "karar.csv", keep_default_na=False, na_values=[""])
        self.ey = pd.read_csv(k / "eylem.csv")
        # ajan saniye s'yi (t - t0) ∈ [s+1, s+1.1) iken yazar → t0 ≈ t - s - 1
        self.t0 = float(np.median(self.kar.t - self.kar.s - 1))
        o = pd.read_csv(k / "olcum.csv")
        self.sec = saniyelik(o, pd.read_csv(k / "ping.csv"), pd.read_csv(k / "ping_inet.csv"), self.t0)
        self.siniflar = [c[2:] for c in self.kar.columns if c.startswith("p_")]
        self.ey["s"] = (self.ey.t - self.t0).round(1)
        self.i = 0
        self.gecmis = deque(maxlen=180)
        self.ozet = {}

    def adim(self):
        if self.i >= len(self.kar):
            if not self.dongu:
                return False
            self.i = 0
            self.gecmis.clear()
        row = self.kar.iloc[self.i]
        self.i += 1
        s = int(row.s)
        r = self.sec.loc[s] if s in self.sec.index else pd.Series(dtype=float)
        r = r.reindex(["bagli", "signal", "mcs", "rtt", "teslim", "inet_rtt", "inet_teslim", "rx_mbit"])
        durum = row.durum
        e = self.ey[self.ey.t <= row.t]
        eylemler = [{"zaman": float(x.t), "s": float(x.s), "durum_tr": DURUM_TR.get(x.durum, x.durum),
                     "eylem": x.eylem, "sonuc": x.sonuc, "sure": float(x.sure_s)} for x in e.itertuples()]
        if "eylem_suruyor" in row:
            suruyor = bool(int(row.eylem_suruyor))
        else:
            g = e[e.eylem.str.contains("geçildi", na=False)]
            suruyor = bool(((g.t <= row.t) & (row.t < g.t + g.sure_s)).any())
        oneri = row.oneri if "oneri" in row and isinstance(row.oneri, str) else oneri_metni(durum, row.freq)
        self.gecmis.append(gecmis_satiri(s, r, durum))
        self.ozet = ozet_olustur(time.time(), s, self.ssid, row.freq, r, row.ham,
                                 {c: float(row[f"p_{c}"]) for c in self.siniflar}, durum, oneri,
                                 self.eylem_modu, suruyor, eylemler, self.gecmis, kayit=self.ad)
        return True


def varsayilan_kayit():
    """Sunum kaydı (demo_*) varsa en yenisi, yoksa son deneyin ilk 'acik' denemesi."""
    g = REPO / "data" / "gercek"
    demo = sorted(g.glob("demo_*/karar.csv"))
    if demo:
        return demo[-1].parent
    acik = sorted(g.glob("deney_*/*_acik/karar.csv"))
    return acik[0].parent if acik else None


def _f(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else round(v, 3)


def _g(v):
    v = _f(v)
    return "-" if v is None else f"{v:.1f}"


# ---------------------------------------------------------------------- panel
PANEL = Path(__file__).resolve().parent / "doktor.html"


def panel_baslat(ajan, port):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/durum"):
                govde = json.dumps(ajan.ozet, ensure_ascii=False).encode()
                tur = "application/json; charset=utf-8"
            else:
                govde = PANEL.read_bytes()
                tur = "text/html; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", tur)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(govde)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def calistir(ajan, sure=None, durdur=None):
    """100 ms aralıkla ajan.adim(); sure dolunca ya da durdur() True olunca biter."""
    sonraki = time.time()
    bas = sonraki
    while True:
        ajan.adim()
        if sure is not None and time.time() - bas >= sure:
            break
        if durdur and durdur():
            break
        sonraki += 0.1
        bekle = sonraki - time.time()
        if bekle > 0:
            time.sleep(bekle)
        else:
            sonraki = time.time()


def _sonlandir(*_):
    raise KeyboardInterrupt


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--eylemsiz", action="store_true", help="yalnızca teşhis ve öneri, bağlantıya dokunma")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--sure", type=float, default=None, help="s (varsayılan: Ctrl+C'ye kadar)")
    ap.add_argument("--iface", default=None)
    ap.add_argument("--inet", default="1.1.1.1", help="internet tarafı ping hedefi")
    ap.add_argument("--tekrar", nargs="?", const="", default=None, metavar="KLASOR",
                    help="kayıttan oynat (klasör verilmezse son sunum kaydı)")
    ap.add_argument("--hiz", type=float, default=1.0, help="oynatma hızı (2 = iki kat)")
    ap.add_argument("--tek", action="store_true", help="oynatma bitince başa dönme")
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, _sonlandir)
    if args.tekrar is not None:
        k = Path(args.tekrar) if args.tekrar else varsayilan_kayit()
        if not k or not (k / "karar.csv").exists():
            sys.exit("Oynatılacak kayıt bulunamadı (karar.csv olan bir klasör ver).")
        oyn = Oynatici(k, dongu=not args.tek)
        panel_baslat(oyn, args.port)
        print(f"Kayıt oynatılıyor: {k}  ({len(oyn.kar)} s, hız {args.hiz}×)")
        print(f"Panel: http://localhost:{args.port}  (Ctrl+C ile çık)")
        try:
            while oyn.adim():
                time.sleep(1.0 / args.hiz)
        except KeyboardInterrupt:
            pass
        return
    ajan = Ajan(iface=args.iface, inet=args.inet, eylem=not args.eylemsiz)
    panel_baslat(ajan, args.port)
    print(f"Wi-Fi Doktoru çalışıyor. Panel: http://localhost:{args.port}  (Ctrl+C ile çık)")
    print(f"Kayıt: {ajan.klasor}")
    try:
        calistir(ajan, args.sure)
    except KeyboardInterrupt:
        pass
    finally:
        ajan.kapat()


if __name__ == "__main__":
    main()
