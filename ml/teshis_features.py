"""Arıza teşhisi için öznitelik çıkarma (eğitim, değerlendirme ve sunum paneli ortak kullanır).

Girdi: bir simülasyon koşusunun link ölçümleri (.link.csv) ve düğüm ölçümleri (.node.csv).
Çıktı: her ölçüm penceresi (1 s) için TÜM AĞI özetleyen bir öznitelik satırı.

Önemli kural: t anındaki öznitelikler yalnızca t anına kadar olan ölçümlerden hesaplanır
(kontrolcü geleceği göremez). "Normal seviye" (taban çizgisi) de ilk ısınma döneminden
(trafik başlamadan önce, olay yok) öğrenilir; gerçek bir ağda kurulumdan sonraki ilk
dakikalara karşılık gelir.

Öznitelik grupları:
  link   : komşu linklerin teslim oranı (ortalama, alt yüzdelik, ölü/düşmüş link oranı),
           SNR'ın kendi taban değerinden sapması, yoklama gecikmesi
  düğüm  : kanal meşguliyeti ve kendi gönderim süresi (ortalama, en büyük, yayılım),
           rapor göndermeyen (sessiz) düğüm sayısı
  mekân  : sorunun bir düğümde mi toplandığı (en kötü düğümün ölü link oranı, ikinci en
           kötüyle farkı), meşguliyetin kaç düğüme yayıldığı
  zaman  : son 3 s ortalaması ve 5 s önceye göre değişim (engel yavaş, arıza ani gelir)
"""

import numpy as np
import pandas as pd

# Sınıflar: 0 normal, sonra olay türleri (etiket dosyasındaki adlarla)
CLASSES = ["normal", "obstacle", "interference", "jamming", "nodefail", "congestion"]
CLASS_TR = {
    "normal": "Normal",
    "obstacle": "Engel (sinyal zayıflaması)",
    "interference": "Girişim",
    "jamming": "Jamming",
    "nodefail": "Düğüm arızası",
    "congestion": "Tıkanıklık",
}

BASE_END = 28.0  # taban çizgisi: [2, 28] s (trafik 30 s'de başlar; ilk pencere atlanır)
NEIGHBOR_PDR = 0.5  # taban döneminde ortalama teslim oranı bunun üstündeki linkler "komşu"


def load_run(base):
    """Bir koşunun dosyalarını okur: base + '.link.csv' / '.node.csv' / '.ev.csv'."""
    link = pd.read_csv(base + ".link.csv")
    node = pd.read_csv(base + ".node.csv")
    try:
        ev = pd.read_csv(base + ".ev.csv")
    except FileNotFoundError:
        ev = None
    return link, node, ev


def _cube(link, col, times, n):
    """Link ölçümlerini [zaman, tx, rx] dizisine çevirir (ölçüm yoksa NaN)."""
    arr = np.full((len(times), n, n), np.nan)
    ti = np.searchsorted(times, link["time"].to_numpy())
    arr[ti, link["tx"].to_numpy(), link["rx"].to_numpy()] = link[col].to_numpy()
    return arr


