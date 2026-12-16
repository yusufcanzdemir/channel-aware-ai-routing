"""Eğitilmiş teşhis modeliyle bir koşuyu saniye saniye yorumlar (panel ve konum değerlendirmesi).

Kullanım (komut satırı):
    python ml/teshis_infer.py data/teshis/grid__ai__55 -o /tmp/teshis.json

Döndürülen/yazılan JSON (sunum panelinin kullandığı biçim):
    classes : sınıf adları (Türkçe adlarıyla)
    t       : pencere zamanları (s)
    pred    : her an modelin teşhisi (sınıf numarası), prob: olasılıklar (yüzde)
    truth   : doğru cevap (etiket dosyası varsa)
    where   : her an teşhis edilen sorunun yeri (düğüm listesi), normalde boş
    alarms  : alarm günlüğü: aynı teşhis 2 ardışık pencere sürünce alarm durumu değişir
    links   : komşu linkler [a, b] ve link_q: her an linklerin iki yönlü ortalama teslim oranı
    node    : düğüm başına skorlar (busy, tx, snr, silent)
    events  : gerçek olaylar (varsa)
"""

import argparse
import json
import pickle
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import teshis_features as tf  # noqa: E402

MODELS = Path(__file__).resolve().parent / "models"


def load_model(name=None):
    """Seçilen (ya da adı verilen) teşhis modelini ve öznitelik listesini yükler."""
    meta = json.loads((MODELS / "teshis_secilen.json").read_text())
    name = name or meta["model"]
    with open(MODELS / f"teshis_{name}.pkl", "rb") as fh:
        model = pickle.load(fh)
    return model, meta["oznitelikler"], name


def localize(cls, k, sc):
    """Teşhis edilen sorunun yeri: t anındaki düğüm skorlarına göre basit kurallar.

    düğüm arızası : sessiz (rapor/yoklama göndermeyen) düğüm(ler)
    engel         : komşu linkleri en çok ölen düğüm (eşitlikte SNR'ı en çok düşen)
    jamming/girişim: kanal meşguliyeti tabanına göre belirgin artan düğümler
    tıkanıklık    : kendi gönderim süresi en yüksek düğümler (yükü taşıyanlar)
    """
    if cls == "nodefail":
        return [int(i) for i in np.where(sc["silent"][k] > 0)[0]]
    if cls == "obstacle":
        key = sc["dead"][k] - 0.01 * sc["snr"][k]
        return [int(np.argmax(key))]
    if cls in ("jamming", "interference"):
        return [int(i) for i in np.where(sc["busy"][k] > 0.2)[0]]
    if cls == "congestion":
        tx = sc["tx"][k]
        top = np.argsort(tx)[::-1][:3]
        return [int(i) for i in top if tx[i] > 0.08]
    return []


def diagnose(base, model=None, cols=None, smooth_k=1, alarm_n=2):
    """base: koşu dosyalarının ortak öneki (…/grid__ai__55). Panel JSON'unu döndürür."""
    if model is None:
        model, cols, _ = load_model()
    link, node, ev = tf.load_run(base)
    F = tf.window_features(link, node)
    times = F.index.to_numpy()
    proba = model.predict_proba(F[cols])
    order = [list(model.classes_).index(c) for c in tf.CLASSES]
    proba = proba[:, order]
    pred = proba.argmax(axis=1)
    if smooth_k > 1:
        # nedensel: son k olasılığın ortalaması
        cs = np.cumsum(np.vstack([np.zeros(proba.shape[1]), proba]), axis=0)
        lo = np.maximum(np.arange(len(proba)) - smooth_k + 1, 0)
        pred = ((cs[1:] - cs[lo]) / (np.arange(len(proba)) - lo + 1)[:, None]).argmax(axis=1)
    pred[times <= 30.0] = 0  # ısınma (trafik yok): teşhis yapılmaz

    _, sc = tf.node_scores(link, node)
    where = [localize(tf.CLASSES[p], k, sc) for k, p in enumerate(pred)]

    # Alarm: aynı teşhis alarm_n ardışık pencere sürünce (değerlendirmeyle aynı kural)
    state = tf.alarm_states(pred, alarm_n)
    alarms = []
    for k in range(1, len(pred)):
        if state[k] != state[k - 1]:
            cur = int(state[k])
            alarms.append({"t": float(times[k]), "cls": cur,
                           "p": int(round(100 * proba[k, cur])), "where": where[k]})

    # Komşu linkler (iki yönlü) ve her an kaliteleri
    n = int(max(link.tx.max(), link.rx.max(), node.node.max()) + 1)
    pdr = np.nan_to_num(tf._cube(link, "pdr", times, n))
    base_m = (times >= 2.0) & (times <= tf.BASE_END)
    nb = pdr[base_m].mean(axis=0) > tf.NEIGHBOR_PDR
    pairs = [(a, b) for a in range(n) for b in range(a + 1, n) if nb[a, b] or nb[b, a]]
    link_q = [[round(float((pdr[k, a, b] + pdr[k, b, a]) / 2), 2) for a, b in pairs]
              for k in range(len(times))]

    out = {
        "classes": tf.CLASSES,
        "classes_tr": [tf.CLASS_TR[c] for c in tf.CLASSES],
        "t": [float(x) for x in times],
        "pred": [int(x) for x in pred],
        "prob": [[int(round(100 * v)) for v in row] for row in proba],
        "where": where,
        "alarms": alarms,
        "links": [list(p) for p in pairs],
        "link_q": link_q,
        "node": {k: np.round(v, 2).tolist() for k, v in sc.items() if k != "dead"},
    }
    if ev is not None:
        y = tf.labels_for(times, ev)
        out["truth"] = [tf.CLASSES.index(c) for c in y]
        out["events"] = [{"type": e.type, "start": round(float(e.start), 1),
                          "end": round(float(e.end), 1),
                          "nodes": [int(x) for x in str(e.nodes).split(";") if x != "nan"]}
                         for _, e in ev.iterrows()]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base", help="koşu dosyalarının öneki (ör. data/teshis/grid__ai__55)")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--model", default=None)
    a = ap.parse_args()
    model, cols, name = load_model(a.model)
    res = diagnose(a.base, model, cols)
    res["model"] = name
    if a.out:
        Path(a.out).write_text(json.dumps(res, separators=(",", ":")))
    acc = np.mean(np.array(res["pred"]) == np.array(res.get("truth", res["pred"])))
    print(f"{len(res['t'])} pencere, {len(res['alarms'])} alarm, doğruluk %{100 * acc:.1f}")
    for al in res["alarms"]:
        print(f"  t={al['t']:6.1f}  {tf.CLASS_TR[tf.CLASSES[al['cls']]]:28s} %{al['p']:3d}"
              f"  yer: {al['where']}")


if __name__ == "__main__":
    main()
