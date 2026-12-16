#!/usr/bin/env python3
"""Gerçek Wi-Fi ölçüm kaydedici (gerçek dünya doğrulaması).

Bilgisayar ile modem arasındaki gerçek Wi-Fi linkini saniyede 10 kez ölçer ve kullanıcının
yarattığı olayları (engel, tıkanıklık, modem kapatma, girişim) etiketleyerek kaydeder.
Amaç: simülasyondaki olay imzalarının (sinyal düşer mi, gecikme artar mı, her şey birden
mi kesilir) gerçek bir linkte de görülüp görülmediğini ölçmek ve gerçek veride teşhis
modeli eğitmek.

Ölçülenler (her 100 ms):
  - iw station dump : sinyal (anlık/ortalama/anten başına), beacon sinyali, gönderme ve alma
    hızı + MCS (kart kanal kötüleşince hızı düşürür), beacon kaybı, paket/bayt sayaçları
  - /proc/net/wireless : link kalitesi
  - ayrı bir ping süreci (saniyede 10 paket) : RTT ve kayıp → ping.csv
Not: bu kartın sürücüsü (rtw89) kanal meşguliyeti (survey) ve tx retries vermiyor.

İki kip:
  --protokol standart : betik sırayla ne yapacağını ekrana yazar, etiketi kendisi koyar
  --protokol otomatik : olayları bilgisayarın kendisi oluşturur, insan gerekmez:
                        tıkanıklık = bu bilgisayar paralel büyük indirme yapar (linki doldurur),
                        düğüm arızası = bu bilgisayarın Wi-Fi radyosu 15 s kapatılıp açılır
                        (modem yerine istemci düğüm "ölür"; link yine tamamen susar)
  --protokol serbest  : etiketi sen tuşla değiştirirsin (0 normal, 1 engel, 2 tıkanıklık,
                        3 düğüm arızası, 4 girişim)
Tuşlar (her iki kipte): n = adımı erken bitir, g = bu adımı geçersiz say, q = çık

Kullanım:
  python3 gercek/olcum.py --protokol standart
  python3 gercek/olcum.py --protokol serbest --sure 120
Çıktı: data/gercek/<tarih_saat>/{olcum.csv, ping.csv, etiket.csv, bilgi.json}
Yalnızca Python standart kütüphanesi kullanır.
"""
import argparse
import csv
import json
import os
import random
import re
import select
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ETIKETLER = ["normal", "engel", "tikaniklik", "dugum_arizasi", "girisim"]
ETIKET_TR = {"normal": "Normal", "engel": "Engel", "tikaniklik": "Tıkanıklık",
             "dugum_arizasi": "Düğüm arızası (modem kapalı)", "girisim": "Girişim",
             "gecersiz": "GEÇERSİZ (kullanılmayacak)", "hazirlik": "Hazırlık"}
TALIMAT = {
    "normal": "Hiçbir şey yapma, bilgisayarın başında sabit dur.",
    "engel": "Wi-Fi'ı engelle: odanın kapısını kapat YA DA bilgisayarın ekranının üst kenarını "
             "(anten oradadır) iki elinle sıkıca kapat / bilgisayarla modem arasına gövdenle geç.",
    "tikaniklik": "Telefondan (aynı Wi-Fi'a bağlı) büyük bir dosya indirmeye ya da 4K video "
                  "oynatmaya başla. Adım bitince durdur.",
    "dugum_arizasi": "Modemin fişini çek (ya da Wi-Fi düğmesine bas). Ekran 'TAK' deyince geri tak; "
                     "bağlantı dönünce adım kendiliğinden biter.",
    "girisim": "Bluetooth kulaklık/hoparlörle müzik çal, cihazı bilgisayarın hemen yanına koy.",
}
TUS_ETIKET = {str(i): e for i, e in enumerate(ETIKETLER)}

OLCUM_SUTUN = ["t", "etiket", "adim", "bagli", "freq", "signal", "signal_avg", "ant0", "ant1",
               "beacon_signal_avg", "tx_bitrate", "tx_mcs", "rx_bitrate", "rx_mcs",
               "beacon_loss", "beacon_rx", "rx_drop_misc", "tx_packets", "rx_packets",
               "tx_bytes", "rx_bytes", "tx_retries", "tx_failed", "link_quality"]