def window_features(link, node, n_nodes=None):
    """Her pencere için ağ düzeyinde öznitelik tablosu (index: time)."""
    times = np.sort(link["time"].unique())
    n = n_nodes or int(max(link["tx"].max(), link["rx"].max(), node["node"].max()) + 1)
    T = len(times)

    pdr = _cube(link, "pdr", times, n)
    sent = _cube(link, "sent", times, n)
    snr = _cube(link, "snr_db", times, n)
    delay = _cube(link, "delay_ms", times, n)
    # Kayıtta olmayan link-pencere: hiçbir şey duyulmadı demektir (teslim 0)
    pdr = np.where(np.isnan(pdr), 0.0, pdr)
    # Gönderen düğüm pencerede hiç yoklama göndermediyse (radyosu kapalı) teslim bilinmiyor
    tx_silent = np.nansum(np.nan_to_num(sent), axis=2) == 0  # [T, n] (o düğümün tüm linkleri)

    # Taban çizgisi: komşu linkler ve linklerin normal SNR'ı
    base = (times >= 2.0) & (times <= BASE_END)
    base_pdr = pdr[base].mean(axis=0)
    nb = base_pdr > NEIGHBOR_PDR  # [n, n] komşu link maskesi
    with np.errstate(all="ignore"):
        base_snr = np.nanmean(snr[base], axis=0)
    deg = nb.sum(axis=1) + nb.sum(axis=0)  # düğüm başına komşu link sayısı (giden + gelen)

    # Düğüm ölçümleri [zaman, düğüm]; rapor yoksa NaN
    busy = np.full((T, n), np.nan)
    txt = np.full((T, n), np.nan)
    ti = np.searchsorted(times, node["time"].to_numpy())
    ok = ti < T
    busy[ti[ok], node["node"].to_numpy()[ok]] = node["busy"].to_numpy()[ok]
    txt[ti[ok], node["node"].to_numpy()[ok]] = node["tx"].to_numpy()[ok]
    base_busy = np.nanmean(busy[base], axis=0)

    f = {}
    L = pdr[:, nb]  # [T, komşu link]
    f["pdr_mean"] = L.mean(axis=1)
    f["pdr_p10"] = np.percentile(L, 10, axis=1)
    f["dead_frac"] = (L < 0.2).mean(axis=1)
    f["drop_frac"] = (L < base_pdr[nb] - 0.3).mean(axis=1)

    snr_dev = snr[:, nb] - base_snr[nb]  # duyulmayan linkte NaN
    with np.errstate(all="ignore"):
        f["snr_dev_mean"] = np.nan_to_num(np.nanmean(snr_dev, axis=1))
        f["snr_dev_p10"] = np.nan_to_num(np.nanpercentile(snr_dev, 10, axis=1))
        f["snr_drop_frac"] = np.nansum(snr_dev < -3.0, axis=1) / nb.sum()
        # Duyulmayan komşu link oranı (çerçeve gelmedi: kopuk ya da kapalı)
        f["unheard_frac"] = np.isnan(snr[:, nb]).mean(axis=1)
        d = delay[:, nb]
        f["delay_med"] = np.log1p(np.nan_to_num(np.nanmedian(d, axis=1), nan=0.0))
        f["delay_p90"] = np.log1p(np.nan_to_num(np.nanpercentile(d, 90, axis=1), nan=0.0))

    # Mekân: düğüm başına (giden + gelen komşu linklerin) ölü oranı
    dead = (pdr < 0.2) & nb  # [T, n, n]
    node_dead = (dead.sum(axis=2) + dead.sum(axis=1)) / np.maximum(deg, 1)  # [T, n]
    srt = np.sort(node_dead, axis=1)
    f["node_dead_max"] = srt[:, -1]
    f["node_dead_gap"] = srt[:, -1] - srt[:, -2]  # tek düğümde mi toplanmış?
    f["node_dead_n50"] = (node_dead > 0.5).sum(axis=1)
    # Düğüm başına SNR sapması (en kötü düğüm): engelde bir düğümün linkleri birlikte düşer
    with np.errstate(all="ignore"):
        sd = np.where(nb, snr - base_snr, np.nan)
        node_snr = np.nanmean(np.concatenate([sd, sd.transpose(0, 2, 1)], axis=2), axis=2)
    f["node_snr_min"] = np.nan_to_num(np.nanmin(np.nan_to_num(node_snr, nan=0.0), axis=1))

    # Düğüm ölçümleri
    f["silent_nodes"] = np.isnan(busy).sum(axis=1)  # rapor göndermeyen düğüm
    f["tx_silent_nodes"] = (tx_silent & (deg > 0)).sum(axis=1)  # hiç yoklama yollamayan
    with np.errstate(all="ignore"):
        f["busy_mean"] = np.nan_to_num(np.nanmean(busy, axis=1))
        f["busy_max"] = np.nan_to_num(np.nanmax(busy, axis=1))
        f["busy_std"] = np.nan_to_num(np.nanstd(busy, axis=1))
        f["busy_excess_n"] = np.nansum(busy - base_busy > 0.2, axis=1)  # meşguliyeti artanlar
        f["tx_mean"] = np.nan_to_num(np.nanmean(txt, axis=1))
        f["tx_max"] = np.nan_to_num(np.nanmax(txt, axis=1))
        # Kanalın ne kadarı ağın KENDİ gönderimlerinden? (tıkanıklık: çok, jamming: az)
        f["busy_minus_tx"] = f["busy_mean"] - f["tx_mean"] * np.isfinite(busy).sum(axis=1) / n

    F = pd.DataFrame(f, index=pd.Index(times, name="time"))
    # Zaman: son 3 pencerenin ortalaması ve 5 pencere önceye göre değişim (geçmişe bakar)
    core = ["pdr_mean", "dead_frac", "snr_dev_mean", "node_snr_min", "node_dead_max",
            "busy_mean", "tx_mean", "delay_med", "unheard_frac"]
    for c in core:
        F[c + "_r3"] = F[c].rolling(3, min_periods=1).mean()
        F[c + "_d5"] = F[c] - F[c].shift(5).bfill()
    return F


