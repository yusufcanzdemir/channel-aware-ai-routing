# Gerçek Wi-Fi verisinde link kalitesi tahmini (otomatik: gercek/tahmin.py)

Simülasyondaki tahmin modelinin gerçek karşılığı: sonraki 3 saniyede linkin teslim oranı (modeme ping) ve modeme gecikmesi. Oturum bazında dışarıda bırakma; fark testi 30 s'lik bloklarda eşli t-testi. Negatif fark = son ölçümden daha az hata.

Oturumlar: 20261216_104349 (2.4 GHz, otomatik, 613 s), 20261216_112008 (2.4 GHz, otomatik, 494 s), 20261216_112839 (5 GHz, otomatik, 494 s), 20261216_113757 (5 GHz, otomatik, 494 s), 20261220_101131 (5 GHz, serbest, 2401 s)

## Hedef: teslim oranı (mutlak hata, 0-1)

| Gecikme | Son ölçüm | EWMA | Son 5 s ortalaması | Lineer model | GB (kare hata) | Gradient Boosting | En iyi model − son ölçüm |
|---|---|---|---|---|---|---|---|
| 0 s | 0.032 | 0.033 | 0.044 | 0.028 | 0.037 | 0.024 | Gradient Boosting: -0.008 (p 3.36e-13) |
| 1 s | 0.039 | 0.040 | 0.052 | 0.039 | 0.055 | 0.034 | Gradient Boosting: -0.006 (p 1.94e-06) |
| 2 s | 0.047 | 0.047 | 0.059 | 0.049 | 0.067 | 0.042 | Gradient Boosting: -0.005 (p 7.9e-05) |
| 3 s | 0.054 | 0.054 | 0.067 | 0.057 | 0.080 | 0.048 | Gradient Boosting: -0.006 (p 6.42e-05) |

Değişim anlarında (hedefin son ölçümden belirgin farklı olduğu saniyeler):

| Gecikme | Değişim anı oranı | Son ölçüm | EWMA | Son 5 s ortalaması | Lineer model | GB (kare hata) | Gradient Boosting |
|---|---|---|---|---|---|---|---|
| 0 s | %3 | 0.542 | 0.552 | 0.617 | 0.365 | 0.303 | 0.438 |
| 1 s | %4 | 0.637 | 0.644 | 0.695 | 0.448 | 0.402 | 0.551 |
| 2 s | %4 | 0.698 | 0.704 | 0.746 | 0.484 | 0.457 | 0.631 |
| 3 s | %5 | 0.741 | 0.746 | 0.782 | 0.493 | 0.483 | 0.614 |

## Hedef: modeme gecikme (mutlak hata, ms)

| Gecikme | Son ölçüm | EWMA | Son 5 s ortalaması | Lineer model | GB (kare hata) | Gradient Boosting | En iyi model − son ölçüm |
|---|---|---|---|---|---|---|---|
| 0 s | 6.38 | 8.44 | 8.66 | 9.51 | 7.97 | 6.25 | Gradient Boosting: -0.137 (p 0.502) |
| 1 s | 8.26 | 10.93 | 10.21 | 11.13 | 9.52 | 8.17 | Gradient Boosting: -0.092 (p 0.696) |
| 2 s | 9.68 | 12.33 | 11.80 | 12.29 | 10.35 | 9.79 | Gradient Boosting: +0.100 (p 0.683) |
| 3 s | 10.96 | 12.73 | 13.44 | 13.13 | 10.76 | 10.56 | Gradient Boosting: -0.392 (p 0.547) |

Değişim anlarında (hedefin son ölçümden belirgin farklı olduğu saniyeler):

| Gecikme | Değişim anı oranı | Son ölçüm | EWMA | Son 5 s ortalaması | Lineer model | GB (kare hata) | Gradient Boosting |
|---|---|---|---|---|---|---|---|
| 0 s | %41 | 13.91 | 13.64 | 11.60 | 7.42 | 7.37 | 10.46 |
| 1 s | %46 | 16.51 | 16.28 | 14.18 | 8.75 | 8.86 | 13.41 |
| 2 s | %47 | 19.13 | 18.91 | 17.13 | 9.91 | 9.94 | 15.50 |
| 3 s | %47 | 22.17 | 21.88 | 20.54 | 11.47 | 11.42 | 12.57 |

Şekil: `results/figures/gercek_tahmin.png`
