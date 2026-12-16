"""Arıza teşhisi modelini eğitir ve değerlendirir.

Veri: data/teshis/ (scripts/make_teshis_data.sh). Her koşunun her saniyesi bir örnek:
girdi = ağ düzeyindeki öznitelikler (ml/teshis_features.py), çıktı = o an hangi olay var
(normal, engel, girişim, jamming, düğüm arızası, tıkanıklık).

Ayrım (aynı koşunun saniyeleri birbirine çok benzediği için KOŞU bazında):
  ızgara seed 1-40        : eğitim
  rastgele seed 21-50     : eğitim (sadece "karışık" eğitimde)
  ızgara 41-50 + rastgele 51-60 : doğrulama (model seçimi)
  ızgara seed 51-60       : test
  rastgele seed 1-20      : test (hiçbir eğitimde yok: yeni topolojilere genelleme)

İki eğitim düzeni:
  izgara  : sadece 4x4 ızgara (tek topoloji)
  karisik : ızgara + rastgele yerleşimli 20 düğümlük ağlar (çeşitli topoloji)

Karşılaştırılanlar:
  kural   : alan bilgisiyle yazılmış eşik kuralları; eşikler EĞİTİM verisinde aranarak en
            iyi hale getirilir ("modeli kural ile yapsam olmaz mı?" sorusunun cevabı)
  agac    : tek karar ağacı (derinlik 6): okunabilir, cihaza gömülmesi kolay
  lojistik: lojistik regresyon (doğrusal model)
  orman   : Random Forest (100 ağaç)
  gb      : Gradient Boosting (HistGradientBoosting)

Alarm: teşhis 2 ardışık pencere aynı kalınca (teshis_features.alarm_states). Olay metrikleri
alarm durumuyla hesaplanır; ayrıca alarm için beklenen pencere sayısının (1-5) yanlış alarm ve
tespit süresine etkisi ölçülür (çalışma noktası).

Çıktılar: results/TESHIS.md, results/teshis_*.csv, results/figures/teshis_*.png,
ml/models/teshis_<model>.pkl, ml/models/teshis_secilen.json

Kullanım:  python ml/train_teshis.py
"""

import argparse
import glob
import json
import pickle
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

sys.path.insert(0, str(Path(__file__).resolve().parent))
import teshis_features as tf  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data" / "teshis"
RES = REPO / "results"
FIG = RES / "figures"
MODELS = REPO / "ml" / "models"
WARMUP = 30.0      # trafik bu andan sonra başlar; öncesi örneklere katılmaz
ALARM_N = 2        # alarm için aynı teşhisin sürmesi gereken pencere sayısı
KEYS = ["topo", "routing", "seed"]


# ---------------------------------------------------------------------------
# Veri
# ---------------------------------------------------------------------------
def load_all(cache=True):
    """Bütün koşuların öznitelik + etiket tablosu (önbellekli)."""
    cache_file = DATA / "ozellikler.pkl"
    done = sorted(glob.glob(str(DATA / "*.done")))
    if cache and cache_file.exists():
        with open(cache_file, "rb") as fh:
            stored = pickle.load(fh)
        if stored["runs"] == done:
            return stored["df"], stored["events"]
    frames, events = [], []
    for d in done:
        base = d[: -len(".done")]
        topo, routing, seed = re.match(r".*/(\w+?)__(\w+?)__(\d+)$", base).groups()
        link, node, ev = tf.load_run(base)
        F = tf.window_features(link, node)
        F["y"] = tf.labels_for(F.index, ev)
        F["topo"], F["routing"], F["seed"] = topo, routing, int(seed)
        frames.append(F[F.index > WARMUP].reset_index())
        if ev is not None:
            events.append(ev.assign(topo=topo, routing=routing, seed=int(seed)))
    df = pd.concat(frames, ignore_index=True)
    ev = pd.concat(events, ignore_index=True)
    with open(cache_file, "wb") as fh:
        pickle.dump({"runs": done, "df": df, "events": ev}, fh)
    return df, ev


