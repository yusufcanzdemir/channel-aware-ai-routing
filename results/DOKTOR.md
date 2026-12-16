# Wi-Fi Doktoru deneyi (gerçek ölçüm)

Otomatik üretildi: `.venv/bin/python gercek/doktor_deney.py --analiz`. Kayıt: `data/gercek/deney_20261216_114644`.

Her deneme 2.4 GHz'de başlar: 20 s sakin → 45 s ağır indirme (4 paralel) → 10 s sakin. Doktor kapalıyken yalnızca teşhis eder; açıkken teşhise göre davranır (Wi-Fi kanalı doluysa aynı ağın 5 GHz yayınına geçer). Denemeler çift çift, sıra rastgele. Ölçütler yük süresince (ilk ve son 1 s hariç); geçişin yarattığı kopukluk da dahil.

| ölçüt | Doktor kapalı | Doktor açık | fark | p (Welch) |
|---|---|---|---|---|
| indirme hızı (Mbit/s) | 70.7 | 88.0 | +24% | 0.00088 |
| modeme gecikme, ortanca (ms) | 11.8 | 2.9 | -75% | 4.04e-05 |
| internete gecikme, ortanca (ms) | 25.5 | 17.2 | -33% | 6.19e-06 |
| internete gecikme, %90 (ms) | 29.7 | 18.9 | -37% | 6.27e-05 |
| internete ping teslimi | 99.1% | 78.3% | -20.8 puan | 0.000399 |
| kopukluk (s) | 0.0 | 8.2 | +8.2 s | 6.12e-05 |

- Teşhis: 8 denemenin hepsinde ilk alarm "Wi-Fi kanalı dolu", yük başladıktan ortanca 3 s sonra (aynı teşhis 3 s sürünce alarm).
- Tepki: açık denemelerin hepsinde 5 GHz'e geçildi; yük başından ortanca 4 s sonra, geçiş (yeniden bağlanma) 8.6 s sürdü.
- 5 GHz'de doktor durumu "İnternet hattı yavaş / dolu" olarak teşhis etti ve bir şey yapmadı: indirme artık hattın tavanında (~117 Mbit/s), Wi-Fi darboğaz değil; geri 2.4 GHz'e dönmek ya da başka bir bant denemek işe yaramazdı.
- Bedel: geçiş sırasında ~8 s bağlantı yok (ping teslimi bu yüzden ~%79). Yük ne kadar uzun sürerse kazanç o kadar büyür: geçişten sonra indirme ~117 Mbit/s, modeme gecikme ~3 ms.
- Kısıt: tek ev, tek bilgisayar, tıkanıklığı bu bilgisayarın kendi indirmesi oluşturuyor; 4+4 deneme. Yöntemin gerçek cihazda uçtan uca çalıştığını gösterir, genel bir ölçüm değildir.

Şekil: `results/figures/doktor_deney.png`

Deneme bazında: `results/doktor_deney.csv`
