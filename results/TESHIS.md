# Arıza teşhisi sonuçları

Otomatik üretildi: `python ml/train_teshis.py`. Veri: `scripts/make_teshis_data.sh`
(`--scenario=mixed`, 600 s koşular).

- 159320 örnek (saniye), 41 öznitelik; olay sayısı: {'grid': 2628, 'random20': 1461}
- Ayrım koşu bazında. Eğitim: ızgara seed 1-40 (+ karışık eğitimde rastgele 21-50);
  doğrulama: ızgara 41-50 + rastgele 51-60; test: ızgara 51-60 ve rastgele 1-20
  (rastgele 1-20 hiçbir eğitimde yok)
- `dogruluk`, `macro_f1`: her saniyenin ham teşhisi. Olay metrikleri alarm durumuyla:
  alarm, aynı teşhis 2 ardışık pencere sürünce verilir. Olay tespiti: olay
  süresince (bitişten sonra 2 s tolerans) alarm doğru türe geçti. Yanlış alarm: normal
  dönemde alarmın başladığı an, saatte (olay bitişinden sonraki 5 s toparlanma hariç).

## Model karşılaştırması

| model | egitim | veri | dogruluk | macro_f1 | olay_tespit | tespit_gecikmesi_s | yanlis_alarm_saat | boyut_kb | tahmin_ms |
|---|---|---|---|---|---|---|---|---|---|
| agac | izgara | test | 86 | 87.6 | 100 | 2.2 | 76.4 | 12 | 0.32 |
| gb | izgara | test | 90.9 | 92.4 | 100 | 2.2 | 36.9 | 1867 | 3.74 |
| kural | izgara | test | 86.5 | 86.4 | 100 | 2.5 | 26.3 | 0 | 0.02 |
| lojistik | izgara | test | 88.9 | 90.8 | 100 | 2.2 | 57.6 | 5 | 0.62 |
| orman | izgara | test | 90.3 | 91.5 | 100 | 2.2 | 41.3 | 23136 | 13.69 |
| agac | karisik | test | 83.8 | 85.3 | 100 | 2.2 | 83.3 | 13 | 0.34 |
| gb | karisik | test | 90.9 | 92.3 | 100 | 2.2 | 42.6 | 3262 | 7.46 |
| kural | karisik | test | 85.3 | 84.9 | 100 | 2.4 | 48.2 | 0 | 0.02 |
| lojistik | karisik | test | 88.3 | 90.3 | 100 | 2.2 | 62.6 | 5 | 0.72 |
| orman | karisik | test | 89.9 | 91.3 | 100 | 2.2 | 45.7 | 38754 | 13.94 |
| agac | izgara | rastgele | 70 | 67.4 | 90.4 | 2.7 | 114.4 | 12 | 0.32 |
| gb | izgara | rastgele | 71.5 | 69.9 | 88.3 | 2.5 | 99.2 | 1867 | 3.74 |
| kural | izgara | rastgele | 64.4 | 53.2 | 68.7 | 4.2 | 76 | 0 | 0.02 |
| lojistik | izgara | rastgele | 71.3 | 71.2 | 90.4 | 2.6 | 133.2 | 5 | 0.62 |
| orman | izgara | rastgele | 70.3 | 66.8 | 86.6 | 3.5 | 93.9 | 23136 | 13.69 |
| agac | karisik | rastgele | 68 | 69.8 | 96.6 | 3 | 160 | 13 | 0.34 |
| gb | karisik | rastgele | 82.3 | 84.7 | 100 | 2.3 | 108.2 | 3262 | 7.46 |
| kural | karisik | rastgele | 68.5 | 62.2 | 82.5 | 3.9 | 77.8 | 0 | 0.02 |
| lojistik | karisik | rastgele | 78.3 | 81.3 | 99.3 | 2.3 | 130.5 | 5 | 0.72 |
| orman | karisik | rastgele | 79.7 | 81.5 | 99.3 | 2.5 | 110 | 38754 | 13.94 |

Doğrulamada seçilen model (karışık eğitim): **gb**

## Sınıf bazında (karışık eğitim; kural ve seçilen model)

