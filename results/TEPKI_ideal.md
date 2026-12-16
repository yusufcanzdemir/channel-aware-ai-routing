# Teşhise göre tepki (ideal kontrol düzlemi, kâhin teşhis)

Otomatik üretildi: `python analysis/tepki.py`. Veri: `scripts/tepki_deney.sh`
(mixed senaryosu, 600 s, seed 101+; koşu sayısı: {'ai': 30, 'ai_all': 30, 'ai_congestion': 30, 'ai_interference': 30, 'ai_nodefail': 30, 'ai_obstacle': 30, 'ai_probe': 30, 'ai_secilen': 30, 'aodv': 30, 'olsr': 30}).

Hücre: o olay türünün sürdüğü saniyelerde (bitişten sonra 3 s dahil) teslim oranı;
parantez içinde tepkisiz AI'ya göre ortalama eşli fark (puan), * : p < 0.05.

| yöntem | Engel | Girişim | Jamming | Düğüm arızası | Tıkanıklık | Normal dönem | Bütün koşu |
|---|---|---|---|---|---|---|---|
| AODV | 76.7 (-17.6*) | 43.0 (-21.6*) | 20.7 (-11.3*) | 72.7 (-20.8*) | 47.0 (-16.7*) | 77.2 (-17.5*) | 63.6 (-17.7*) |
| OLSR | 69.0 (-25.3*) | 41.0 (-23.6*) | 20.5 (-11.4*) | 68.0 (-25.5*) | 50.8 (-12.8*) | 73.1 (-21.6*) | 62.3 (-19.0*) |
| AI (tepkisiz) | 94.3 | 64.6 | 32.0 | 93.5 | 63.7 | 94.7 | 81.3 |
| + düğüm arızası tepkisi | 95.7 (+1.4) | 65.0 (+0.4) | 31.9 (-0.1) | 94.4 (+0.9) | 64.2 (+0.5) | 95.4 (+0.7) | 82.1 (+0.7) |
| + engel tepkisi | 94.4 (+0.1) | 65.1 (+0.5) | 31.0 (-0.9) | 92.6 (-0.9) | 63.7 (+0.0) | 94.3 (-0.4) | 81.1 (-0.2) |
| + girişim/jamming tepkisi | 93.0 (-1.3) | 65.7 (+1.1) | 31.0 (-1.0) | 90.9 (-2.6*) | 63.3 (-0.4) | 93.2 (-1.5*) | 80.3 (-1.0) |
| + tıkanıklık tepkisi | 95.0 (+0.7) | 64.6 (+0.1) | 31.0 (-1.0) | 93.0 (-0.6) | 61.1 (-2.5*) | 94.3 (-0.4) | 80.8 (-0.6) |
| + yoklama azaltma | 94.2 (-0.1) | 64.8 (+0.2) | 33.9 (+2.0*) | 93.6 (+0.1) | 64.9 (+1.2) | 94.2 (-0.5) | 81.5 (+0.1) |
| + bütün tepkiler | 95.6 (+1.3) | 67.0 (+2.4*) | 33.6 (+1.6*) | 94.0 (+0.5) | 61.2 (-2.5*) | 94.5 (-0.2) | 81.5 (+0.2) |
| + seçilmiş (arıza+girişim+yoklama) | 94.4 (+0.0) | 67.0 (+2.5*) | 34.5 (+2.5*) | 92.3 (-1.3) | 64.7 (+1.0) | 93.8 (-0.9) | 81.5 (+0.1) |

Şekil: `results/figures/tepki_fark_ideal.png`