def node_scores(link, node, n_nodes=None):
    """Konum bulma için düğüm başına skorlar (panel ve konum değerlendirmesi).

    Döndürür: times, dict(skor adı -> [T, n] dizi)
      dead : düğümün komşu linklerinin ölü oranı
      snr  : düğümün linklerinin ortalama SNR sapması (dB, negatif = kötüleşme)
      busy : kanal meşguliyetinin taban değere göre artışı
      tx   : kendi gönderim süresi
      silent: düğümden rapor/yoklama gelmiyor (1/0)
    """
    times = np.sort(link["time"].unique())
    n = n_nodes or int(max(link["tx"].max(), link["rx"].max(), node["node"].max()) + 1)
    T = len(times)
    pdr = np.nan_to_num(_cube(link, "pdr", times, n))
    snr = _cube(link, "snr_db", times, n)
    sent = np.nan_to_num(_cube(link, "sent", times, n))
    base = (times >= 2.0) & (times <= BASE_END)
    nb = pdr[base].mean(axis=0) > NEIGHBOR_PDR
    with np.errstate(all="ignore"):
        base_snr = np.nanmean(snr[base], axis=0)
    deg = np.maximum(nb.sum(axis=1) + nb.sum(axis=0), 1)
    dead = (pdr < 0.2) & nb
    s_dead = (dead.sum(axis=2) + dead.sum(axis=1)) / deg
    with np.errstate(all="ignore"):
        sd = np.where(nb, snr - base_snr, np.nan)
        s_snr = np.nan_to_num(np.nanmean(np.concatenate([sd, sd.transpose(0, 2, 1)], axis=2),
                                         axis=2))
    busy = np.full((T, n), np.nan)
    txt = np.full((T, n), np.nan)
    ti = np.searchsorted(times, node["time"].to_numpy())
    ok = ti < T
    busy[ti[ok], node["node"].to_numpy()[ok]] = node["busy"].to_numpy()[ok]
    txt[ti[ok], node["node"].to_numpy()[ok]] = node["tx"].to_numpy()[ok]
    with np.errstate(all="ignore"):
        base_busy = np.nanmean(busy[base], axis=0)
    silent = (np.isnan(busy) | (sent.sum(axis=2) == 0)).astype(float)
    return times, {
        "dead": s_dead,
        "snr": s_snr,
        "busy": np.nan_to_num(busy - base_busy),
        "tx": np.nan_to_num(txt),
        "silent": silent,
    }


def labels_for(times, ev):
    """Her pencere için doğru sınıf: pencerenin (t-1, t] yarısından fazlası olayın içindeyse."""
    y = np.array(["normal"] * len(times), dtype=object)
    if ev is None:
        return y
    mid = np.asarray(times) - 0.5
    for _, e in ev.iterrows():
        y[(mid > e.start) & (mid < e.end)] = e.type
    return y


def alarm_states(pred, n=2, normal=0):
    """Alarm mantığı: teşhis n ardışık pencere aynı kalınca alarm durumu ona geçer.

    pred: her pencerenin ham teşhisi (sınıf numarası ya da adı). Döndürür: her pencerede
    geçerli alarm durumu. n = 1 ham teşhisin kendisidir; n büyüdükçe tek pencerelik yanlış
    teşhisler bastırılır ama tespit n - 1 pencere gecikir. Normale dönüş de aynı kuralla.
    Panel (teshis_infer.py) ve değerlendirme (train_teshis.py) aynı fonksiyonu kullanır.
    """
    pred = list(pred)
    out = []
    cur = normal
    run = 0
    for k, p in enumerate(pred):
        run = run + 1 if k > 0 and p == pred[k - 1] else 1
        if p != cur and run >= n:
            cur = p
        out.append(cur)
    return np.array(out, dtype=object if isinstance(normal, str) else int)
