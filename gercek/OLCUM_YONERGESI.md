# Gerçek Wi-Fi ölçüm yönergesi

Amaç: simülasyondaki olay türlerini (engel, tıkanıklık, düğüm arızası, girişim) gerçek bir
Wi-Fi linkinde bilerek oluşturup ölçmek. Böylece iki soru cevaplanacak:
1. Simülasyondaki olay imzaları gerçekte de görülüyor mu? Örneğin engelde sinyal düşüyor mu,
   tıkanıklıkta sinyal aynı kalıp gecikme mi artıyor?
2. Gerçek ölçümlerle eğitilen bir teşhis modeli olayları ayırt edebiliyor mu?

Betik: `gercek/olcum.py`. Yalnızca Python standart kütüphanesini kullanır. Kayıtlar
`data/gercek/<tarih_saat>/` altına yazılır.

## Hazırlık (bir kez)

**1. Bilgisayarı 2.4 GHz'e bağla.** Modem iki bantta da aynı adla yayın yapıyor ve şu an 5 GHz'i
seçiyor. Simülasyondaki 802.11b'ye 2.4 GHz daha yakın: menzili ve duvar etkisi benzer. Ayrıca
komşu ağlar da 2.4 GHz'de olduğu için orada gerçek girişim var.

```bash
nmcli connection modify <AG_ADI> 802-11-wireless.band bg
nmcli connection up <AG_ADI>
iw dev wlo1 link | grep freq        # 2427 gibi 2.4 GHz bir değer görmelisin
```

Ölçümler bitince eski hâline döndür:

```bash
nmcli connection modify <AG_ADI> 802-11-wireless.band ""
nmcli connection up <AG_ADI>
```

**2. Yer seç.** Modemin hemen yanında sinyal çok güçlüdür ve olaylar etkisini göstermez. En iyi
sonuç için iki oturum yap:
- **Oturum A: yakın.** Modemle aynı odada ya da bitişik oda, sinyal yaklaşık -40 / -55 dBm.
- **Oturum B: uzak.** Bir iki duvar arkası, sinyal yaklaşık -60 / -72 dBm. Engel etkisi burada
  belirgin olur.

Betiğin ekranında sinyal canlı görünür. Yer seçerken ona bak.

**3. Elinin altında olsun:**
- Aynı Wi-Fi'a bağlı bir telefon (tıkanıklık için).
- Modemin fişine erişim.
- Varsa Bluetooth kulaklık ya da hoparlör (girişim için).

## Ölçüm (her oturum yaklaşık 15 dakika)

```bash
cd ~/Documents/_projects/channel-aware-ai-routing
python3 gercek/olcum.py --protokol standart --girisim --not "oturum A, salon, 2.4 GHz"
```

Bluetooth cihazın yoksa `--girisim` yazma.

Ekran sana her adımda ne yapacağını söyler ve adım değişince bip sesi çıkarır. Etiketi betik
kendisi koyar; sen yalnızca söyleneni yaparsın. Sıradaki adım önceden ekranda yazar, hazırlanırsın.

| Adım | Ne yapacaksın | Simülasyondaki karşılığı |
|---|---|---|
| Normal | Hiçbir şey yapma, sabit dur | Normal dönem |
| Engel | Kapıyı kapat, ya da ekranın üst kenarını (anten orada) iki elinle sıkıca kapat, ya da modemle arana gövdenle geç | Engel (bir düğümün linkleri zayıflar) |
| Tıkanıklık | Telefondan büyük dosya indir ya da 4K video aç. Adım bitince durdur | Tıkanıklık (ek trafik) |
| Düğüm arızası | Modemin fişini çek, ekran "TAK" deyince (yaklaşık 20 s) geri tak. Bağlantı dönünce adım kendiliğinden biter | Düğüm arızası |
| Girişim | Bluetooth ile müzik çal, cihazı bilgisayarın hemen yanına koy | Girişim |

Tuşlar:
- `n`: adımı erken bitirir.
- `g`: o adımda bir şey ters gittiyse (yanlış zamanda kapı açıldı gibi) adımı geçersiz sayar.
- `q`: çıkar. Çıkınca o ana kadarki kayıt saklanır.

Notlar:
- Modem kapatma yalnızca ilk iki turda var, çünkü yeniden bağlanma yaklaşık 1 dakika sürüyor.
  Bu sırada evdeki diğer cihazların internetinin gideceğini unutma.
- Ölçüm sırasında bilgisayarda başka büyük indirme yapma. Simülasyon deneyleri çalışabilir;
  onlar ağ kullanmıyor.
- Etiketi kendin seçmek istersen serbest kipi kullan:
  `python3 gercek/olcum.py --protokol serbest --sure 300`. Bu kipte tuşlar şöyle:
  `0` normal, `1` engel, `2` tıkanıklık, `3` düğüm arızası, `4` girişim.

## Bitince

Oturum klasörlerinin adını (ekranın sonunda yazar) Claude'a söyle. Sonraki adımlar:
1. Simülasyon ile gerçek imzaları yan yana koyan analiz.
2. Gerçek veride teşhis modeli.
3. Canlı teşhis demosu.
