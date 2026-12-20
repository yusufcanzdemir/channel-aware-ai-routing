"""Gerçek Wi-Fi verisinde link kalitesi TAHMİNİ (simülasyondaki tahmin modelinin gerçek karşılığı).

Soru: Sonraki 3 saniyede link nasıl olacak? İki hedef:
  - teslim : modeme atılan pinglerin sonraki 3 s'de ne kadarı cevaplandı (simülasyondaki link
             teslim oranının gerçek karşılığı)
  - rtt    : modeme gecikmenin sonraki 3 s ortalaması (log ölçeğinde tahmin edilir, ms raporlanır)

Gecikme deneyi (simülasyondaki "kontrol gecikmesi"nin gerçek karşılığı): bilgi D saniye geç
geliyormuş gibi, t anına kadarki ölçümlerle t+D+1..t+D+3 tahmin edilir (D = 0, 1, 2, 3).

Yöntemler: son ölçüm, EWMA (α eğitim oturumlarında seçilir), son 5 s ortalaması, lineer model
(Ridge), Gradient Boosting (mutlak hata kaybıyla; karşılaştırma için kare hata kaybıyla da). Değerlendirme: oturum bazında dışarıda bırakma (her oturum bir kez
test, kalanlarla eğitim). Fark testi: 30 s'lik bloklarda mutlak hata farkı, eşli t-testi
(ardışık saniyeler birbirine benzediği için saniye saniye test etmek anlamlılığı şişirirdi).

Kullanım: .venv/bin/python gercek/tahmin.py
Çıktı: results/GERCEK_TAHMIN.md, results/gercek_tahmin.csv, results/figures/gercek_tahmin.png
"""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats  # noqa: E402
from sklearn.ensemble import HistGradientBoostingRegressor  # noqa: E402
from sklearn.impute import SimpleImputer  # noqa: E402
from sklearn.linear_model import Ridge  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ozellik import saniyelik  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
UFUK = 3                      # hedef: sonraki 3 saniyenin ortalaması (simülasyondaki h3)
GECIKMELER = [0, 1, 2, 3]     # bilginin kaç saniye geç geldiği
BLOK = 30                     # anlamlılık testi için blok uzunluğu (s)
RTT_KOPUK = 200.0             # hiç cevap gelmeyen saniyede gecikme yerine konan değer (ms)
# Girdi olarak kullanılan saniyelik ölçümler. İndirme hızı yok: tıkanıklığı kendi indirmemiz
# yarattığı için geleceği "söylerdi"; model yalnızca link ölçümlerine bakar.
TEMEL = ["teslim", "rtt", "rtt_max", "rtt_std", "signal", "signal_std", "mcs", "tx_rate",
         "rx_rate", "beacon_kayip", "bagli"]
YONTEMLER = ["Son ölçüm", "EWMA", "Son 5 s ortalaması", "Lineer model", "GB (kare hata)",
             "Gradient Boosting"]


def oturumlar():
    """Ölçüm oturumları (deney/demo/doktor kayıtları hariç) → saniyelik tablolar."""
    S = []
    for k in sorted((REPO / "data" / "gercek").glob("2026*/")):
        if not (k / "olcum.csv").exists() or not (k / "ping.csv").exists():
            continue
        bilgi = json.load(open(k / "bilgi.json"))
        o = pd.read_csv(k / "olcum.csv")
        p = pd.read_csv(k / "ping.csv")
        sec = saniyelik(o, p)
        if len(sec) < 120:
            continue
        sec = sec.reindex(range(sec.index.min(), sec.index.max() + 1))  # eksik saniye = boş
        sec["teslim"] = sec.teslim.fillna(0.0)
        sec["bagli"] = sec.bagli.fillna(0.0)
        # cevap yoksa gecikme bilinmiyor: "çok kötü" değeri (log ölçeğinde tahmin edilir)
        sec["rtt"] = sec.rtt.fillna(RTT_KOPUK)
        sec["rtt_max"] = sec.rtt_max.fillna(RTT_KOPUK)
        sec["log_rtt"] = np.log1p(sec.rtt)
        sec["oturum"] = k.name
        sec["bant"] = "2.4 GHz" if (bilgi.get("freq") or 0) < 3000 else "5 GHz"
        sec["protokol"] = bilgi.get("protokol", "")
        S.append(sec.reset_index().rename(columns={"index": "s"}))
    return S


def oznitelik(sec):
    """t anına kadarki ölçümler → girdi (son 5 saniyenin her biri, 5/10 s ortalama, eğilim)."""
    X = pd.DataFrame(index=sec.index)
    for c in TEMEL:
        v = sec[c].astype(float)
        if c in ("rtt", "rtt_max"):
            v = np.log1p(v)
        for g in range(5):
            X[f"{c}_l{g}"] = v.shift(g)
        X[f"{c}_ort5"] = v.rolling(5, min_periods=1).mean()
        X[f"{c}_ort10"] = v.rolling(10, min_periods=1).mean()
        X[f"{c}_egilim"] = v - v.shift(2)
    return X


