"""Gerçek Wi-Fi ölçümlerinden saniyelik tablo ve model öznitelikleri.

Tek yerde tanımlı: eğitim (gercek/model.py, gercek/analiz.py) ve canlı ajan (gercek/doktor.py)
aynı fonksiyonları kullanır; böylece model canlıda eğitimde gördüğünün aynısını görür.
"""
import numpy as np
import pandas as pd

# Modelin kullandığı saniyelik ölçümler. İndirme hızı (rx_mbit vb.) bilerek YOK: tıkanıklığı
# kendi indirmemiz oluşturduğu için o, cevabı doğrudan söylerdi; model yalnızca link
# ölçümlerine (sinyal, hız/MCS, beacon, modeme ping) bakar.
MODEL_TEMEL = ["bagli", "signal", "signal_std", "mcs", "tx_rate", "rx_rate", "beacon_kayip",
               "teslim", "rtt", "rtt_max", "rtt_std"]


def _ping_ozet(p, t0, onek):
    q = p.copy()
    q["s"] = np.floor(q.t - t0).astype(int)
    g = q.groupby("s").agg(yanit=("rtt_ms", "count"), rtt=("rtt_ms", "median"),
                           rtt_max=("rtt_ms", "max"), rtt_std=("rtt_ms", "std"))
    g.columns = [onek + c for c in g.columns]
    return g


def saniyelik(o, p, p2=None, t0=None):
    """10 Hz ölçüm satırları (o) ve ping kayıtları (p: modem, p2: internet) → saniyelik tablo.
    o sütunları: t, bagli, signal, tx_mcs, tx_bitrate, rx_bitrate, rx_bytes, tx_bytes,
    beacon_loss, rx_packets. p/p2 sütunları: t, rtt_ms (kayıpta boş)."""
    t0 = o.t.min() if t0 is None else t0
    o = o.copy()
    o["s"] = np.floor(o.t - t0).astype(int)
    # bağlantı yeniden kurulurken kart bir iki kez geçersiz 0 dBm veriyor
    o.loc[o.signal >= 0, "signal"] = np.nan
    sec = o.groupby("s").agg(
        bagli=("bagli", "mean"), signal=("signal", "mean"), signal_std=("signal", "std"),
        mcs=("tx_mcs", "mean"), tx_rate=("tx_bitrate", "mean"), rx_rate=("rx_bitrate", "mean"),
        rx_bytes=("rx_bytes", "max"), tx_bytes=("tx_bytes", "max"),
        beacon_loss=("beacon_loss", "max"), rx_packets=("rx_packets", "max"))
    # sayaçlar: saniyelik artış (bağlantı kopunca sayaçlar sıfırlanabilir → negatifleri at)
    for c, yeni, olcek in [("rx_bytes", "rx_mbit", 8e-6), ("tx_bytes", "tx_mbit", 8e-6),
                           ("beacon_loss", "beacon_kayip", 1), ("rx_packets", "rx_pps", 1)]:
        d = sec[c].astype(float).diff()
        sec[yeni] = d.where(d >= 0) * olcek
        sec = sec.drop(columns=c)
    g = _ping_ozet(p, t0, "")
    g = g.rename(columns={"yanit": "ping_yanit"})
    sec = sec.join(g, how="left")
    sec["ping_yanit"] = sec.ping_yanit.fillna(0).clip(upper=10)
    sec["teslim"] = sec.ping_yanit / 10.0
    if p2 is not None and len(p2):
        sec = sec.join(_ping_ozet(p2, t0, "inet_"), how="left")
        sec["inet_yanit"] = sec.inet_yanit.fillna(0).clip(upper=10)
        sec["inet_teslim"] = sec.inet_yanit / 10.0
    else:
        for c in ["inet_yanit", "inet_rtt", "inet_rtt_max", "inet_rtt_std", "inet_teslim"]:
            sec[c] = np.nan
    return sec


def model_oznitelik(sec):
    """Saniyelik tablo → model girdisi: her ölçüm + son 3 saniyenin ortalaması."""
    X = pd.DataFrame(index=sec.index)
    for c in MODEL_TEMEL:
        X[c] = sec[c].astype(float)
        X[c + "_ort3"] = sec[c].astype(float).rolling(3, min_periods=1).mean()
    return X