def split(df):
    grid, rnd, s = df.topo == "grid", df.topo == "random20", df.seed
    return {
        "egitim_izgara": df[grid & (s <= 40)],
        "egitim_rastgele": df[rnd & (s > 20) & (s <= 50)],
        "dogrulama": df[(grid & (s > 40) & (s <= 50)) | (rnd & (s > 50))],
        "test": df[grid & (s > 50)],
        "rastgele": df[rnd & (s <= 20)],
    }


def feature_cols(df):
    return [c for c in df.columns if c not in ("time", "y", "topo", "routing", "seed")]


# Kural tabanlı karşılaştırma yöntemi ayrı dosyada (kaydedilen model dışarıdan yüklenebilsin)
from teshis_kural import RuleDiagnoser  # noqa: E402

def make_models():
    return {
        "kural": RuleDiagnoser(),
        "agac": DecisionTreeClassifier(max_depth=6, class_weight="balanced", random_state=0),
        "lojistik": make_pipeline(StandardScaler(),
                                  LogisticRegression(max_iter=3000, class_weight="balanced")),
        # Yaprak en az 20 örnek: ilk denemede (3) model 74 MB'tı, başarı aynı kalıyor
        "orman": RandomForestClassifier(n_estimators=100, min_samples_leaf=20,
                                        class_weight="balanced", n_jobs=-1, random_state=0),
        "gb": HistGradientBoostingClassifier(max_iter=300, learning_rate=0.1,
                                             class_weight="balanced", random_state=0),
    }


# ---------------------------------------------------------------------------
# Değerlendirme
# ---------------------------------------------------------------------------
def run_alarms(part, pred, n):
    """Her koşu için ayrı ayrı alarm durumu (koşular arasında durum taşınmaz)."""
    out = np.empty(len(part), dtype=object)
    p = pd.Series(np.asarray(pred, dtype=object), index=part.index)
    for _, g in part.groupby(KEYS, sort=False):
        idx = g.sort_values("time").index
        out[part.index.get_indexer(idx)] = tf.alarm_states(p.loc[idx].tolist(), n, "normal")
    return out


def event_metrics(part, alarm, events):
    """Olay düzeyinde: tespit oranı, tespit gecikmesi, normal dönemde yanlış alarm.

    Tespit: olay süresince (bitişten sonra 2 s tolerans) alarm durumu doğru türe geçti.
    Gecikme: olay başlangıcından alarmın doğru türe geçtiği pencerenin sonuna kadar.
    Yanlış alarm: normal dönemde alarm durumunun normalden çıktığı an (saatte kaç kez).
    Olay bitişinden sonraki 5 s sayılmaz: ağ toparlanıyor (rotalar yenileniyor, kuyruklar
    boşalıyor), bu sürede "hâlâ sorun var" demek yanlış alarm değildir.
    """
    part = part.assign(alarm=alarm)
    rows, onsets, n_normal = [], 0, 0
    for key, g in part.groupby(KEYS):
        g = g.sort_values("time")
        t, a, y = g.time.to_numpy(), g.alarm.to_numpy(), g.y.to_numpy()
        evs = events[(events.topo == key[0]) & (events.routing == key[1])
                     & (events.seed == key[2])]
        recovery = np.zeros(len(t), bool)
        for _, e in evs.iterrows():
            m = (t - 0.5 > e.start) & (t - 0.5 < e.end + 2.0)
            hit = np.where(a[m] == e.type)[0]
            rows.append({"type": e.type, "detected": len(hit) > 0,
                         "delay": t[m][hit[0]] - e.start if len(hit) else np.nan})
            recovery |= (t - 0.5 >= e.end) & (t - 0.5 < e.end + 5.0)
        normal = (y == "normal") & ~recovery
        alarm_on = a != "normal"
        start = alarm_on & ~np.r_[False, alarm_on[:-1]]
        onsets += (start & normal).sum()
        n_normal += normal.sum()
    return pd.DataFrame(rows), onsets / (n_normal / 3600.0)


