#!/usr/bin/env bash
# Arıza teşhisi modeli için etiketli veri üretir (--scenario=mixed).
#
# Her koşu 600 s: arka planda hafif sönümleme, üstüne sırayla 5 tür olay (engel, girişim,
# jamming, düğüm arızası, tıkanıklık), aralarında normal dönemler. Her koşudan üç dosya:
#   .link.csv  : link başına 1 s'lik ölçümler (teslim oranı, SNR, gecikme)
#   .node.csv  : düğüm başına kanal meşguliyeti ve gönderim süresi
#   .ev.csv    : olayların türü, zamanı, etkilediği düğümler (doğru cevap = etiket)
#
# Model yönlendirme yöntemine bağlı kalmasın diye üç yöntemle de veri üretilir (trafik
# farklı yollardan aktığı için ölçümler de farklıdır). Genelleme testi için ayrıca rastgele
# yerleşimli 20 düğümlük ağlar: seed 1-20 sadece test (hiçbir modelin eğitiminde yok),
# seed 21-60 "çeşitli topolojiyle" eğitilen model için ek eğitim verisi.
#
# Kullanım:
#   ./scripts/make_teshis_data.sh                 # tam matris (var olan koşular atlanır)
#   SEEDS=5 ROUTINGS=aodv ./scripts/make_teshis_data.sh
# Çıktı: data/teshis/<topoloji>__<yöntem>__<seed>.{link,node,ev}.csv
set -e
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
NS3_DIR="${NS3_DIR:-$HOME/Documents/_projects/ns-allinone-3.44/ns-3.44}"
OUT="$REPO_DIR/data/teshis"
SEEDS="${SEEDS:-60}"              # ızgara: seed 1..SEEDS (eğitim/doğrulama/test ayrımı Python'da)
RANDOM_SEEDS="${RANDOM_SEEDS:-20}" # rastgele yerleşim: seed 1..RANDOM_SEEDS (genelleme testi)
# Rastgele yerleşim EĞİTİM verisi (çeşitli topolojiyle eğitilen model için): seed 21..60
RANDOM_TRAIN_SEEDS="${RANDOM_TRAIN_SEEDS:-21-60}"
RANDOM_TRAIN_ROUTINGS="${RANDOM_TRAIN_ROUTINGS:-aodv ai}"
ROUTINGS="${ROUTINGS:-aodv olsr ai}"
SIMTIME="${SIMTIME:-600}"
JOBS="${JOBS:-$(($(nproc) - 1))}"
mkdir -p "$OUT"

cd "$NS3_DIR"

# Tek bir koşu (betik paralel işler için kendini bu modda çağırır)
if [[ "$1" == "--one" ]]; then
    topo="$2"; routing="$3"; seed="$4"
    base="$OUT/${topo}__${routing}__${seed}"
    rm -f "$base.link.csv" "$base.node.csv" "$base.ev.csv"
    opts="--routing=$routing"
    # AI: model v3 (ana deneylerdeki seçim), ideal kontrol düzlemi
    [[ "$routing" == "ai" ]] && opts="--routing=ai --aiPredictor=linear3"
    [[ "$topo" == "random20" ]] && opts="$opts --topology=random --nodes=20"
    if ./ns3 run --no-build "ai_routing $opts --scenario=mixed --seed=$seed \
        --simTime=$SIMTIME --csv=/dev/null --linkCsv=$base.link.csv \
        --nodeCsv=$base.node.csv --eventsCsv=$base.ev.csv" > "$base.log" 2>&1; then
        touch "$base.done" # yarım kalan koşular bir sonraki çalıştırmada yenilenir
    else
        echo "   HATA: $topo $routing $seed (ayrıntı: $base.log)"
    fi
    exit 0
fi

./ns3 build ai_routing > /dev/null
JOBLIST="$(mktemp)"
for routing in $ROUTINGS; do
    for seed in $(seq 1 "$SEEDS"); do
        [[ -f "$OUT/grid__${routing}__${seed}.done" ]] || echo "grid $routing $seed" >> "$JOBLIST"
    done
done
for seed in $(seq 1 "$RANDOM_SEEDS"); do
    [[ -f "$OUT/random20__aodv__${seed}.done" ]] || echo "random20 aodv $seed" >> "$JOBLIST"
done
if [[ -n "$RANDOM_TRAIN_SEEDS" ]]; then
    for routing in $RANDOM_TRAIN_ROUTINGS; do
        for seed in $(seq "${RANDOM_TRAIN_SEEDS%-*}" "${RANDOM_TRAIN_SEEDS#*-}"); do
            [[ -f "$OUT/random20__${routing}__${seed}.done" ]] || \
                echo "random20 $routing $seed" >> "$JOBLIST"
        done
    done
fi
n=$(wc -l < "$JOBLIST")
echo "$n simulasyon kosturulacak ($JOBS paralel)"
< "$JOBLIST" xargs -P "$JOBS" -L 1 "$REPO_DIR/scripts/make_teshis_data.sh" --one
rm -f "$JOBLIST"
echo "Bitti: $OUT"
