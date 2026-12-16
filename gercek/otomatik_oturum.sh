#!/usr/bin/env bash
# İnsansız gerçek Wi-Fi ölçüm oturumu: önce 2.4 GHz, sonra 5 GHz.
# Her bantta olcum.py --protokol otomatik (tıkanıklık = paralel indirme,
# düğüm arızası = bu bilgisayarın Wi-Fi radyosu 15 s kapalı).
# Bant seçimi NetworkManager bağlantı ayarıyla yapılır; sonunda (hata olsa da) eski
# hâline ("" = otomatik) döndürülür ve radyo açılır.
#
# Kullanım: ./gercek/otomatik_oturum.sh            (TUR=5 varsayılan; tur başı ~2 dk)
# Uyarı: ölçüm boyunca internet her düğüm arızasında ~20 s kesilir; her tıkanıklık
# adımı ~400 MB indirir.
set -u
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BAG="${BAG:-$(nmcli -t -f NAME,TYPE con show --active | grep 802-11-wireless | cut -d: -f1 | head -1)}"
TUR="${TUR:-5}"
IFACE="${IFACE:-wlo1}"

geri_al() {
    nmcli radio wifi on
    nmcli connection modify "$BAG" 802-11-wireless.band ""
    nmcli connection up "$BAG" > /dev/null 2>&1
    echo "Bant ayarı eski hâline (otomatik) döndürüldü."
}
trap geri_al EXIT

bant() {  # $1: bg (2.4 GHz) | a (5 GHz)
    nmcli connection modify "$BAG" 802-11-wireless.band "$1"
    for i in 1 2 3; do
        nmcli connection up "$BAG" > /dev/null 2>&1 && break
        sleep 5
    done
    sleep 5
    iw dev "$IFACE" link | grep freq
}

for b in ${BANTLAR:-bg a}; do
    echo "=== Bant: $b  ($(date +%T)) ==="
    bant "$b"
    python3 "$REPO_DIR/gercek/olcum.py" --protokol otomatik --tur "$TUR" \
        --iface "$IFACE" --not "otomatik oturum, bant $b" < /dev/null > /dev/null 2>&1
    echo "   bitti: $(ls -d "$REPO_DIR"/data/gercek/2026*/ | tail -1)"
done
echo "Bitti"