def localization_eval(model, cols, bases):
    """Yer bulma: teşhis DOĞRU olan pencerelerde, bulunan yer gerçek olayla örtüşüyor mu?

    düğüm arızası / engel: bulunan ilk düğüm, olayın düğümü mü (isabet oranı)
    jamming / girişim / tıkanıklık: bulunan düğüm kümesi ile etkilenen küme arasındaki
    Jaccard benzerliği (kesişim / birleşim)
    """
    import teshis_infer
    rows = []
    for base in bases:
        res = teshis_infer.diagnose(base, model, cols)
        t = np.asarray(res["t"])
        for e in res.get("events", []):
            c = tf.CLASSES.index(e["type"])
            m = (t - 0.5 > e["start"]) & (t - 0.5 < e["end"])
            for k in np.where(m)[0]:
                if res["pred"][k] != c:
                    continue
                w = res["where"][k]
                if e["type"] in ("nodefail", "obstacle"):
                    score = float(len(w) > 0 and w[0] == e["nodes"][0])
                else:
                    a, b = set(w), set(e["nodes"])
                    score = len(a & b) / max(len(a | b), 1)
                rows.append({"topo": "rastgele" if "random" in base else "izgara",
                             "type": e["type"], "score": score})
    return pd.DataFrame(rows).groupby(["topo", "type"]).score.mean().unstack(0)


