"""Wi-Fi Doktoru teşhis modeli: gerçek ölçüm oturumlarından eğitilir.

Sınıflar: normal / tikaniklik / dugum_arizasi (gerçek veride oluşturabildiğimiz olaylar).
Girdi: gercek/ozellik.model_oznitelik (modeme ping + sinyal + hız/MCS + beacon; indirme hızı yok).
Değerlendirme: oturum bazında dışarıda bırakma (her oturum bir kez test, kalanlarla eğitim)
→ model hiç görmediği bir oturumda nasıl çalışıyor. Sonra bütün veriyle eğitip kaydeder.

Kullanım: .venv/bin/python gercek/model.py
Çıktı: ml/models/doktor_gb.pkl ({"model", "sutunlar", "siniflar"}), results/doktor_model.csv
"""
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import confusion_matrix, f1_score

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analiz import oturum_oku  # noqa: E402
from ozellik import model_oznitelik  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
SINIFLAR = ["normal", "tikaniklik", "dugum_arizasi"]
CIKTI = REPO / "ml" / "models" / "doktor_gb.pkl"


def yeni_model():
    return HistGradientBoostingClassifier(max_iter=200, learning_rate=0.1, random_state=1)


def veri():
    D, X = [], []
    for b in sorted((REPO / "data" / "gercek").glob("*/etiket.csv")):
        sec, bilgi = oturum_oku(b.parent)
        if bilgi.get("protokol") not in ("otomatik", "standart") or len(sec) < 120:
            continue
        x = model_oznitelik(sec)
        m = sec.etiket.isin(SINIFLAR) & ~sec.kenar
        D.append(sec[m])
        X.append(x[m])
    return pd.concat(D, ignore_index=True), pd.concat(X, ignore_index=True)


def main():
    D, X = veri()
    print("oturumlar:", D.groupby(["oturum", "bant"]).size().to_dict())
    satir = []
    tum_y, tum_p = [], []
    for o in D.oturum.unique():
        te = D.oturum == o
        clf = yeni_model().fit(X[~te], D.etiket[~te])
        p = clf.predict(X[te])
        f1 = f1_score(D.etiket[te], p, average="macro")
        satir.append({"test_oturumu": o, "bant": D.bant[te].iloc[0], "saniye": int(te.sum()),
                      "macro_f1": f1, "dogruluk": float((p == D.etiket[te]).mean())})
        tum_y += list(D.etiket[te])
        tum_p += list(p)
    R = pd.DataFrame(satir)
    R.to_csv(REPO / "results" / "doktor_model.csv", index=False)
    print(R.to_string(index=False))
    print("toplam macro F1:", round(f1_score(tum_y, tum_p, average="macro"), 3))
    print(pd.DataFrame(confusion_matrix(tum_y, tum_p, labels=SINIFLAR), index=SINIFLAR, columns=SINIFLAR))
    clf = yeni_model().fit(X, D.etiket)
    CIKTI.parent.mkdir(parents=True, exist_ok=True)
    pickle.dump({"model": clf, "sutunlar": list(X.columns), "siniflar": list(clf.classes_)},
                open(CIKTI, "wb"))
    print("kaydedildi:", CIKTI)


if __name__ == "__main__":
    main()