def sh(cmd):
    """Komutu çalıştırıp çıktısını döndürür (hata olursa boş metin)."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=2).stdout
    except Exception:
        return ""


def varsayilan_arayuz():
    out = sh(["iw", "dev"])
    m = re.search(r"Interface (\S+)", out)
    return m.group(1) if m else "wlo1"


def varsayilan_ag_gecidi():
    m = re.search(r"default via (\S+)", sh(["ip", "route"]))
    return m.group(1) if m else "192.168.1.1"


def link_bilgisi(iface):
    """SSID ve frekans (MHz); bağlı değilse None."""
    out = sh(["iw", "dev", iface, "link"])
    if "Not connected" in out or not out:
        return None
    ssid = re.search(r"SSID: (.*)", out)
    freq = re.search(r"freq: (\d+)", out)
    return {"ssid": ssid.group(1).strip() if ssid else "",
            "freq": int(freq.group(1)) if freq else None}


def _bitrate(s):
    """'864.8 MBit/s 80MHz HE-MCS 8 ...' → (864.8, 8)"""
    if not s:
        return None, None
    hiz = re.match(r"([\d.]+)", s)
    mcs = re.search(r"MCS (\d+)", s)
    return (float(hiz.group(1)) if hiz else None, int(mcs.group(1)) if mcs else None)


def station_oku(iface):
    """iw station dump çıktısını sözlüğe çevirir; bağlı değilse boş sözlük."""
    out = sh(["iw", "dev", iface, "station", "dump"])
    if not out.strip():
        return {}
    d = {}
    for satir in out.splitlines():
        if ":" not in satir or satir.startswith("Station"):
            continue
        k, v = satir.split(":", 1)
        d[k.strip()] = v.strip()
    r = {}
    for k in ["beacon loss", "beacon rx", "rx drop misc", "tx packets", "rx packets",
              "tx bytes", "rx bytes", "tx retries", "tx failed"]:
        if k in d:
            r[k.replace(" ", "_")] = int(d[k])
    if "signal" in d:
        m = re.match(r"(-?\d+)(?:\s*\[(-?\d+),\s*(-?\d+)\])?", d["signal"])
        if m:
            r["signal"] = int(m.group(1))
            if m.group(2):
                r["ant0"], r["ant1"] = int(m.group(2)), int(m.group(3))
    if "signal avg" in d:
        m = re.match(r"(-?\d+)", d["signal avg"])
        if m:
            r["signal_avg"] = int(m.group(1))
    if "beacon signal avg" in d:
        m = re.match(r"(-?\d+)", d["beacon signal avg"])
        if m:
            r["beacon_signal_avg"] = int(m.group(1))
    r["tx_bitrate"], r["tx_mcs"] = _bitrate(d.get("tx bitrate"))
    r["rx_bitrate"], r["rx_mcs"] = _bitrate(d.get("rx bitrate"))
    return r


def link_kalitesi(iface):
    try:
        for satir in open("/proc/net/wireless"):
            if satir.strip().startswith(iface + ":"):
                return float(satir.split()[2].rstrip("."))
    except OSError:
        pass
    return None


class Pinger:
    """Arka planda saniyede 10 ping atar; her yanıtı/kaybı ping.csv'ye yazar."""

    def __init__(self, hedef, dosya):
        self.son = deque(maxlen=200)  # (zaman, rtt veya None) — canlı ekran için
        self.f = open(dosya, "w", newline="")
        self.w = csv.writer(self.f)
        self.w.writerow(["t", "seq", "rtt_ms"])
        self.p = subprocess.Popen(["ping", "-D", "-O", "-n", "-i", "0.1", "-W", "1", hedef],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        threading.Thread(target=self._oku, daemon=True).start()

    def _oku(self):
        yanit = re.compile(r"\[([\d.]+)\].*icmp_seq=(\d+).*time=([\d.]+)")
        kayip = re.compile(r"\[([\d.]+)\].*no answer yet for icmp_seq=(\d+)")
        for satir in self.p.stdout:
            m = yanit.search(satir)
            if m:
                t, rtt = float(m.group(1)), float(m.group(3))
                self.w.writerow([f"{t:.3f}", m.group(2), rtt])
                self.son.append((t, rtt))
                continue
            m = kayip.search(satir)
            if m:
                t = float(m.group(1))
                self.w.writerow([f"{t:.3f}", m.group(2), ""])
                self.son.append((t, None))

    def ozet(self, simdi, pencere=1.0):
        """Son 1 saniyede: yanıt sayısı (beklenen 10) ve ortalama RTT."""
        rtt = [r for t, r in list(self.son) if t > simdi - pencere and r is not None]
        return len(rtt), (sum(rtt) / len(rtt) if rtt else None)

    def kapat(self):
        self.p.terminate()
        self.f.close()


def otomatik_protokol(tur, adim_sure, normal_sure):
    """İnsansız protokol: her turda tıkanıklık ve düğüm arızası karışık sırada."""
    adimlar = [("normal", normal_sure)]
    for _ in range(tur):
        sira = ["tikaniklik", "dugum_arizasi"]
        random.shuffle(sira)
        for e in sira:
            adimlar.append((e, None if e == "dugum_arizasi" else adim_sure))
            adimlar.append(("normal", normal_sure))
    return adimlar


class Eylem:
    """Otomatik kipte olayları başlatıp bitirir (indirme süreçleri, radyo kapat/aç)."""
    # Herkese açık hız testi dosyaları (içerik önemsiz, yalnızca linki doldurmak için)
    INDIRME = ["https://proof.ovh.net/files/1Gb.dat", "https://proof.ovh.net/files/1Gb.dat",
               "https://fsn1-speed.hetzner.com/1GB.bin", "https://nbg1-speed.hetzner.com/1GB.bin"]
    RADYO_KAPALI = 15.0  # s

    def __init__(self):
        self.curl = []
        self.radyo_kapandi = None

    def basla(self, etiket, simdi):
        if etiket == "tikaniklik":
            self.curl = [subprocess.Popen(["curl", "-s", "-o", "/dev/null", "--max-time", "120",
                                           url], stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL) for url in self.INDIRME]
        elif etiket == "dugum_arizasi":
            sh(["nmcli", "radio", "wifi", "off"])
            self.radyo_kapandi = simdi

    def surdur(self, simdi):
        if self.radyo_kapandi and simdi - self.radyo_kapandi >= self.RADYO_KAPALI:
            sh(["nmcli", "radio", "wifi", "on"])
            self.radyo_kapandi = None

    def bitir(self):
        for p in self.curl:
            p.kill()
        self.curl = []
        if self.radyo_kapandi:
            sh(["nmcli", "radio", "wifi", "on"])
            self.radyo_kapandi = None


def standart_protokol(tur, adim_sure, normal_sure, girisim, ariza):
    """Adım listesi: (etiket, süre). Her turda olaylar karışık sırada, araları normal."""
    olaylar = ["engel", "tikaniklik"] + (["girisim"] if girisim else [])
    adimlar = [("normal", normal_sure)]
    for i in range(tur):
        sira = olaylar[:]
        random.shuffle(sira)
        if ariza and i < 2:  # modem kapatma yavaş (yeniden bağlanma ~1 dk): yalnızca 2 kez
            sira.append("dugum_arizasi")
        for e in sira:
            adimlar.append((e, None if e == "dugum_arizasi" else adim_sure))
            adimlar.append(("normal", normal_sure))
    return adimlar


class Klavye:
    """Terminalden tek tuş okur (Enter beklemeden). Terminal yoksa sessizce devre dışı."""

    def __init__(self):
        self.aktif = sys.stdin.isatty()
        if self.aktif:
            import termios
            import tty
            self.termios = termios
            self.eski = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin.fileno())

    def oku(self):
        if self.aktif and select.select([sys.stdin], [], [], 0)[0]:
            return sys.stdin.read(1)
        return None

    def kapat(self):
        if self.aktif:
            self.termios.tcsetattr(sys.stdin, self.termios.TCSADRAIN, self.eski)


