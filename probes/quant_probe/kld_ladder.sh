#!/usr/bin/env bash
# P1 — KLD merdiveni (SUNUCU TARAFI, SU AN BLOKE).
#
# 26 Kas 2026 durumu: llama-perplexity (build 1431, $HOME/hermes/llama.cpp/build/bin)
# `--help` cagrisinda dahi segfault veriyor; alternatif build yok.
# Bu yuzden mekanik sinyal bu kosuda logprob_probe.py (istemci tarafi proxy) ile alindi.
#
# Sunucu tarafi duzeltildiginde calistirilacak adimlar (VRAM'i bosaltmak icin llama-swap
# modellerinin unload edilmesi sart; 2x3090'da Q8 ~28 GB + Q2 ~9 GB ayni anda sigar):

set -u
MODELS_DIR=${LLAMA_MODELS_DIR:-$HOME/llama-models}
Q2=$MODELS_DIR/qwen38-ud2/Qwen3.8-27B-UD-Q2_K_XL.gguf
Q4=$MODELS_DIR/qwen38-ud4/Qwen3.8-27B-UD-Q4_K_XL.gguf
Q8=$MODELS_DIR/qwen38-ud8/Qwen3.8-27B-UD-Q8_K_XL.gguf
BIN=$HOME/hermes/llama.cpp/build/bin/llama-perplexity
CORP_TR=$HOME/kld/tr_nesir.txt
CORP_JSON=$HOME/kld/json_korpus.txt

echo "ONCE: $BIN --help calisiyor mu? (segfault varsa dur)"
$BIN --help >/dev/null 2>&1 || { echo "llama-perplexity kullanilamiyor — P1 atlandi"; exit 3; }

# llama-swap modelleri bosalt (TTL 1 saat; API'de unload yolu varsa onu kullan)
curl -s -X POST http://127.0.0.1:11435/api/models/unload >/dev/null 2>&1 || true
sleep 20
nvidia-smi --query-gpu=memory.used --format=csv,noheader

for C in "$CORP_TR" "$CORP_JSON"; do
  for M in "$Q2" "$Q4"; do
    echo "=== $(basename "$M") vs Q8 · $(basename "$C") ==="
    $BIN -m "$M" --kl-divergence-base "$Q8" -f "$C" -c 512 --chunks 40 \
      -ngl 999 --split-mode layer 2>&1 | tee -a $HOME/kld/kld.log | tail -20
  done
done

# Yorumlama: ortalama KLD + p95 KLD; yuksek sapmali token listesi JSON sozdizimi/rakam
# kategorisinde yogunlasirsa §4 JSON hatalari mekanik olarak aciklanir.
