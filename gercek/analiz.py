"""Gerçek Wi-Fi ölçümlerinin analizi (gercek/olcum.py kayıtları).

Üç soru:
  1. İmza: olaylar gerçek linkte nasıl görünüyor ve simülasyondakiyle aynı yönde mi?
     (sinyal değişimi, teslim oranı, gecikme artışı; simülasyon tarafı: teşhis verisinde
     olaydan etkilenen düğümün komşu linkleri, aynı linkin normal dönemine göre)
  2. Teşhis: gerçek ölçümlerden saniye saniye olay türü sınıflandırılabiliyor mu?
     (Gradient Boosting; bir bantta eğit → diğer bantta test, ayrıca adım bloklarıyla
     çapraz doğrulama). İki öznitelik seti: tam / verim hariç (tıkanıklığı bu bilgisayar
     kendisi oluşturduğu için kendi indirme hızı işi kolaylaştırır; verim hariç set yalnızca
     link ölçümlerine bakar).
  3. Zaman serisi şekilleri (olay aralıkları gölgeli).

Kullanım: .venv/bin/python gercek/analiz.py [oturum klasörleri...]  (varsayılan: hepsi)
Çıktı: results/GERCEK.md, results/gercek_*.csv, results/figures/gercek_*.png
"""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import confusion_matrix, f1_score
from sklearn.model_selection import GroupKFold

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ozellik import saniyelik  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
RES = REPO / "results"
FIG = RES / "figures"
ETIKET_TR = {"normal": "Normal", "engel": "Engel", "tikaniklik": "Tıkanıklık",
             "dugum_arizasi": "Düğüm arızası", "girisim": "Girişim"}
SIM_ESLE = {"normal": "normal", "engel": "obstacle", "tikaniklik": "congestion",
            "dugum_arizasi": "nodefail", "girisim": "interference"}
KENAR = 1  # adım sınırının iki yanında atılan saniye (etiket belirsiz)


# ---------------------------------------------------------------- gerçek veri
def oturum_oku(klasor):
    """Bir oturumu saniyelik tabloya çevirir."""
    k = Path(klasor)
    bilgi = json.load(open(k / "bilgi.json"))
    o = pd.read_csv(k / "olcum.csv")
    p = pd.read_csv(k / "ping.csv")
    p2 = pd.read_csv(k / "ping_inet.csv") if (k / "ping_inet.csv").exists() else None
    adim = pd.read_csv(k / "etiket.csv")
    t0 = o.t.min()
    sec = saniyelik(o, p, p2, t0)
    # etiket: saniyenin ortası hangi adımda
    sec["etiket"], sec["adim"] = "normal", -1
    orta = t0 + sec.index.values + 0.5
    for _, r in adim.iterrows():
        m = (orta >= r.baslangic) & (orta < r.bitis)
        sec.loc[m, "etiket"], sec.loc[m, "adim"] = r.etiket, r.adim
        sinir = (np.abs(orta - r.baslangic) < KENAR) | (np.abs(orta - r.bitis) < KENAR)
        sec.loc[sinir, "kenar"] = True
    sec["kenar"] = sec.get("kenar", False)
    sec["kenar"] = sec.kenar.fillna(False).astype(bool)
    # düğüm arızası adımı, bağlantı dönüp ping düzelince biter; sonrası "toparlanma" (dışarıda)
    for a in sec.loc[sec.etiket == "dugum_arizasi", "adim"].unique():
        m = (sec.adim == a)
        iyi = sec[m & (sec.bagli > 0.9) & (sec.ping_yanit >= 8)]
        kopuk = sec[m & (sec.bagli < 0.5)]
        if len(kopuk) and len(iyi[iyi.index > kopuk.index.min()]):
            donus = iyi[iyi.index > kopuk.index.min()].index.min()
            sec.loc[m & (sec.index >= donus), "etiket"] = "toparlanma"
    sec = sec[sec.etiket != "gecersiz"]
    bant = "2.4 GHz" if (bilgi.get("freq") or 0) < 3000 else "5 GHz"
    sec["oturum"], sec["bant"] = k.name, bant
    return sec.reset_index(), bilgi


