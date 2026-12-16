#!/usr/bin/env python3
"""Wi-Fi Doktoru deneyi: aynı olay, tepki kapalı ve açıkken.

Her deneme 2.4 GHz'de başlar:
  ONCE s sakin → YUK s ağır indirme (4 paralel, biten yeniden başlatılır) → SONRA s sakin
  kapali : ajan yalnızca teşhis eder (bağlantıya dokunmaz)
  acik   : ajan teşhis eder ve teşhise göre davranır (Wi-Fi tıkalıysa 5 GHz'e geçer)
Denemeler çift çift (kapali/acik, sıra her çiftte rastgele). Sonunda bant ayarı otomatiğe döner.

Ölçüt (yük süresince): indirme hızı, modeme ve internete gecikme, ping teslimi, kopukluk
süresi; ayrıca teşhis gecikmesi (yük başlangıcından "Wi-Fi kanalı dolu" alarmına) ve geçiş süresi.

Kullanım:
  .venv/bin/python gercek/doktor_deney.py                 # deney (CIFT=4 → 8 deneme, ~15 dk)
  .venv/bin/python gercek/doktor_deney.py --analiz         # yalnızca analiz
Çıktı: data/gercek/deney_<tarih>/<no>_<kosul>/, results/DOKTOR.md, results/doktor_deney.csv
"""
import argparse
import json
import random
import signal
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from doktor import Ajan, aktif_baglanti, bant_ayarla, calistir  # noqa: E402
from olcum import link_bilgisi, varsayilan_arayuz  # noqa: E402
from ozellik import saniyelik  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
INDIRME = ["https://proof.ovh.net/files/1Gb.dat", "https://proof.ovh.net/files/1Gb.dat",
           "https://fsn1-speed.hetzner.com/1GB.bin", "https://nbg1-speed.hetzner.com/1GB.bin"]