def plot_confusion(y, p, title, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    cm = confusion_matrix(y, p, labels=tf.CLASSES, normalize="true")
    fig, ax = plt.subplots(figsize=(6.4, 5.4))
    ax.imshow(cm, cmap="Blues", vmin=0, vmax=1)
    lab = [tf.CLASS_TR[c].split(" (")[0] for c in tf.CLASSES]
    ax.set_xticks(range(len(lab)), lab, rotation=35, ha="right")
    ax.set_yticks(range(len(lab)), lab)
    ax.set_xlabel("Modelin teşhisi")
    ax.set_ylabel("Gerçek durum")
    for i in range(len(lab)):
        for j in range(len(lab)):
            ax.text(j, i, f"{100 * cm[i, j]:.0f}", ha="center", va="center",
                    color="white" if cm[i, j] > 0.5 else "black", fontsize=9)
    ax.set_title(title, fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_tradeoff(T, path):
    """Çalışma noktası: alarm için beklenen pencere sayısı -> yanlış alarm ve gecikme."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    for (veri, model), g in T.groupby(["veri", "model"]):
        ax.plot(g.tespit_gecikmesi_s, g.yanlis_alarm_saat, marker="o",
                label=f"{model} — {veri}", ls="-" if model != "kural" else "--")
        for _, r in g.iterrows():
            ax.annotate(f"N={int(r.N)}", (r.tespit_gecikmesi_s, r.yanlis_alarm_saat),
                        textcoords="offset points", xytext=(4, 4), fontsize=8)
    ax.set_xlabel("Ortanca tespit süresi (s)")
    ax.set_ylabel("Yanlış alarm (saatte)")
    ax.set_yscale("log")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8)
    ax.set_title("Alarm için N ardışık aynı teşhis: hız ↔ yanlış alarm", fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


# ---------------------------------------------------------------------------
# Ana akış
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-cache", action="store_true")
    args = ap.parse_args()
    t0 = time.time()
    df, events = load_all(cache=not args.no_cache)
    parts = split(df)
    cols = feature_cols(df)
    print(f"{len(df)} örnek, {len(cols)} öznitelik, "
          + ", ".join(f"{k}: {len(v)}" for k, v in parts.items())
          + f"  ({time.time() - t0:.0f} s)")
    trainsets = {
        "izgara": parts["egitim_izgara"],
        "karisik": pd.concat([parts["egitim_izgara"], parts["egitim_rastgele"]]),
    }
    evalsets = {k: parts[k] for k in ("dogrulama", "test", "rastgele")}

    MODELS.mkdir(parents=True, exist_ok=True)
    RES.mkdir(exist_ok=True)
    FIG.mkdir(exist_ok=True)
    rows, fitted, raw_preds, info = [], {}, {}, {}
    for tname, tr in trainsets.items():
        for name, m in make_models().items():
            t = time.time()
            m.fit(tr[cols], tr.y)
            fit_s = time.time() - t
            blob = pickle.dumps(m)
            x1 = parts["test"][cols].iloc[:1]
            t = time.time()
            for _ in range(100):
                m.predict(x1)
            info[(name, tname)] = {"boyut_kb": len(blob) / 1024,
                                   "tahmin_ms": (time.time() - t) / 100 * 1000}
            (MODELS / f"teshis_{name}_{tname}.pkl").write_bytes(blob)
            fitted[(name, tname)] = m
            for vname, part in evalsets.items():
                p = np.asarray(m.predict(part[cols]), dtype=object)
                raw_preds[(name, tname, vname)] = p
                ev, fa = event_metrics(part, run_alarms(part, p, ALARM_N), events)
                rows.append({
                    "model": name, "egitim": tname, "veri": vname,
                    "dogruluk": accuracy_score(part.y, p),
                    "macro_f1": f1_score(part.y, p, average="macro"),
                    "olay_tespit": ev.detected.mean(),
                    "tespit_gecikmesi_s": ev.delay.median(),
                    "yanlis_alarm_saat": fa,
                    **info[(name, tname)],
                })
            print(f"  {name:9s} [{tname}] eğitildi ({fit_s:.1f} s)")
    R = pd.DataFrame(rows)
    R.to_csv(RES / "teshis_ozet.csv", index=False)

    # Seçilen model: karışık eğitimli makine öğrenmesi modelleri arasında doğrulamada en iyi
    val = R[(R.veri == "dogrulama") & (R.egitim == "karisik") & (R.model != "kural")]
    best = val.set_index("model").macro_f1.idxmax()
    best_key = (best, "karisik")
    (MODELS / f"teshis_{best}.pkl").write_bytes(pickle.dumps(fitted[best_key]))
    with open(MODELS / "teshis_secilen.json", "w") as fh:
        json.dump({"model": best, "egitim": "karisik", "alarm_n": ALARM_N,
                   "oznitelikler": cols, "siniflar": tf.CLASSES}, fh, indent=1)

    # Sınıf bazında sonuçlar (alarm durumuyla) ve karmaşıklık matrisleri (ham teşhis)
    per_class = []
    for (name, tname, vname), p in raw_preds.items():
        if vname == "dogrulama":
            continue
        part = evalsets[vname]
        ev, _ = event_metrics(part, run_alarms(part, p, ALARM_N), events)
        f1 = f1_score(part.y, p, labels=tf.CLASSES, average=None)
        for c, v in zip(tf.CLASSES, f1):
            d = ev[ev.type == c]
            per_class.append({"model": name, "egitim": tname, "veri": vname, "sinif": c,
                              "f1": v,
                              "olay_tespit": d.detected.mean() if len(d) else np.nan,
                              "gecikme_s": d.delay.median() if len(d) else np.nan})
    PC = pd.DataFrame(per_class)
    PC.to_csv(RES / "teshis_sinif.csv", index=False)
    for name in ("kural", best):
        for tname in trainsets:
            for vname in ("test", "rastgele"):
                plot_confusion(evalsets[vname].y, raw_preds[(name, tname, vname)],
                               f"{name} ({tname} eğitim) — {vname} test",
                               FIG / f"teshis_cm_{name}_{tname}_{vname}.png")

    # Çalışma noktası: alarm için N = 1..5 pencere (seçilen model ve kural, karışık eğitim)
    trade = []
    for name in ("kural", best):
        for vname in ("test", "rastgele"):
            part, p = evalsets[vname], raw_preds[(name, "karisik", vname)]
            for n in range(1, 6):
                ev, fa = event_metrics(part, run_alarms(part, p, n), events)
                trade.append({"model": name, "veri": vname, "N": n,
                              "olay_tespit": ev.detected.mean(),
                              "tespit_gecikmesi_s": ev.delay.median(),
                              "yanlis_alarm_saat": fa})
    TR = pd.DataFrame(trade)
    TR.to_csv(RES / "teshis_alarm_n.csv", index=False)
    plot_tradeoff(TR, FIG / "teshis_alarm_n.png")

    # Öznitelik önemi (seçilen model, doğrulama verisinde permütasyon)
    v = evalsets["dogrulama"]
    imp = permutation_importance(fitted[best_key], v[cols], v.y, scoring="f1_macro",
                                 n_repeats=3, random_state=0, n_jobs=-1)
    I = pd.Series(imp.importances_mean, index=cols).sort_values(ascending=False)
    I.to_csv(RES / "teshis_oznitelik_onemi.csv", header=["onem"])

    # Yönlendirme yöntemine göre (test): model AODV/OLSR/AI altında aynı başarıda mı?
    part, p = evalsets["test"], raw_preds[(best, "karisik", "test")]
    by_routing = {r: f1_score(part.y[part.routing == r], p[(part.routing == r).to_numpy()],
                              average="macro") for r in sorted(part.routing.unique())}

    # Yer bulma (seçilen model; ızgara test ve rastgele test koşuları)
    bases = [str(DATA / f"grid__{r}__{s}") for r in sorted(df.routing.unique())
             for s in range(51, 61) if (DATA / f"grid__{r}__{s}.done").exists()]
    bases += [str(DATA / f"random20__aodv__{s}") for s in range(1, 21)
              if (DATA / f"random20__aodv__{s}.done").exists()]
    LOC = localization_eval(fitted[best_key], cols, bases)
    LOC.to_csv(RES / "teshis_yer.csv")

    write_report(R, PC, TR, I, best, by_routing, len(df), len(cols), events, LOC)
    pd.set_option("display.width", 220)
    show = R[R.veri != "dogrulama"].drop(columns=["boyut_kb", "tahmin_ms"])
    print(show.round(3).to_string(index=False))
    print("Seçilen model:", best, "(karışık eğitim)")
    print(f"Toplam {time.time() - t0:.0f} s")


def write_report(R, PC, TR, I, best, by_routing, n, ncol, events, LOC):
    """results/TESHIS.md: otomatik sonuç özeti."""
    def tbl(df):
        cols = list(df.columns)
        out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        for _, r in df.iterrows():
            out.append("| " + " | ".join(
                f"{r[c]:g}" if isinstance(r[c], (float, np.floating)) else str(r[c])
                for c in cols) + " |")
        return "\n".join(out)

    def pct(df, cols):
        df = df.copy()
        for c in cols:
            df[c] = (100 * df[c]).round(1)
        return df

    show = pct(R[R.veri != "dogrulama"], ["dogruluk", "macro_f1", "olay_tespit"])
    show["tespit_gecikmesi_s"] = show.tespit_gecikmesi_s.round(1)
    show["yanlis_alarm_saat"] = show.yanlis_alarm_saat.round(1)
    show["boyut_kb"] = show.boyut_kb.round(0)
    show["tahmin_ms"] = show.tahmin_ms.round(2)
    show = show.sort_values(["veri", "egitim", "model"], ascending=[False, True, True])
    pc = PC[PC.model.isin(["kural", best]) & (PC.egitim == "karisik")]
    pc = pct(pc, ["f1", "olay_tespit"])
    pc["gecikme_s"] = pc.gecikme_s.round(1)
    tr = pct(TR, ["olay_tespit"])
    tr["tespit_gecikmesi_s"] = tr.tespit_gecikmesi_s.round(1)
    tr["yanlis_alarm_saat"] = tr.yanlis_alarm_saat.round(1)
    n_ev = events.groupby("topo").size().to_dict()
    lines = [
        "# Arıza teşhisi sonuçları",
        "",
        "Otomatik üretildi: `python ml/train_teshis.py`. Veri: `scripts/make_teshis_data.sh`",
        "(`--scenario=mixed`, 600 s koşular).",
        "",
        f"- {n} örnek (saniye), {ncol} öznitelik; olay sayısı: {n_ev}",
        "- Ayrım koşu bazında. Eğitim: ızgara seed 1-40 (+ karışık eğitimde rastgele 21-50);",
        "  doğrulama: ızgara 41-50 + rastgele 51-60; test: ızgara 51-60 ve rastgele 1-20",
        "  (rastgele 1-20 hiçbir eğitimde yok)",
        "- `dogruluk`, `macro_f1`: her saniyenin ham teşhisi. Olay metrikleri alarm durumuyla:",
        f"  alarm, aynı teşhis {ALARM_N} ardışık pencere sürünce verilir. Olay tespiti: olay",
        "  süresince (bitişten sonra 2 s tolerans) alarm doğru türe geçti. Yanlış alarm: normal",
        "  dönemde alarmın başladığı an, saatte (olay bitişinden sonraki 5 s toparlanma hariç).",
        "",
        "## Model karşılaştırması",
        "",
        tbl(show[["model", "egitim", "veri", "dogruluk", "macro_f1", "olay_tespit",
                  "tespit_gecikmesi_s", "yanlis_alarm_saat", "boyut_kb", "tahmin_ms"]]),
        "",
        f"Doğrulamada seçilen model (karışık eğitim): **{best}**",
        "",
        "## Sınıf bazında (karışık eğitim; kural ve seçilen model)",
        "",
        tbl(pc[["model", "veri", "sinif", "f1", "olay_tespit", "gecikme_s"]]),
        "",
        "## Alarm için beklenen pencere sayısı (çalışma noktası, karışık eğitim)",
        "",
        "N = 1: her saniyenin ham teşhisi alarm. N büyüdükçe yanlış alarm azalır, tespit gecikir.",
        "",
        tbl(tr[["model", "veri", "N", "olay_tespit", "tespit_gecikmesi_s",
                "yanlis_alarm_saat"]]),
        "",
        "Şekil: `results/figures/teshis_alarm_n.png`",
        "",
        "## Yönlendirme yöntemine göre (seçilen model, ızgara test, macro F1)",
        "",
        ", ".join(f"{k}: {100 * v:.1f}" for k, v in by_routing.items()),
        "",
        "## Yer bulma (seçilen model, teşhisin doğru olduğu pencereler)",
        "",
        "Düğüm arızası / engel: doğru düğüm oranı. Jamming / girişim / tıkanıklık: bulunan ve",
        "gerçek etkilenen düğüm kümelerinin Jaccard benzerliği (tıkanıklıkta gerçek küme = arka",
        "plan akışlarının uçları; bulunan = yükü taşıyan düğümler, tanım gereği kısmen örtüşür).",
        "",
        tbl((100 * LOC).round(1).reset_index().rename(columns={"type": "sinif"})),
        "",
        "## En önemli 12 öznitelik (permütasyon önemi, doğrulama)",
        "",
        tbl(I.head(12).round(4).rename("onem").reset_index().rename(
            columns={"index": "oznitelik"})),
        "",
        "Karmaşıklık matrisleri: `results/figures/teshis_cm_*.png`",
        "",
    ]
    (RES / "TESHIS.md").write_text("\n".join(lines))


if __name__ == "__main__":
    main()