def oznitelikler(sec):
    """Saniyelik ölçümler + 3 s'lik geçmiş + oturumun normal dönemine göre fark."""
    X = pd.DataFrame(index=sec.index)
    temel = ["bagli", "signal", "signal_std", "mcs", "tx_rate", "rx_rate", "beacon_kayip",
             "teslim", "rtt", "rtt_max", "rtt_std", "rx_mbit", "tx_mbit", "rx_pps"]
    for c in temel:
        X[c] = sec[c]
        X[c + "_ort3"] = sec[c].rolling(3, min_periods=1).mean()
    # oturumun normal dönemine göre (kullanılabilir: canlıda da ilk dakika normal kabul edilir)
    norm = sec[(sec.etiket == "normal") & ~sec.kenar]
    for c in ["signal", "rtt", "mcs", "tx_rate"]:
        X[c + "_fark"] = sec[c] - norm[c].median()
    X["rtt_oran"] = sec.rtt / norm.rtt.median()
    return X


VERIM = ("rx_mbit", "tx_mbit", "rx_pps")


# ---------------------------------------------------------------- simülasyon imzası
def sim_imza(n_seed=20):
    """Teşhis verisinde (ızgara, AODV, seed 1..n) olaydan etkilenen düğümlerin komşu
    linklerinde, aynı linkin normal dönemine göre değişim."""
    satirlar = []
    for seed in range(1, n_seed + 1):
        b = REPO / "data" / "teshis" / f"grid__aodv__{seed}"
        link = pd.read_csv(f"{b}.link.csv")
        ev = pd.read_csv(f"{b}.ev.csv")
        link = link[link.time > 30]
        # normal saniyeler: hiçbir olayın (±5 s) içinde değil
        olayda = np.zeros(len(link), bool)
        for _, e in ev.iterrows():
            olayda |= (link.time > e.start - 5).values & (link.time <= e.end + 5).values
        nrm = link[~olayda].groupby(["tx", "rx"]).agg(pdr0=("pdr", "mean"), snr0=("snr_db", "median"),
                                                     d0=("delay_ms", "median"))
        komsu = nrm[nrm.pdr0 > 0.5]
        for _, e in ev.iterrows():
            dugum = {int(x) for x in str(e.nodes).split(";")}
            if e.type == "obstacle":
                dugum = {int(str(e.nodes).split(";")[0])}
            m = (link.time > e.start + 1) & (link.time <= e.end)
            w = link[m].join(komsu, on=["tx", "rx"], how="inner")
            w = w[w.tx.isin(dugum) | w.rx.isin(dugum)]
            for _, r in w.iterrows():
                satirlar.append({"tur": e.type, "teslim": r.pdr, "teslim0": r.pdr0,
                                 "snr_fark": r.snr_db - r.snr0 if r.n_frames > 0 else np.nan,
                                 "gecikme_oran": r.delay_ms / r.d0 if r.recv > 0 and r.d0 > 0 else np.nan})
    S = pd.DataFrame(satirlar)
    return S.groupby("tur").agg(teslim=("teslim", "mean"), teslim0=("teslim0", "mean"),
                                snr_fark=("snr_fark", "median"),
                                gecikme_oran=("gecikme_oran", "median"))


def gercek_imza(D):
    satir = []
    for (bant, et), g in D[~D.kenar].groupby(["bant", "etiket"]):
        if et in ("toparlanma",):
            continue
        n = D[(D.bant == bant) & (D.etiket == "normal") & ~D.kenar]
        satir.append({"bant": bant, "etiket": et, "saniye": len(g), "teslim": g.teslim.mean(),
                      "sinyal_fark": (g.signal - n.signal.median()).median(),
                      "rtt_oran": (g.rtt / n.rtt.median()).median(),
                      "inet_rtt_oran": (g.inet_rtt / n.inet_rtt.median()).median(),
                      "inet_teslim": g.inet_teslim.mean(), "rtt_ms": g.rtt.median(),
                      "inet_rtt_ms": g.inet_rtt.median(),
                      "mcs": g.mcs.mean(), "indirme_mbit": g.rx_mbit.median(),
                      "bagli": g.bagli.mean()})
    return pd.DataFrame(satir)