def hedef(sec, kolon, D):
    """t+D+1 .. t+D+UFUK saniyelerinin ortalaması."""
    v = sec[kolon].astype(float)
    return v[::-1].rolling(UFUK).mean()[::-1].shift(-(D + 1))


def ewma(v, a):
    return v.ewm(alpha=a, adjust=False).mean()


def tablo(S, kolon, D):
    """Bütün oturumlar için girdi + hedef + basit tahminciler (aynı satırlar)."""
    P = []
    for sec in S:
        X = oznitelik(sec)
        v = sec[kolon].astype(float)
        T = pd.DataFrame({"oturum": sec.oturum, "bant": sec.bant, "s": sec.s,
                          "y": hedef(sec, kolon, D), "son": v, "ort5": v.rolling(5, min_periods=1).mean()})
        for a in np.arange(0.1, 1.0, 0.1):
            T[f"ewma_{a:.1f}"] = ewma(v, a)
        P.append(pd.concat([T, X], axis=1))
    P = pd.concat(P, ignore_index=True).dropna(subset=["y"])
    # Sinyal bazı bağlantılarda sürücüden gelmiyor (ör. 5 GHz/80 MHz Wi-Fi 6'da kart birleşik
    # sinyali 0 veriyor): bu girdiler 0 dBm sayılmasın, eksik kalsın. Diğer boşluklar (ilk
    # saniyelerin geçmişi) 0 ile dolar.
    sinyal = [c for c in P.columns if c.startswith("signal")]
    diger = [c for c in P.columns if c not in sinyal]
    P[diger] = P[diger].fillna(0.0)
    return P.reset_index(drop=True)


def degerlendir(S, kolon, D):
    P = tablo(S, kolon, D)
    xs = [c for c in P.columns if any(c.startswith(t + "_") for t in TEMEL)]
    tahmin = {m: np.zeros(len(P)) for m in YONTEMLER}
    alfalar = []
    for o in P.oturum.unique():
        te = (P.oturum == o).values
        tr = ~te
        # EWMA: α'yı eğitim oturumlarında en düşük mutlak hatayı verecek şekilde seç
        en_iyi = min((f"{a:.1f}" for a in np.arange(0.1, 1.0, 0.1)),
                     key=lambda a: np.abs(P.loc[tr, f"ewma_{a}"] - P.loc[tr, "y"]).mean())
        alfalar.append(float(en_iyi))
        tahmin["Son ölçüm"][te] = P.loc[te, "son"]
        tahmin["EWMA"][te] = P.loc[te, f"ewma_{en_iyi}"]
        tahmin["Son 5 s ortalaması"][te] = P.loc[te, "ort5"]
        # lineer model eksik değer alamaz: eksik sinyal, eğitim verisinin ortancasıyla dolar
        lin = make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), Ridge(alpha=1.0))
        lin.fit(P.loc[tr, xs], P.loc[tr, "y"])
        tahmin["Lineer model"][te] = lin.predict(P.loc[te, xs])
        # GB iki kayıpla: kare hata (ortalamaya çeker) ve mutlak hata (değerlendirme ölçütüyle
        # aynı; link sabitken son değere yakın kalır). Raporda ikisi de var.
        gb = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, random_state=1)
        gb.fit(P.loc[tr, xs], P.loc[tr, "y"])
        tahmin["GB (kare hata)"][te] = gb.predict(P.loc[te, xs])
        gb = HistGradientBoostingRegressor(loss="absolute_error", max_iter=200, learning_rate=0.05,
                                           random_state=1)
        gb.fit(P.loc[tr, xs], P.loc[tr, "y"])
        tahmin["Gradient Boosting"][te] = gb.predict(P.loc[te, xs])
    if kolon == "teslim":
        for m in YONTEMLER:
            tahmin[m] = np.clip(tahmin[m], 0, 1)
    return P, tahmin, alfalar


def hata(P, kolon, p):
    """Mutlak hata; gecikmede ms cinsinden (log ölçeğinden geri çevrilerek)."""
    if kolon == "log_rtt":
        return np.abs(np.expm1(p) - np.expm1(P.y.values))
    return np.abs(p - P.y.values)


