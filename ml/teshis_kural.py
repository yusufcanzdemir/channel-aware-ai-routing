"""Arıza teşhisi için kural tabanlı karşılaştırma yöntemi (ml/train_teshis.py kullanır)."""

import numpy as np
from sklearn.metrics import f1_score


class RuleDiagnoser:
    """Alan bilgisiyle yazılmış eşik kuralları (sıra önemlidir):

    1. Bir düğümden rapor gelmiyorsa                -> düğüm arızası
    2. Kanal çok meşgul ve ağ kendisi az gönderiyor -> jamming
    3. Kanal meşgul ve ağın kendi gönderimi yüksek  -> tıkanıklık
    4. Kanal meşgul                                 -> girişim
    5. Bir düğümün linkleri ölü ve SNR düşmüş       -> engel
    6. Hiçbiri                                      -> normal
    Eşikler eğitim verisinde rastgele aramayla seçilir (macro F1 en yüksek).
    """

    names = ["j_busy", "j_tx", "c_busy", "c_tx", "i_busy", "o_dead", "o_snr"]
    ranges = [(0.3, 0.9), (0.0, 0.1), (0.2, 0.7), (0.04, 0.2), (0.15, 0.6), (0.2, 1.0),
              (-10.0, 0.0)]

    def __init__(self, th=None):
        self.th = th

    def predict(self, X):
        t = dict(zip(self.names, self.th))
        b, tx = X["busy_mean"].to_numpy(), X["tx_mean"].to_numpy()
        y = np.array(["normal"] * len(X), dtype=object)
        obst = (X["node_dead_max"].to_numpy() > t["o_dead"]) & (
            X["node_snr_min"].to_numpy() < t["o_snr"])
        y[obst] = "obstacle"
        y[b > t["i_busy"]] = "interference"
        y[(b > t["c_busy"]) & (tx > t["c_tx"])] = "congestion"
        y[(b > t["j_busy"]) & (tx < t["j_tx"])] = "jamming"
        y[X["silent_nodes"].to_numpy() >= 1] = "nodefail"
        return y

    def fit(self, X, y, n_iter=1500, seed=0, passes=3, grid=41):
        """1) Rastgele arama: n_iter aday eşik kümesi. 2) İnceltme: her eşik sırayla kendi
        aralığında `grid` değerle denenir, diğerleri sabit; `passes` tur (koordinat iniş).
        İlk sürümde sadece rastgele arama vardı ve iki farklı eğitim setinde aynı aday
        seçiliyordu: arama kaba kalıyor, kurala haksızlık oluyordu."""
        rng = np.random.default_rng(seed)
        score = lambda: f1_score(y, self.predict(X), average="macro")  # noqa: E731
        best, best_th = -1, None
        for _ in range(n_iter):
            self.th = [rng.uniform(lo, hi) for lo, hi in self.ranges]
            s = score()
            if s > best:
                best, best_th = s, list(self.th)
        for _ in range(passes):
            for i, (lo, hi) in enumerate(self.ranges):
                for v in np.linspace(lo, hi, grid):
                    self.th = list(best_th)
                    self.th[i] = v
                    s = score()
                    if s > best:
                        best, best_th = s, list(self.th)
        self.th = best_th
        self.train_f1 = best
        return self