| model | veri | sinif | f1 | olay_tespit | gecikme_s |
|---|---|---|---|---|---|
| kural | test | normal | 87.4 | nan | nan |
| kural | test | obstacle | 69.2 | 100 | 7.1 |
| kural | test | interference | 79.1 | 100 | 4 |
| kural | test | jamming | 93.3 | 100 | 2.1 |
| kural | test | nodefail | 98 | 100 | 1.7 |
| kural | test | congestion | 82.6 | 100 | 2.1 |
| kural | rastgele | normal | 77.8 | nan | nan |
| kural | rastgele | obstacle | 42.7 | 89.8 | 6.5 |
| kural | rastgele | interference | 43.9 | 75 | 8.1 |
| kural | rastgele | jamming | 54.4 | 57.9 | 2.6 |
| kural | rastgele | nodefail | 98.6 | 100 | 1.8 |
| kural | rastgele | congestion | 56 | 89.3 | 5 |
| gb | test | normal | 90.5 | nan | nan |
| gb | test | obstacle | 78.6 | 100 | 6.6 |
| gb | test | interference | 97.7 | 100 | 2.2 |
| gb | test | jamming | 98.8 | 100 | 2 |
| gb | test | nodefail | 98.8 | 100 | 1.9 |
| gb | test | congestion | 89.5 | 100 | 2.3 |
| gb | rastgele | normal | 83 | nan | nan |
| gb | rastgele | obstacle | 61 | 100 | 6.7 |
| gb | rastgele | interference | 90.8 | 100 | 2.4 |
| gb | rastgele | jamming | 94.8 | 100 | 2.1 |
| gb | rastgele | nodefail | 99 | 100 | 1.9 |
| gb | rastgele | congestion | 79.4 | 100 | 2.6 |

## Alarm için beklenen pencere sayısı (çalışma noktası, karışık eğitim)

N = 1: her saniyenin ham teşhisi alarm. N büyüdükçe yanlış alarm azalır, tespit gecikir.

| model | veri | N | olay_tespit | tespit_gecikmesi_s | yanlis_alarm_saat |
|---|---|---|---|---|---|
| kural | test | 1 | 100 | 1.4 | 164.6 |
| kural | test | 2 | 100 | 2.4 | 48.2 |
| kural | test | 3 | 99.8 | 3.4 | 28.2 |
| kural | test | 4 | 98.9 | 4.4 | 11.9 |
| kural | test | 5 | 96.7 | 5.4 | 5.6 |
| kural | rastgele | 1 | 87.6 | 2.2 | 246.7 |
| kural | rastgele | 2 | 82.5 | 3.9 | 77.8 |
| kural | rastgele | 3 | 74.2 | 4.7 | 37.5 |
| kural | rastgele | 4 | 67.7 | 6.1 | 11.6 |
| kural | rastgele | 5 | 62.5 | 6.3 | 8 |
| gb | test | 1 | 100 | 1.3 | 163.4 |
| gb | test | 2 | 100 | 2.2 | 42.6 |
| gb | test | 3 | 100 | 3.2 | 19.4 |
| gb | test | 4 | 100 | 4.2 | 10 |
| gb | test | 5 | 100 | 5.2 | 6.3 |
| gb | rastgele | 1 | 100 | 1.4 | 349.5 |
| gb | rastgele | 2 | 100 | 2.3 | 108.2 |
| gb | rastgele | 3 | 99.7 | 3.3 | 46.5 |
| gb | rastgele | 4 | 98.3 | 4.3 | 22.3 |
| gb | rastgele | 5 | 98.3 | 5.3 | 10.7 |

Şekil: `results/figures/teshis_alarm_n.png`

## Yönlendirme yöntemine göre (seçilen model, ızgara test, macro F1)

ai: 93.9, aodv: 93.1, olsr: 90.1

## Yer bulma (seçilen model, teşhisin doğru olduğu pencereler)

Düğüm arızası / engel: doğru düğüm oranı. Jamming / girişim / tıkanıklık: bulunan ve
gerçek etkilenen düğüm kümelerinin Jaccard benzerliği (tıkanıklıkta gerçek küme = arka
plan akışlarının uçları; bulunan = yükü taşıyan düğümler, tanım gereği kısmen örtüşür).

| sinif | izgara | rastgele |
|---|---|---|
| congestion | 30.4 | 25.9 |
| interference | 70.8 | 66.7 |
| jamming | 84.1 | 68.3 |
| nodefail | 100 | 100 |
| obstacle | 86.6 | 63.2 |

## En önemli 12 öznitelik (permütasyon önemi, doğrulama)

| oznitelik | onem |
|---|---|
| silent_nodes | 0.1906 |
| busy_minus_tx | 0.0969 |
| busy_std | 0.0734 |
| tx_mean_r3 | 0.0668 |
| node_snr_min_r3 | 0.0475 |
| tx_mean | 0.0464 |
| busy_mean_d5 | 0.0304 |
| node_dead_max_r3 | 0.0288 |
| node_snr_min | 0.0272 |
| tx_mean_d5 | 0.0254 |
| busy_max | 0.0201 |
| tx_max | 0.0173 |

Karmaşıklık matrisleri: `results/figures/teshis_cm_*.png`