def blok_testi(P, e1, e2):
    """30 s'lik bloklarda ortalama hata farkı (e1 − e2), eşli t-testi → (fark, p, blok sayısı)."""
    b = P.oturum + "_" + (P.s // BLOK).astype(str)
    d = pd.Series(e1 - e2).groupby(b.values).mean()
    t = stats.ttest_1samp(d, 0.0)
    return float(d.mean()), float(t.pvalue), int(len(d))


def main():
    S = oturumlar()
    print("oturumlar:", [(s.oturum.iloc[0], s.bant.iloc[0], s.protokol.iloc[0], len(s)) for s in S])
    satir = []
    for kolon, ad, birim in [("teslim", "teslim oranı", ""), ("log_rtt", "modeme gecikme", "ms")]:
        for D in GECIKMELER:
            P, tah, alfalar = degerlendir(S, kolon, D)
            e = {m: hata(P, kolon, tah[m]) for m in YONTEMLER}
            # değişim anları: hedef, son ölçümden belirgin farklı (asıl zor kısım)
            if kolon == "teslim":
                deg = np.abs(P.y.values - P.son.values) >= 0.1
            else:
                deg = np.abs(np.log(np.expm1(P.y.values) + 1e-3) - np.log(np.expm1(P.son.values) + 1e-3)) >= np.log(1.5)
            for m in YONTEMLER:
                fark, p, nb = blok_testi(P, e[m], e["Son ölçüm"])
                satir.append({"hedef": ad, "gecikme_s": D, "yontem": m, "MAE": e[m].mean(),
                              "MAE_degisim": e[m][deg].mean(), "son_olcume_gore": fark, "p": p,
                              "blok": nb, "n": len(P), "degisim_orani": deg.mean(),
                              "ewma_alfa": np.mean(alfalar)})
            print(f"{ad}, D={D}: " + ", ".join(f"{m} {e[m].mean():.4f}" for m in YONTEMLER))
    R = pd.DataFrame(satir)
    R.to_csv(REPO / "results" / "gercek_tahmin.csv", index=False, float_format="%.5f")
    rapor(R, S)
    sekil(R)


def rapor(R, S):
    def f(v, hedef):
        return f"{v:.3f}" if hedef == "teslim oranı" else f"{v:.2f}"

    L = ["# Gerçek Wi-Fi verisinde link kalitesi tahmini (otomatik: gercek/tahmin.py)", "",
         "Simülasyondaki tahmin modelinin gerçek karşılığı: sonraki 3 saniyede linkin teslim oranı "
         "(modeme ping) ve modeme gecikmesi. Oturum bazında dışarıda bırakma; fark testi 30 s'lik "
         "bloklarda eşli t-testi. Negatif fark = son ölçümden daha az hata.", "",
         "Oturumlar: " + ", ".join(f"{s.oturum.iloc[0]} ({s.bant.iloc[0]}, {s.protokol.iloc[0]}, "
                                   f"{len(s)} s)" for s in S), ""]
    for hedef_ad, birim in [("teslim oranı", "0-1"), ("modeme gecikme", "ms")]:
        L += [f"## Hedef: {hedef_ad} (mutlak hata, {birim})", "",
              "| Gecikme | " + " | ".join(YONTEMLER) + " | En iyi model − son ölçüm |",
              "|---" * (len(YONTEMLER) + 2) + "|"]
        for D in GECIKMELER:
            r = R[(R.hedef == hedef_ad) & (R.gecikme_s == D)].set_index("yontem")
            iyi = min(["Lineer model", "GB (kare hata)", "Gradient Boosting"], key=lambda m: r.loc[m, "MAE"])
            L.append(f"| {D} s | " + " | ".join(f(r.loc[m, "MAE"], hedef_ad) for m in YONTEMLER)
                     + f" | {iyi}: {r.loc[iyi, 'son_olcume_gore']:+.3f} (p {r.loc[iyi, 'p']:.3g}) |")
        L += ["", "Değişim anlarında (hedefin son ölçümden belirgin farklı olduğu saniyeler):", "",
              "| Gecikme | Değişim anı oranı | " + " | ".join(YONTEMLER) + " |",
              "|---" * (len(YONTEMLER) + 2) + "|"]
        for D in GECIKMELER:
            r = R[(R.hedef == hedef_ad) & (R.gecikme_s == D)].set_index("yontem")
            L.append(f"| {D} s | %{100 * r.degisim_orani.iloc[0]:.0f} | "
                     + " | ".join(f(r.loc[m, "MAE_degisim"], hedef_ad) for m in YONTEMLER) + " |")
        L.append("")
    L += ["Şekil: `results/figures/gercek_tahmin.png`", ""]
    (REPO / "results" / "GERCEK_TAHMIN.md").write_text("\n".join(L))
    print("\n".join(L))


def sekil(R):
    fig, axs = plt.subplots(1, 2, figsize=(11, 4))
    for ax, (hedef_ad, birim) in zip(axs, [("teslim oranı", "0-1"), ("modeme gecikme", "ms")]):
        for m, stil in [("Son ölçüm", "o-"), ("EWMA", "s--"), ("Lineer model", "^-"),
                        ("Gradient Boosting", "d-")]:
            r = R[(R.hedef == hedef_ad) & (R.yontem == m)].sort_values("gecikme_s")
            ax.plot(r.gecikme_s, r.MAE, stil, label=m)
        ax.set_xlabel("bilginin gecikmesi (s)")
        ax.set_ylabel(f"ortalama mutlak hata ({birim})")
        ax.set_title(f"Sonraki 3 s'nin {hedef_ad}")
        ax.set_xticks(GECIKMELER)
        ax.grid(alpha=0.3)
    axs[0].legend()
    fig.tight_layout()
    out = REPO / "results" / "figures" / "gercek_tahmin.png"
    fig.savefig(out, dpi=130)
    print("şekil:", out)


if __name__ == "__main__":
    main()
