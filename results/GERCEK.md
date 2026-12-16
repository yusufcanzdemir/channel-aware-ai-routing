# Gerçek Wi-Fi ölçümleri

Otomatik üretildi: `.venv/bin/python gercek/analiz.py`. Kayıt: `gercek/olcum.py` (10 Hz; sinyal, MCS/hız, beacon kaybı, ping RTT/teslim).

Oturumlar: `20261216_104349` (2.4 GHz, 613 s), `20261216_112008` (2.4 GHz, 494 s), `20261216_112839` (5 GHz, 494 s), `20261216_113757` (5 GHz, 494 s)

## 1. Olay imzaları: gerçek ve simülasyon

Gerçek: aynı bandın normal dönemine göre (ortanca). Simülasyon: teşhis verisi (ızgara, AODV, seed 1-20), olaydan etkilenen düğümün komşu linkleri, aynı linkin normal dönemine göre.

| olay | ortam | teslim (%) | sinyal/SNR değişimi (dB) | gecikme oranı (×) |
|---|---|---|---|---|
| Normal | gerçek, 2.4 GHz | 98.8 | +0.0 | 1.00 |
| Normal | gerçek, 5 GHz | 98.5 | +0.0 | 1.00 |
| Engel | simülasyon | 21.2 (normalde 79.0) | -1.7 | 0.87 |
| Tıkanıklık | gerçek, 2.4 GHz | 99.0 | +0.1 | 7.48 |
| Tıkanıklık | gerçek, 5 GHz | 99.5 | -0.8 | 2.69 |
| Tıkanıklık | simülasyon | 64.8 (normalde 79.8) | -3.4 | 6.07 |
| Düğüm arızası | gerçek, 2.4 GHz | 1.5 | ölçülemez (link yok) | ölçülemez |
| Düğüm arızası | gerçek, 5 GHz | 1.5 | ölçülemez (link yok) | ölçülemez |
| Düğüm arızası | simülasyon | 0.0 | ölçülemez (link yok) | ölçülemez |
| Girişim | simülasyon | 57.4 (normalde 78.9) | -3.1 | 3.12 |

Notlar:
- Olaylar bu bilgisayardan oluşturuldu: tıkanıklık = 4 paralel internet indirmesi, düğüm arızası = bu bilgisayarın Wi-Fi radyosu 15 s kapalı. Engel ve girişim fiziksel eylem istediği için bu oturumlarda yok (simülasyon satırları yalnızca karşılaştırma için).
- Simülasyonda SNR yalnızca alınabilen çerçevelerden ölçülür; engelde çoğu çerçeve kaybolduğu için SNR düşüşü olduğundan küçük görünür (asıl iz teslim oranı).
- Tıkanıklığın büyüklüğü darboğaza bağlı: 2.4 GHz'de darboğaz Wi-Fi'ın kendisi (RTT ×7-8, simülasyondakiyle aynı düzey), 5 GHz'de internet hattı (RTT ×2-3).
- Tıkanıklıkta simülasyonda teslim düşer, gerçekte düşmez: simülasyondaki yoklamalar yayın (broadcast) çerçevesidir, MAC yeniden iletimi yoktur, çarpışınca kaybolur. Ping tek alıcılıdır (unicast), Wi-Fi yeniden dener; kayıp yerine gecikme artar. Gecikme artışı iki ortamda aynı düzeyde (gerçek 2.4 GHz ×7-8, simülasyon ×6).

Gerçekte ölçülen ek bilgiler (ortanca):

| bant | olay | saniye | MCS | indirme (Mbit/s) | bağlı (%) | modeme RTT (ms) | internete RTT (ms) | internet RTT oranı | internet teslim (%) |
|---|---|---|---|---|---|---|---|---|---|
| 2.4 GHz | Düğüm arızası | 175 | 8.8 | 0.1 | 6 | 2.1 | 16.5 | 0.85 | 1.6 |
| 2.4 GHz | Normal | 560 | 7.9 | 0.1 | 100 | 1.4 | 19.5 | 1.00 | 98.8 |
| 2.4 GHz | Tıkanıklık | 254 | 7.3 | 81.6 | 100 | 10.4 | 24.6 | 1.26 | 98.8 |
| 5 GHz | Düğüm arızası | 153 | 9.0 | 0.1 | 5 | 2.4 | 17.2 | 0.68 | 1.4 |
| 5 GHz | Normal | 505 | 9.1 | 0.1 | 100 | 1.1 | 25.3 | 1.00 | 98.9 |
| 5 GHz | Tıkanıklık | 224 | 8.8 | 117.1 | 100 | 3.0 | 17.2 | 0.68 | 99.4 |

## 2. Gerçek ölçümlerden teşhis (saniye saniye)

Gradient Boosting, 1 s ölçümler + 3 s ortalama + oturumun normal dönemine göre fark. Adım sınırındaki ±1 s ve düğüm arızası sonrası toparlanma dışarıda.

| öznitelikler | düzen | macro F1 | doğruluk |
|---|---|---|---|
| tam | 2.4 GHz → 5 GHz | 1.000 | 100.0% |
| tam | 5 GHz → 2.4 GHz | 0.973 | 97.3% |
| tam | çapraz doğrulama (adım blokları) | 0.999 | 99.9% |
| verim hariç | 2.4 GHz → 5 GHz | 0.606 | 74.6% |
| verim hariç | 5 GHz → 2.4 GHz | 0.885 | 86.6% |
| verim hariç | çapraz doğrulama (adım blokları) | 0.984 | 98.3% |

Karışıklık matrisi (verim hariç, çapraz doğrulama (adım blokları); satır gerçek, sütun tahmin):

| | Normal | Tıkanıklık | Düğüm arızası |
|---|---|---|---|
| Normal | 1047 | 18 | 0 |
| Tıkanıklık | 13 | 465 | 0 |
| Düğüm arızası | 0 | 0 | 328 |

Yorum: bir bantta eğitip öbüründe denemek, verim hariç öznitelikle başarısız: 2.4 GHz'de eğitilen model 5 GHz'deki hafif RTT artışını (×2-3) tıkanıklık saymıyor, 5 GHz'de eğitilen model 2.4 GHz'in doğal RTT dalgalanmasını tıkanıklık sanıyor. İki bant birlikte eğitimde (çapraz doğrulama) macro F1 ~0.98. Simülasyondaki dersin aynısı: model, gördüğü koşullara genellenir; eğitim verisi çeşitli olmalı. Düğüm arızası her düzende neredeyse hatasız (link tamamen susuyor, simülasyondaki 'sessiz düğüm' imzası).

Şekiller: `results/figures/gercek_zaman_20261216_104349.png`, `results/figures/gercek_zaman_20261216_112008.png`, `results/figures/gercek_zaman_20261216_112839.png`, `results/figures/gercek_zaman_20261216_113757.png`