def _sonlandir(*_):
    """SIGTERM gelince de temizlik (radyoyu aç, indirmeleri durdur) yapılsın."""
    raise KeyboardInterrupt


def main():
    import signal
    signal.signal(signal.SIGTERM, _sonlandir)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--protokol", choices=["standart", "otomatik", "serbest"], default="standart")
    ap.add_argument("--iface", default=None, help="Wi-Fi arayüzü (varsayılan: otomatik)")
    ap.add_argument("--hedef", default=None, help="ping hedefi (varsayılan: modem/ağ geçidi)")
    ap.add_argument("--hedef2", default="1.1.1.1",
                    help="ikinci ping hedefi, internette (Wi-Fi mı hat mı ayrımı için; 'yok' = kapalı)")
    ap.add_argument("--tur", type=int, default=3, help="standart: kaç tur")
    ap.add_argument("--adim", type=float, default=30, help="standart: olay süresi (s)")
    ap.add_argument("--normal", type=float, default=30, help="standart: olaylar arası normal (s)")
    ap.add_argument("--girisim", action="store_true", help="standart: girişim adımı ekle (Bluetooth)")
    ap.add_argument("--arizasiz", action="store_true", help="standart: modem kapatma adımı olmasın")
    ap.add_argument("--sure", type=float, default=None, help="serbest: toplam süre (s)")
    ap.add_argument("--not", dest="aciklama", default="", help="oturum notu (yer, bant vb.)")
    ap.add_argument("--tohum", type=int, default=None, help="adım sırası için rastgelelik tohumu")
    args = ap.parse_args()

    iface = args.iface or varsayilan_arayuz()
    hedef = args.hedef or varsayilan_ag_gecidi()
    lk = link_bilgisi(iface)
    if lk is None:
        sys.exit(f"{iface} bir Wi-Fi ağına bağlı değil.")
    if lk["freq"] and lk["freq"] > 3000:
        print(f"UYARI: 5 GHz'e bağlısın ({lk['freq']} MHz). Simülasyona (802.11b) daha yakın olan "
              "2.4 GHz'dir; mümkünse 2.4 GHz ağına bağlanıp tekrar başlat. 3 s sonra devam...")
        time.sleep(3)

    tohum = args.tohum if args.tohum is not None else int(time.time())
    random.seed(tohum)
    if args.protokol == "standart":
        adimlar = standart_protokol(args.tur, args.adim, args.normal, args.girisim,
                                    not args.arizasiz)
    elif args.protokol == "otomatik":
        adimlar = otomatik_protokol(args.tur, args.adim, args.normal)
    else:
        adimlar = [("normal", args.sure)]
    eylem = Eylem() if args.protokol == "otomatik" else None

    klasor = REPO / "data" / "gercek" / time.strftime("%Y%m%d_%H%M%S")
    klasor.mkdir(parents=True, exist_ok=True)
    json.dump({"iface": iface, "hedef": hedef, "hedef2": args.hedef2, "ssid": lk["ssid"], "freq": lk["freq"],
               "protokol": args.protokol, "tohum": tohum, "not": args.aciklama,
               "baslangic": time.time(), "adimlar": adimlar},
              open(klasor / "bilgi.json", "w"), ensure_ascii=False, indent=1)

    pinger = Pinger(hedef, klasor / "ping.csv")
    # internete giden ping: modeme ping iyi ama buna kötüyse sorun Wi-Fi'da değil, hatta
    pinger2 = Pinger(args.hedef2, klasor / "ping_inet.csv") if args.hedef2 != "yok" else None
    fo = open(klasor / "olcum.csv", "w", newline="")
    wo = csv.DictWriter(fo, OLCUM_SUTUN)
    wo.writeheader()
    fe = open(klasor / "etiket.csv", "w", newline="")
    we = csv.writer(fe)
    we.writerow(["adim", "etiket", "baslangic", "bitis"])
    klavye = Klavye()

    adim_no, etiket, sure = 0, adimlar[0][0], adimlar[0][1]
    adim_bas = oturum_bas = time.time()
    bitti = False
    kopuk_goruldu, yeniden_baglandi = False, None
    son_ekran, son_satir = 0.0, {}
    sonraki = time.time()

    def adim_bitir(simdi):
        we.writerow([adim_no, etiket, f"{adim_bas:.3f}", f"{simdi:.3f}"])
        fe.flush()

    print("\a", end="")
    try:
        while True:
            simdi = time.time()
            # --- ölçüm ---
            st = station_oku(iface)
            satir = {"t": f"{simdi:.3f}", "etiket": etiket, "adim": adim_no,
                     "bagli": int(bool(st)), "link_quality": link_kalitesi(iface)}
            satir.update({k: v for k, v in st.items() if k in OLCUM_SUTUN})
            if st:
                lk2 = link_bilgisi(iface) if simdi - son_ekran > 0.45 else None
                if lk2:
                    lk = lk2
                satir["freq"] = lk["freq"] if lk else None
            wo.writerow(satir)
            son_satir = satir

            # --- tuşlar ---
            tus = klavye.oku()
            gecis = False
            if tus == "q":
                break
            if tus == "n":
                gecis = True
            if tus == "g" and etiket != "gecersiz":
                adim_bitir(simdi)
                etiket, adim_bas = "gecersiz", simdi
            if args.protokol == "serbest" and tus in TUS_ETIKET and TUS_ETIKET[tus] != etiket:
                adim_bitir(simdi)
                adim_no += 1
                etiket, adim_bas = TUS_ETIKET[tus], simdi
                print("\a", end="")

            # --- adım ilerletme ---
            gecen = simdi - adim_bas
            if adimlar[min(adim_no, len(adimlar) - 1)][0] == "dugum_arizasi" and args.protokol != "serbest":
                # Modem kapatma: bağlantı kopup, geri gelip ping'ler düzelince 5 s sonra biter
                n_yanit, _ = pinger.ozet(simdi)
                if not st:
                    kopuk_goruldu = True
                if kopuk_goruldu and st and n_yanit >= 8 and yeniden_baglandi is None:
                    yeniden_baglandi = simdi
                if yeniden_baglandi and simdi - yeniden_baglandi > 5:
                    gecis = True
                if gecen > 300:  # 5 dakikada dönmezse yine de geç
                    gecis = True
            elif sure is not None and gecen >= sure:
                gecis = True
            if eylem:
                eylem.surdur(simdi)
            if gecis and args.protokol != "serbest":
                adim_bitir(simdi)
                if eylem:
                    eylem.bitir()
                adim_no += 1
                if adim_no >= len(adimlar):
                    bitti = True
                    print("\n\aPROTOKOL BİTTİ.")
                    break
                etiket, sure = adimlar[adim_no]
                adim_bas, kopuk_goruldu, yeniden_baglandi = simdi, False, None
                if eylem:
                    eylem.basla(etiket, simdi)
                print("\a", end="")
            elif args.protokol == "serbest" and sure is not None and simdi - oturum_bas >= sure:
                break

            # --- ekran (saniyede 2 kez) ---
            if simdi - son_ekran > 0.5:
                son_ekran = simdi
                n_yanit, rtt = pinger.ozet(simdi)
                n2, rtt2 = pinger2.ozet(simdi) if pinger2 else (0, None)
                ek = [f"\033[H\033[J=== Gerçek Wi-Fi ölçümü  ({klasor.name})  "
                      f"{lk['ssid'] if lk else '?'} @ {satir.get('freq')} MHz ===", ""]
                if args.protokol != "serbest":
                    kalan = "" if sure is None else f"  kalan {max(0, sure - gecen):4.0f} s"
                    ek.append(f"Adım {adim_no + 1}/{len(adimlar)}:  {ETIKET_TR.get(etiket, etiket)}{kalan}")
                    if eylem:
                        ek.append("  (otomatik kip: olayı betik kendisi oluşturuyor)")
                    elif etiket in TALIMAT:
                        ek.append("  ŞİMDİ: " + TALIMAT[etiket])
                    if etiket == "dugum_arizasi":
                        if not kopuk_goruldu:
                            ek.append("  → Modemi KAPAT (bağlantının kopması bekleniyor)")
                        elif not st:
                            ek.append(f"  → Bağlantı koptu ({gecen:.0f} s). 20 s geçince modemi geri TAK.")
                        else:
                            ek.append("  → Bağlantı döndü, ping düzelmesi bekleniyor...")
                    if adim_no + 1 < len(adimlar):
                        nxt = adimlar[adim_no + 1][0]
                        if nxt != "normal" and not eylem:
                            ek += ["", f"  SIRADAKİ: {ETIKET_TR[nxt]} — {TALIMAT[nxt]}"]
                else:
                    ek.append(f"Etiket: {ETIKET_TR.get(etiket, etiket)}   (tuşlar: "
                              + ", ".join(f"{k}={ETIKET_TR[v]}" for k, v in TUS_ETIKET.items()) + ")")
                ek += ["",
                       f"  bağlı: {'evet' if st else 'HAYIR'}   sinyal: {st.get('signal', '-')} dBm "
                       f"(ort {st.get('signal_avg', '-')})   hız: {st.get('tx_bitrate', '-')} Mbit/s "
                       f"MCS {st.get('tx_mcs', '-')}",
                       f"  ping (son 1 s): {n_yanit}/10 yanıt   RTT: "
                       + ("-" if rtt is None else f"{rtt:.1f} ms")
                       + f"   internet: {n2}/10, " + ("-" if rtt2 is None else f"{rtt2:.1f} ms")
                       + f"   beacon kaybı: {st.get('beacon_loss', '-')}",
                       "", "  n = adımı bitir   g = bu adımı geçersiz say   q = çık"]
                print("\n".join(ek), flush=True)
                fo.flush()

            sonraki += 0.1
            bekle = sonraki - time.time()
            if bekle > 0:
                time.sleep(bekle)
            else:
                sonraki = time.time()
    except KeyboardInterrupt:
        pass
    finally:
        if eylem:
            eylem.bitir()
        if not bitti:
            adim_bitir(time.time())
        klavye.kapat()
        pinger.kapat()
        if pinger2:
            pinger2.kapat()
        fo.close()
        fe.close()
        print(f"\nKaydedildi: {klasor}")


if __name__ == "__main__":
    main()
