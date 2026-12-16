"""Teşhise göre tepki deneyinin analizi (scripts/tepki_deney.sh).

Her koşudan saniye saniye teslim kaydı (replay) ve olay listesi okunur. Teslim oranı olay
türü bazında hesaplanır: bir türün bütün olaylarının süresince (bitişten sonra 3 s
toparlanma dahil) gönderilen ve ulaşan paketler toplanır. Tepki yalnızca olay sürerken
devrededir; bütün koşunun teslim oranı bu etkiyi normal dönemlerle seyreltirdi.

Karşılaştırma: her tepki yapılandırması - tepkisiz AI (aynı seed'ler, eşli t-testi).

Çıktılar: results/TEPKI.md, results/tepki_olay.csv, results/figures/tepki_fark.png

Kullanım:  python analysis/tepki.py [--plane ideal|inband]
"""

import argparse
import glob
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

REPO = Path(__file__).resolve().parents[1]
RES = REPO / "results"
FIG = RES / "figures"
TYPES = ["obstacle", "interference", "jamming", "nodefail", "congestion"]
TYPE_TR = {"obstacle": "Engel", "interference": "Girişim", "jamming": "Jamming",
           "nodefail": "Düğüm arızası", "congestion": "Tıkanıklık", "normal": "Normal dönem",
           "tum": "Bütün koşu"}
CFG_TR = {"aodv": "AODV", "olsr": "OLSR", "ai": "AI (tepkisiz)",
          "ai_nodefail": "+ düğüm arızası tepkisi", "ai_obstacle": "+ engel tepkisi",
          "ai_interference": "+ girişim/jamming tepkisi", "ai_congestion": "+ tıkanıklık tepkisi",
          "ai_probe": "+ yoklama azaltma", "ai_all": "+ bütün tepkiler",
          "ai_secilen": "+ seçilmiş (arıza+girişim+yoklama)"}
RECOVERY = 3.0  # olay bitişinden sonra toparlanma payı (s)


def run_table(plane):
    """Koşu × olay türü teslim tablosu: config, seed, type, sent, recv."""
    rows = []
    dirs = [REPO / "data/tepki" / plane]
    if plane != "ideal":
        dirs.append(REPO / "data/tepki/ideal")  # AODV/OLSR sadece ideal klasöründe
    for d in dirs:
        for done in sorted(glob.glob(str(d / "*.done"))):
            base = done[:-5]
            name, seed = re.match(r".*/(\w+?)__(\d+)$", base).groups()
            if d.name != plane and name not in ("aodv", "olsr"):
                continue
            r = json.loads(Path(base + ".replay.json").read_text())
            t = np.asarray(r["times"], float)
            sent = np.asarray(r["sent"]).sum(axis=1)
            recv = np.asarray(r["recv"]).sum(axis=1)
            ev = pd.read_csv(base + ".ev.csv")
            traffic = t > 31.0  # trafik 30 s'de başlar
            in_event = np.zeros(len(t), bool)
            for typ in TYPES:
                m = np.zeros(len(t), bool)
                for _, e in ev[ev.type == typ].iterrows():
                    m |= (t - 0.5 > e.start) & (t - 0.5 < e.end + RECOVERY)
                in_event |= m
                rows.append({"config": name, "seed": int(seed), "type": typ,
                             "sent": sent[m].sum(), "recv": recv[m].sum()})
            for typ, m in (("normal", traffic & ~in_event), ("tum", traffic)):
                rows.append({"config": name, "seed": int(seed), "type": typ,
                             "sent": sent[m].sum(), "recv": recv[m].sum()})
    df = pd.DataFrame(rows)
    df["pdr"] = 100 * df.recv / df.sent.where(df.sent > 0)
    return df


