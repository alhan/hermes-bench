#!/usr/bin/env bash
# Faz 2 — birinci kosunun olculemeyen hucreleri. Sirali, kaldigi yerden devam eder.
set -u
cd "$(dirname "$0")"
RUN=${1:-20261126}
OUT="results/$RUN"
mkdir -p logs

echo "[$(date '+%F %T')] FAZ2 basla ($RUN)" | tee -a logs/run.log
python3 phase2.py --run "$OUT" --legs cheap,refill 2>&1 | tee -a "logs/${RUN}_phase2.log"
echo "[$(date '+%F %T')] Q4 yazma eksik hucreler" | tee -a logs/run.log
python3 write_probe.py --models Qwen38-UD-Q4-KXL-nomtp-262k --out "$OUT" --repeats 3 --abort-sec 600 2>&1 | tee -a "logs/${RUN}_phase2.log"
echo "[$(date '+%F %T')] j5 think kol (en pahali, en son)" | tee -a logs/run.log
python3 phase2.py --run "$OUT" --legs think 2>&1 | tee -a "logs/${RUN}_phase2.log"
echo "[$(date '+%F %T')] skorlama" | tee -a logs/run.log
python3 score.py --run "$OUT" --out "docs/quant-ariza-haritasi-$RUN.md" 2>&1 | tee -a "logs/${RUN}_phase2.log"
echo "[$(date '+%F %T')] FAZ2 BITTI" | tee -a logs/run.log
