#!/usr/bin/env bash
# Quant ariza haritasi — orkestrator. Fazlar sirali, her faz kaldigi yerden devam eder.
#   ./run_all.sh 20261126 [Q2,Q4,Q8] [--lite]
set -u
cd "$(dirname "$0")"

RUN=${1:?run-id gerekli, or: 20261126}
WHICH=${2:-Q2,Q4,Q8}
LITE=${3:-}
OUT="results/$RUN"
mkdir -p "$OUT" logs

Q2=Qwen38-UD-Q2-KXL-nomtp-262k
Q4=Qwen38-UD-Q4-KXL-nomtp-262k
Q8=Qwen38-UD-Q8-KXL-nomtp-248k

pick() { for k in $(echo "$WHICH" | tr ',' ' '); do
  case "$k" in Q2) echo $Q2;; Q4) echo $Q4;; Q8) echo $Q8;; *) echo "$k";; esac
done | paste -sd, -; }
MODELS=$(pick)

echo "[$(date '+%F %T')] RUN=$RUN MODELS=$MODELS LITE=$LITE" | tee -a logs/run.log

for M in $(echo "$MODELS" | tr ',' ' '); do
  echo "[$(date '+%F %T')] === $M ===" | tee -a logs/run.log
  echo "[$(date '+%F %T')] P1b logprob proxy" | tee -a logs/run.log
  python3 logprob_probe.py --models "$M" --out "$OUT" 2>&1 | tee -a "logs/$RUN.log"
  echo "[$(date '+%F %T')] P2 JSON bataryasi" | tee -a logs/run.log
  python3 json_probe.py --models "$M" --out "$OUT" 2>&1 | tee -a "logs/$RUN.log"
  echo "[$(date '+%F %T')] P4 eksenler" | tee -a logs/run.log
  python3 axes_probe.py --models "$M" --out "$OUT" 2>&1 | tee -a "logs/$RUN.log"
  if [ "$LITE" != "--lite" ]; then
    echo "[$(date '+%F %T')] P3 yazma (sinirsiz butce)" | tee -a logs/run.log
    python3 write_probe.py --models "$M" --out "$OUT" --repeats 3 --abort-sec 600 2>&1 | tee -a "logs/$RUN.log"
  fi
done

echo "[$(date '+%F %T')] skorlama" | tee -a logs/run.log
python3 score.py --run "$OUT" --out "docs/quant-ariza-haritasi-$RUN.md" 2>&1 | tee -a "logs/$RUN.log"
echo "[$(date '+%F %T')] BITTI" | tee -a logs/run.log
