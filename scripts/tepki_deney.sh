#!/usr/bin/env bash
# Teşhise göre tepki deneyi (aşama 1: kâhin teşhis).
#
# mixed senaryosu (600 s, her olay türünden ~3), seed 101..(100+SEEDS): teşhis verisiyle
# (seed 1-60) çakışmaz. Her koşudan saniye saniye teslim kaydı (--replayLog) ve olay listesi
# (--eventsCsv) alınır; analysis/tepki.py olay türü bazında teslim oranını karşılaştırır.
#
# Yöntemler (CONFIGS): ad=parametreler. AI tahmincisi her yerde linear3 (ana model).
#
# Kullanım:
#   ./scripts/tepki_deney.sh                    # tam deney (var olanlar atlanır)
#   SEEDS=5 PLANE=inband ./scripts/tepki_deney.sh
# Çıktı: data/tepki/<düzlem>/<yöntem>__<seed>.{replay.json,ev.csv,res.csv}
set -e
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
NS3_DIR="${NS3_DIR:-$HOME/Documents/_projects/ns-allinone-3.44/ns-3.44}"
PLANE="${PLANE:-ideal}"
OUT="$REPO_DIR/data/tepki/$PLANE"
SEEDS="${SEEDS:-30}"
SIMTIME="${SIMTIME:-600}"
JOBS="${JOBS:-$(($(nproc) - 1))}"
AI="--routing=ai --aiPredictor=linear3 --controlPlane=$PLANE"
declare -A CFG=(
    [aodv]="--routing=aodv"
    [olsr]="--routing=olsr"
    [ai]="$AI"
    [ai_nodefail]="$AI --aiReact=nodefail"
    [ai_obstacle]="$AI --aiReact=obstacle"
    [ai_interference]="$AI --aiReact=interference"
    [ai_congestion]="$AI --aiReact=congestion"
    [ai_probe]="$AI --aiReact=probe"
    [ai_all]="$AI --aiReact=all"
    # Seçilmiş birleşim: ilk deneyde zararlı çıkan tıkanıklık ve etkisiz engel tepkisi çıkarıldı
    [ai_secilen]="$AI --aiReact=nodefail,interference,probe"
)
CONFIGS="${CONFIGS:-${!CFG[*]}}"
mkdir -p "$OUT"
cd "$NS3_DIR"

if [[ "$1" == "--one" ]]; then
    name="$2"; seed="$3"
    base="$OUT/${name}__${seed}"
    rm -f "$base".*
    if ./ns3 run --no-build "ai_routing ${CFG[$name]} --scenario=mixed --seed=$seed \
        --simTime=$SIMTIME --csv=$base.res.csv --replayLog=$base.replay.json \
        --eventsCsv=$base.ev.csv" > "$base.log" 2>&1; then
        touch "$base.done"
    else
        echo "   HATA: $name $seed (ayrıntı: $base.log)"
    fi
    exit 0
fi

./ns3 build ai_routing > /dev/null
export PLANE SIMTIME
JOBLIST="$(mktemp)"
for seed in $(seq 101 $((100 + SEEDS))); do
    for name in $CONFIGS; do
        # AODV/OLSR'de kontrol düzlemi yok: iki düzlemde aynı koşu, ideal klasöründe bir kez
        if [[ "$PLANE" != "ideal" && ( "$name" == "aodv" || "$name" == "olsr" ) ]]; then
            continue
        fi
        [[ -f "$OUT/${name}__${seed}.done" ]] || echo "$name $seed" >> "$JOBLIST"
    done
done
n=$(wc -l < "$JOBLIST")
echo "$n simulasyon kosturulacak ($JOBS paralel, duzlem $PLANE)"
< "$JOBLIST" xargs -P "$JOBS" -L 1 "$REPO_DIR/scripts/tepki_deney.sh" --one
rm -f "$JOBLIST"
echo "Bitti: $OUT"