# ---------------------------------------------------------------- teşhis
def model():
    return HistGradientBoostingClassifier(max_iter=200, learning_rate=0.1, random_state=1)


def degerlendir(D, X, sutunlar):
    """(a) bir bantta eğit → öbüründe test, (b) adım bloklarıyla 5 katlı çapraz doğrulama."""
    m = D.etiket.isin(["normal", "tikaniklik", "dugum_arizasi", "engel", "girisim"]) & ~D.kenar
    D, X = D[m], X.loc[m, sutunlar]
    siniflar = sorted(D.etiket.unique(), key=list(ETIKET_TR).index)
    sonuc = []
    bantlar = sorted(D.bant.unique())
    if len(bantlar) == 2:
        for egit in bantlar:
            test = [b for b in bantlar if b != egit][0]
            me, mt = D.bant == egit, D.bant == test
            clf = model().fit(X[me], D.etiket[me])
            p = clf.predict(X[mt])
            sonuc.append({"duzen": f"{egit} → {test}", "macro_f1": f1_score(D.etiket[mt], p, average="macro"),
                          "dogruluk": (p == D.etiket[mt]).mean(),
                          "cm": confusion_matrix(D.etiket[mt], p, labels=siniflar)})
    # blok: aynı adım (ve komşu normal) aynı katta kalsın
    grup = D.oturum + "_" + (D.adim // 2).astype(str)
    p = np.empty(len(D), object)
    for tr, te in GroupKFold(min(5, grup.nunique())).split(X, D.etiket, grup):
        p[te] = model().fit(X.iloc[tr], D.etiket.iloc[tr]).predict(X.iloc[te])
    sonuc.append({"duzen": "çapraz doğrulama (adım blokları)",
                  "macro_f1": f1_score(D.etiket, p, average="macro"), "dogruluk": (p == D.etiket).mean(),
                  "cm": confusion_matrix(D.etiket, p, labels=siniflar)})
    return sonuc, siniflar


# ---------------------------------------------------------------- şekil
RENK = {"engel": "#d62728", "tikaniklik": "#ff7f0e", "dugum_arizasi": "#7f7f7f",
        "girisim": "#9467bd", "toparlanma": "#c7c7c7"}


def zaman_sekli(sec, ad):
    fig, ax = plt.subplots(4, 1, figsize=(12, 7.5), sharex=True)
    x = sec.s
    ax[0].plot(x, sec.signal, lw=0.8)
    ax[0].set_ylabel("sinyal (dBm)")
    ax[1].plot(x, sec.rtt, lw=0.8)
    ax[1].set_ylabel("ping RTT (ms)")
    ax[1].set_yscale("log")
    ax[2].plot(x, sec.teslim * 100, lw=0.8)
    ax[2].set_ylabel("ping teslim (%)")
    ax[3].plot(x, sec.rx_mbit, lw=0.8)
    ax[3].set_ylabel("indirme (Mbit/s)")
    ax[3].set_xlabel("zaman (s)")
    for et, g in sec.groupby((sec.etiket != sec.etiket.shift()).cumsum()):
        e = g.etiket.iloc[0]
        if e in RENK:
            for a in ax:
                a.axvspan(g.s.min(), g.s.max() + 1, color=RENK[e], alpha=0.18, lw=0)
    from matplotlib.patches import Patch
    ax[0].legend(handles=[Patch(color=RENK[e], alpha=0.4, label=ETIKET_TR.get(e, "Toparlanma"))
                          for e in RENK if e in set(sec.etiket)], loc="lower left", ncol=4, fontsize=8)
    ax[0].set_title(f"Gerçek Wi-Fi ölçümü — {sec.bant.iloc[0]} ({ad})")
    fig.tight_layout()
    fig.savefig(FIG / f"gercek_zaman_{ad}.png", dpi=120)
    plt.close(fig)


def main():
    klasorler = sys.argv[1:] or sorted(str(p.parent) for p in (REPO / "data" / "gercek").glob("*/etiket.csv"))
    parcalar = []
    for k in klasorler:
        sec, bilgi = oturum_oku(k)
        if len(sec) < 60:
            continue
        parcalar.append((sec, oznitelikler(sec)))
        zaman_sekli(sec, Path(k).name)
    D = pd.concat([p[0] for p in parcalar], ignore_index=True)
    X = pd.concat([p[1] for p in parcalar], ignore_index=True)
    GI = gercek_imza(D)
    SI = sim_imza()
    GI.to_csv(RES / "gercek_imza.csv", index=False)

    tam = list(X.columns)
    verimsiz = [c for c in tam if not c.startswith(VERIM)]
    L = ["# Gerçek Wi-Fi ölçümleri", "",
         "Otomatik üretildi: `.venv/bin/python gercek/analiz.py`. Kayıt: `gercek/olcum.py` "
         "(10 Hz; sinyal, MCS/hız, beacon kaybı, ping RTT/teslim).", "",
         "Oturumlar: " + ", ".join(f"`{n}` ({b}, {len(g)} s)" for (n, b), g in D.groupby(["oturum", "bant"])),
         "", "## 1. Olay imzaları: gerçek ve simülasyon", "",
         "Gerçek: aynı bandın normal dönemine göre (ortanca). Simülasyon: teşhis verisi (ızgara, "
         "AODV, seed 1-20), olaydan etkilenen düğümün komşu linkleri, aynı linkin normal dönemine göre.",
         "", "| olay | ortam | teslim (%) | sinyal/SNR değişimi (dB) | gecikme oranı (×) |", "|---|---|---|---|---|"]
    for et in ["normal", "engel", "tikaniklik", "dugum_arizasi", "girisim"]:
        for _, r in GI[GI.etiket == et].iterrows():
            if r.bagli < 0.5:  # bağlantı yok: sinyal ve gecikme ölçülemez
                L.append(f"| {ETIKET_TR[et]} | gerçek, {r.bant} | {100 * r.teslim:.1f} | "
                         "ölçülemez (link yok) | ölçülemez |")
                continue
            L.append(f"| {ETIKET_TR[et]} | gerçek, {r.bant} | {100 * r.teslim:.1f} | "
                     f"{r.sinyal_fark:+.1f} | {r.rtt_oran:.2f} |")
        s = SIM_ESLE[et]
        if s == "nodefail":
            L.append(f"| {ETIKET_TR[et]} | simülasyon | 0.0 | ölçülemez (link yok) | ölçülemez |")
        elif s in SI.index:
            r = SI.loc[s]
            L.append(f"| {ETIKET_TR[et]} | simülasyon | {100 * r.teslim:.1f} (normalde {100 * r.teslim0:.1f}) | "
                     f"{r.snr_fark:+.1f} | {r.gecikme_oran:.2f} |")
    L += ["", "Notlar:",
          "- Olaylar bu bilgisayardan oluşturuldu: tıkanıklık = 4 paralel internet indirmesi, düğüm "
          "arızası = bu bilgisayarın Wi-Fi radyosu 15 s kapalı. Engel ve girişim fiziksel eylem "
          "istediği için bu oturumlarda yok (simülasyon satırları yalnızca karşılaştırma için).",
          "- Simülasyonda SNR yalnızca alınabilen çerçevelerden ölçülür; engelde çoğu çerçeve "
          "kaybolduğu için SNR düşüşü olduğundan küçük görünür (asıl iz teslim oranı).",
          "- Tıkanıklığın büyüklüğü darboğaza bağlı: 2.4 GHz'de darboğaz Wi-Fi'ın kendisi "
          "(RTT ×7-8, simülasyondakiyle aynı düzey), 5 GHz'de internet hattı (RTT ×2-3).",
          "- Tıkanıklıkta simülasyonda teslim düşer, gerçekte düşmez: simülasyondaki yoklamalar "
          "yayın (broadcast) çerçevesidir, MAC yeniden iletimi yoktur, çarpışınca kaybolur. Ping "
          "tek alıcılıdır (unicast), Wi-Fi yeniden dener; kayıp yerine gecikme artar. Gecikme "
          "artışı iki ortamda aynı düzeyde (gerçek 2.4 GHz ×7-8, simülasyon ×6).",
          "", "Gerçekte ölçülen ek bilgiler (ortanca):", "",
          "| bant | olay | saniye | MCS | indirme (Mbit/s) | bağlı (%) | modeme RTT (ms) | "
          "internete RTT (ms) | internet RTT oranı | internet teslim (%) |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for _, r in GI.iterrows():
        L.append(f"| {r.bant} | {ETIKET_TR[r.etiket]} | {r.saniye} | {r.mcs:.1f} | "
                 f"{r.indirme_mbit:.1f} | {100 * r.bagli:.0f} | {r.rtt_ms:.1f} | {r.inet_rtt_ms:.1f} | "
                 f"{r.inet_rtt_oran:.2f} | {100 * r.inet_teslim:.1f} |")

    L += ["", "## 2. Gerçek ölçümlerden teşhis (saniye saniye)", "",
          "Gradient Boosting, 1 s ölçümler + 3 s ortalama + oturumun normal dönemine göre fark. "
          f"Adım sınırındaki ±{KENAR} s ve düğüm arızası sonrası toparlanma dışarıda.", "",
          "| öznitelikler | düzen | macro F1 | doğruluk |", "|---|---|---|---|"]
    ozet = []
    for ad, sut in [("tam", tam), ("verim hariç", verimsiz)]:
        sonuc, siniflar = degerlendir(D, X, sut)
        for r in sonuc:
            L.append(f"| {ad} | {r['duzen']} | {r['macro_f1']:.3f} | {100 * r['dogruluk']:.1f}% |")
            ozet.append({"oznitelik": ad, "duzen": r["duzen"], "macro_f1": r["macro_f1"],
                         "dogruluk": r["dogruluk"]})
        if ad == "verim hariç":
            L += ["", f"Karışıklık matrisi (verim hariç, {sonuc[-1]['duzen']}; satır gerçek, sütun tahmin):", "",
                  "| | " + " | ".join(ETIKET_TR[c] for c in siniflar) + " |",
                  "|---" * (len(siniflar) + 1) + "|"]
            for c, row in zip(siniflar, sonuc[-1]["cm"]):
                L.append(f"| {ETIKET_TR[c]} | " + " | ".join(str(v) for v in row) + " |")
    L += ["", "Yorum: bir bantta eğitip öbüründe denemek, verim hariç öznitelikle başarısız: "
          "2.4 GHz'de eğitilen model 5 GHz'deki hafif RTT artışını (×2-3) tıkanıklık saymıyor, 5 GHz'de "
          "eğitilen model 2.4 GHz'in doğal RTT dalgalanmasını tıkanıklık sanıyor. İki bant birlikte "
          "eğitimde (çapraz doğrulama) macro F1 ~0.98. Simülasyondaki dersin aynısı: model, gördüğü "
          "koşullara genellenir; eğitim verisi çeşitli olmalı. Düğüm arızası her düzende "
          "neredeyse hatasız (link tamamen susuyor, simülasyondaki 'sessiz düğüm' imzası)."]
    pd.DataFrame(ozet).to_csv(RES / "gercek_teshis.csv", index=False)
    L += ["", "Şekiller: " + ", ".join(f"`results/figures/gercek_zaman_{n}.png`" for n in D.oturum.unique()), ""]
    (RES / "GERCEK.md").write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