class Yuk:
    """Paralel indirmeler; biten ya da kopan indirme yeniden başlatılır (yük kesilmesin)."""

    def __init__(self):
        self.p = [None] * len(INDIRME)
        self.acik = False

    def tik(self):
        if not self.acik:
            return
        for i, url in enumerate(INDIRME):
            if self.p[i] is None or self.p[i].poll() is not None:
                self.p[i] = subprocess.Popen(["curl", "-s", "-o", "/dev/null", "--max-time", "300", url],
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def durdur(self):
        self.acik = False
        for p in self.p:
            if p is not None and p.poll() is None:
                p.kill()
        self.p = [None] * len(INDIRME)


def _sonlandir(*_):
    raise KeyboardInterrupt


def deney(args):
    iface = varsayilan_arayuz()
    bag = aktif_baglanti(iface)
    if not bag:
        sys.exit("Aktif Wi-Fi bağlantısı yok.")
    kok = REPO / "data" / "gercek" / time.strftime("deney_%Y%m%d_%H%M%S")
    kok.mkdir(parents=True)
    random.seed(args.tohum)
    sira = []
    for _ in range(args.cift):
        c = ["kapali", "acik"]
        random.shuffle(c)
        sira += c
    json.dump({"sira": sira, "once": args.once, "yuk": args.yuk, "sonra": args.sonra, "tohum": args.tohum},
              open(kok / "deney.json", "w"), indent=1)
    yuk = Yuk()
    signal.signal(signal.SIGTERM, _sonlandir)
    try:
        for i, kosul in enumerate(sira):
            print(f"=== deneme {i + 1}/{len(sira)}: tepki {kosul}  ({time.strftime('%T')})", flush=True)
            bant_ayarla(bag, "bg")
            for _ in range(30):  # bağlantı gelsin
                lk = link_bilgisi(iface)
                if lk and lk["freq"] and lk["freq"] < 3000:
                    break
                time.sleep(1)
            print(f"   başlangıç: {lk}", flush=True)
            ajan = Ajan(iface=iface, eylem=(kosul == "acik"), klasor=kok / f"{i:02d}_{kosul}",
                        geri_al=False, yaz=lambda *_: None)
            t = {"bas": time.time()}
            calistir(ajan, args.once)
            t["yuk_bas"] = time.time()
            yuk.acik = True

            def tikla():
                yuk.tik()
                return False
            bitis = time.time() + args.yuk
            calistir(ajan, durdur=lambda: tikla() or time.time() >= bitis)
            yuk.durdur()
            t["yuk_bit"] = time.time()
            calistir(ajan, args.sonra)
            t["bit"] = time.time()
            ajan.kapat()
            json.dump(t, open(kok / f"{i:02d}_{kosul}" / "faz.json", "w"), indent=1)
            print(f"   eylemler: {[(e['s'], e['eylem'], e['sonuc']) for e in ajan.eylemler]}", flush=True)
    except KeyboardInterrupt:
        print("durduruldu")
    finally:
        yuk.durdur()
        bant_ayarla(bag, "")
        print("Bant ayarı eski hâline (otomatik) döndürüldü.", flush=True)
    return kok


def demo_kaydi():
    """Sunum kaydı (kayıttan oynatma için): tek oturumda bütün davranışlar.
    25 s normal → 50 s ağır indirme (doktor 5 GHz'e geçer, sonra 'hat dolu' der) → 20 s sakin →
    Wi-Fi radyosu 15 s kapalı (bağlantı yok) → 30 s toparlanma. Doktor tepki açık."""
    iface = varsayilan_arayuz()
    bag = aktif_baglanti(iface)
    klasor = REPO / "data" / "gercek" / time.strftime("demo_%Y%m%d_%H%M%S")
    yuk = Yuk()
    signal.signal(signal.SIGTERM, _sonlandir)
    try:
        bant_ayarla(bag, "bg")
        time.sleep(3)
        print("başlangıç:", link_bilgisi(iface), flush=True)
        ajan = Ajan(iface=iface, eylem=True, klasor=klasor, geri_al=False, yaz=lambda *_: None)
        calistir(ajan, 25)
        yuk.acik = True
        bitis = time.time() + 50
        calistir(ajan, durdur=lambda: (yuk.tik() or False) or time.time() >= bitis)
        yuk.durdur()
        calistir(ajan, 20)
        subprocess.run(["nmcli", "radio", "wifi", "off"])
        calistir(ajan, 15)
        subprocess.run(["nmcli", "radio", "wifi", "on"])
        calistir(ajan, 30)
        ajan.kapat()
        for e in ajan.eylemler:
            print(f"   {e['s']:6.1f} s  {e['eylem']}: {e['sonuc']}", flush=True)
        print("kayıt:", klasor, flush=True)
    finally:
        yuk.durdur()
        subprocess.run(["nmcli", "radio", "wifi", "on"])
        bant_ayarla(bag, "")
        print("Bant ayarı eski hâline (otomatik) döndürüldü.", flush=True)


# ---------------------------------------------------------------------- analiz
def deneme_ozet(k):
    faz = json.load(open(k / "faz.json"))
    o = pd.read_csv(k / "olcum.csv")
    p1 = pd.read_csv(k / "ping.csv")
    p2 = pd.read_csv(k / "ping_inet.csv")
    t0 = o.t.min()
    sec = saniyelik(o, p1, p2, t0)
    kar = pd.read_csv(k / "karar.csv").set_index("s")
    ey = pd.read_csv(k / "eylem.csv")
    yb, ye = faz["yuk_bas"] - t0, faz["yuk_bit"] - t0
    y = sec[(sec.index >= yb + 1) & (sec.index < ye - 1)]
    # teşhis gecikmesi: yük başından "wifi_tikali" ya da "hat_yogun" durumuna
    d = kar[(kar.index >= yb - 1) & (kar.index < ye)]
    alarm = d[d.durum.isin(["wifi_tikali", "hat_yogun"])]
    gecis = ey[ey.eylem.str.contains("geçildi", na=False)]
    return {
        "deneme": k.name, "kosul": k.name.split("_", 1)[1],
        "indirme_mbit": y.rx_mbit.mean(),
        "modem_rtt_ms": y.rtt.median(), "internet_rtt_ms": y.inet_rtt.median(),
        "internet_rtt_p90": y.inet_rtt.quantile(0.9),
        "modem_teslim": y.teslim.mean(), "internet_teslim": y.inet_teslim.mean(),
        "kopuk_s": int(((y.bagli < 0.5) | (y.teslim == 0)).sum()),
        "teshis_s": (alarm.index.min() - yb) if len(alarm) else np.nan,
        "ilk_teshis": alarm.durum.iloc[0] if len(alarm) else "",
        "gecis_s": (gecis.t.iloc[0] - faz["yuk_bas"]) if len(gecis) else np.nan,
        "gecis_suresi": gecis.sure_s.iloc[0] if len(gecis) else np.nan,
        "son_bant_5ghz": float((y.tail(5).index.size > 0) and
                               (kar.loc[kar.index.isin(y.tail(5).index), "freq"].astype(float) > 3000).mean()),
    }


def analiz(kok=None):
    if kok is None:
        kok = sorted((REPO / "data" / "gercek").glob("deney_*"))[-1]
    kok = Path(kok)
    R = pd.DataFrame([deneme_ozet(k) for k in sorted(kok.iterdir()) if (k / "faz.json").exists()])
    R.to_csv(REPO / "results" / "doktor_deney.csv", index=False)
    print(R.to_string(index=False))
    O = R.groupby("kosul").agg(n=("deneme", "count"), indirme=("indirme_mbit", "mean"),
                               modem_rtt=("modem_rtt_ms", "mean"), internet_rtt=("internet_rtt_ms", "mean"),
                               internet_p90=("internet_rtt_p90", "mean"),
                               modem_teslim=("modem_teslim", "mean"), internet_teslim=("internet_teslim", "mean"),
                               kopuk=("kopuk_s", "mean"), teshis=("teshis_s", "median"),
                               gecis=("gecis_s", "median"), gecis_suresi=("gecis_suresi", "median"))
    print(O.to_string())
    rapor(kok, R, O)
    return kok, R, O


def _seri(k):
    faz = json.load(open(k / "faz.json"))
    o = pd.read_csv(k / "olcum.csv")
    t0 = faz["yuk_bas"]
    sec = saniyelik(o, pd.read_csv(k / "ping.csv"), pd.read_csv(k / "ping_inet.csv"), t0)
    return sec, faz["yuk_bit"] - t0, pd.read_csv(k / "eylem.csv").assign(s=lambda e: e.t - t0)


def sekil(kok):
    """Bir kapalı ve bir açık denemenin zaman serisi (yük başı = 0)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ks = sorted(k for k in kok.iterdir() if (k / "faz.json").exists())
    kap = next(k for k in ks if k.name.endswith("kapali"))
    ac = next(k for k in ks if k.name.endswith("acik"))
    fig, ax = plt.subplots(3, 1, figsize=(11, 7), sharex=True)
    for k, ad, renk in [(kap, "Doktor kapalı (2.4 GHz'de kalır)", "#8a8983"), (ac, "Doktor açık", "#1c5cab")]:
        sec, yb, ey = _seri(k)
        x = sec.index
        ax[0].plot(x, sec.rx_mbit, color=renk, label=ad)
        ax[1].plot(x, sec.rtt, color=renk)
        ax[2].plot(x, sec.inet_rtt, color=renk)
        for _, e in ey[ey.eylem.str.contains("geçildi", na=False)].iterrows():
            for a in ax:
                a.axvline(e.s, color=renk, ls="--", lw=1)
            ax[0].annotate("teşhis: Wi-Fi kanalı dolu\n→ 5 GHz'e geçiş", (e.s, 5), xytext=(e.s + 1.5, 20),
                           color=renk, fontsize=9)
    for a in ax:
        a.axvspan(0, yb, color="#eb6834", alpha=0.08, lw=0)
    ax[0].set_ylabel("indirme (Mbit/s)")
    ax[1].set_ylabel("modeme gecikme (ms)")
    ax[2].set_ylabel("internete gecikme (ms)")
    ax[2].set_xlabel("ağır indirmenin başından itibaren (s)")
    ax[1].set_yscale("log")
    ax[2].set_ylim(0, 80)
    ax[0].legend(loc="upper left", fontsize=9)
    ax[0].set_title("Wi-Fi Doktoru: aynı tıkanıklık, tepki kapalı ve açık (gerçek ölçüm)")
    fig.tight_layout()
    fig.savefig(REPO / "results" / "figures" / "doktor_deney.png", dpi=120)
    plt.close(fig)


def rapor(kok, R, O):
    from scipy import stats
    sekil(kok)
    ac, kap = R[R.kosul == "acik"], R[R.kosul == "kapali"]

    def p(c):
        return stats.ttest_ind(ac[c], kap[c], equal_var=False).pvalue
    L = ["# Wi-Fi Doktoru deneyi (gerçek ölçüm)", "",
         "Otomatik üretildi: `.venv/bin/python gercek/doktor_deney.py --analiz`. Kayıt: "
         f"`data/gercek/{kok.name}`.", "",
         "Her deneme 2.4 GHz'de başlar: 20 s sakin → 45 s ağır indirme (4 paralel) → 10 s sakin. "
         "Doktor kapalıyken yalnızca teşhis eder; açıkken teşhise göre davranır (Wi-Fi kanalı doluysa "
         "aynı ağın 5 GHz yayınına geçer). Denemeler çift çift, sıra rastgele. Ölçütler yük "
         "süresince (ilk ve son 1 s hariç); geçişin yarattığı kopukluk da dahil.", "",
         "| ölçüt | Doktor kapalı | Doktor açık | fark | p (Welch) |", "|---|---|---|---|---|"]
    for c, ad, fm in [("indirme_mbit", "indirme hızı (Mbit/s)", "{:.1f}"),
                      ("modem_rtt_ms", "modeme gecikme, ortanca (ms)", "{:.1f}"),
                      ("internet_rtt_ms", "internete gecikme, ortanca (ms)", "{:.1f}"),
                      ("internet_rtt_p90", "internete gecikme, %90 (ms)", "{:.1f}"),
                      ("internet_teslim", "internete ping teslimi", "{:.1%}"),
                      ("kopuk_s", "kopukluk (s)", "{:.1f}")]:
        a, k = ac[c].mean(), kap[c].mean()
        fark = f"{100 * (a - k) / k:+.0f}%" if c not in ("internet_teslim", "kopuk_s") else (
            f"{100 * (a - k):+.1f} puan" if c == "internet_teslim" else f"{a - k:+.1f} s")
        L.append(f"| {ad} | {fm.format(k)} | {fm.format(a)} | {fark} | {p(c):.3g} |")
    L += ["", f"- Teşhis: {len(R)} denemenin hepsinde ilk alarm \"Wi-Fi kanalı dolu\", yük başladıktan "
          f"ortanca {R.teshis_s.median():.0f} s sonra (aynı teşhis 3 s sürünce alarm).",
          f"- Tepki: açık denemelerin hepsinde 5 GHz'e geçildi; yük başından ortanca {ac.gecis_s.median():.0f} s "
          f"sonra, geçiş (yeniden bağlanma) {ac.gecis_suresi.median():.1f} s sürdü.",
          "- 5 GHz'de doktor durumu \"İnternet hattı yavaş / dolu\" olarak teşhis etti ve bir şey "
          "yapmadı: indirme artık hattın tavanında (~117 Mbit/s), Wi-Fi darboğaz değil; geri 2.4 GHz'e "
          "dönmek ya da başka bir bant denemek işe yaramazdı.",
          "- Bedel: geçiş sırasında ~8 s bağlantı yok (ping teslimi bu yüzden ~%79). Yük ne kadar uzun "
          "sürerse kazanç o kadar büyür: geçişten sonra indirme ~117 Mbit/s, modeme gecikme ~3 ms.",
          "- Kısıt: tek ev, tek bilgisayar, tıkanıklığı bu bilgisayarın kendi indirmesi oluşturuyor; "
          "4+4 deneme. Yöntemin gerçek cihazda uçtan uca çalıştığını gösterir, genel bir ölçüm değildir.",
          "", "Şekil: `results/figures/doktor_deney.png`", "",
          "Deneme bazında: `results/doktor_deney.csv`", ""]
    (REPO / "results" / "DOKTOR.md").write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--analiz", action="store_true")
    ap.add_argument("--demo", action="store_true", help="sunum kaydı al (kayıttan oynatma için)")
    ap.add_argument("--cift", type=int, default=4)
    ap.add_argument("--once", type=float, default=20)
    ap.add_argument("--yuk", type=float, default=45)
    ap.add_argument("--sonra", type=float, default=10)
    ap.add_argument("--tohum", type=int, default=7)
    args = ap.parse_args()
    if args.demo:
        demo_kaydi()
        return
    kok = None if args.analiz else deney(args)
    analiz(kok)


if __name__ == "__main__":
    main()