def compare(df, base="ai"):
    """Her yapılandırma için tür bazında eşli fark (yapılandırma - base)."""
    piv = df.pivot_table(index=["type", "seed"], columns="config", values="pdr")
    out = []
    for typ in TYPES + ["normal", "tum"]:
        p = piv.loc[typ]
        for cfg in p.columns:
            if cfg == base:
                v = p[base].dropna()
                out.append({"type": typ, "config": cfg, "n": len(v), "pdr": v.mean(),
                            "fark": 0.0, "ci95": np.nan, "p": np.nan})
                continue
            pair = p[[base, cfg]].dropna()
            d = pair[cfg] - pair[base]
            if len(d) < 3:
                pv, ci = np.nan, np.nan
            else:
                pv = stats.ttest_rel(pair[cfg], pair[base]).pvalue
                ci = stats.t.ppf(0.975, len(d) - 1) * d.std(ddof=1) / np.sqrt(len(d))
            out.append({"type": typ, "config": cfg, "n": len(pair), "pdr": pair[cfg].mean(),
                        "fark": d.mean(), "ci95": ci, "p": pv})
    return pd.DataFrame(out)


def plot(C, path, plane):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    cfgs = [c for c in CFG_TR if c.startswith("ai_") and c in set(C.config)]
    types = TYPES + ["tum"]
    fig, ax = plt.subplots(figsize=(9, 4.2))
    w = 0.8 / len(cfgs)
    for i, c in enumerate(cfgs):
        g = C[C.config == c].set_index("type").reindex(types)
        x = np.arange(len(types)) + (i - (len(cfgs) - 1) / 2) * w
        ax.bar(x, g.fark, w, yerr=g.ci95, label=CFG_TR[c], capsize=2)
    ax.axhline(0, color="k", lw=0.8)
    ax.set_xticks(range(len(types)), [TYPE_TR[t] for t in types])
    ax.set_ylabel("Teslim oranı farkı (puan)\n(tepkili − tepkisiz AI)")
    ax.set_title(f"Teşhise göre tepki (kâhin teşhis, {plane} kontrol düzlemi), 95% GA",
                 fontsize=10)
    ax.legend(fontsize=8, ncol=2)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plane", default="ideal")
    a = ap.parse_args()
    df = run_table(a.plane)
    df.to_csv(RES / f"tepki_olay_{a.plane}.csv", index=False)
    C = compare(df)
    C.to_csv(RES / f"tepki_fark_{a.plane}.csv", index=False)
    FIG.mkdir(exist_ok=True)
    plot(C, FIG / f"tepki_fark_{a.plane}.png", a.plane)

    # Tablo: satır = yapılandırma, sütun = tür; hücre "PDR (fark, p)"
    def cell(r):
        if r.config == "ai" or np.isnan(r.p):
            return f"{r.pdr:.1f}"
        star = "*" if r.p < 0.05 else ""
        return f"{r.pdr:.1f} ({r.fark:+.1f}{star})"
    C["hucre"] = C.apply(cell, axis=1)
    T = C.pivot(index="config", columns="type", values="hucre")
    order = [c for c in CFG_TR if c in T.index]
    T = T.loc[order, TYPES + ["normal", "tum"]]
    seeds = df.groupby("config").seed.nunique().to_dict()
    lines = [f"# Teşhise göre tepki ({a.plane} kontrol düzlemi, kâhin teşhis)", "",
             "Otomatik üretildi: `python analysis/tepki.py`. Veri: `scripts/tepki_deney.sh`",
             f"(mixed senaryosu, 600 s, seed 101+; koşu sayısı: {seeds}).", "",
             "Hücre: o olay türünün sürdüğü saniyelerde (bitişten sonra 3 s dahil) teslim oranı;",
             "parantez içinde tepkisiz AI'ya göre ortalama eşli fark (puan), * : p < 0.05.", "",
             "| yöntem | " + " | ".join(TYPE_TR[t] for t in T.columns) + " |",
             "|---|" + "---|" * len(T.columns)]
    for cfg, r in T.iterrows():
        lines.append(f"| {CFG_TR[cfg]} | " + " | ".join(r.values) + " |")
    lines += ["", f"Şekil: `results/figures/tepki_fark_{a.plane}.png`", ""]
    (RES / f"TEPKI_{a.plane}.md").write_text("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
