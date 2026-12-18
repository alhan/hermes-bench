#!/bin/sh
# B4 ana koşu — 4 Aralık 2026
# Kadro: deepseek-flash (bulut çapa) + qwen38-256k (Aphrodite, üretim modeli)
#        + screen_r1 seçimi 5 llama (gemma-31b, q6, q3, q8, small-qwen-27b)
# Gerekçe: docs/rapor-screen-r1-20261204.md §6.1
# n=5, S2, resmi_r1 (100), preflight 1800 sn (model yüklemeleri talebe göre)
cd "$(dirname "$0")" || exit 1
exec .venv/bin/python runner.py \
  --models deepseek-flash,qwen38-256k,best-gemma-31b-162k,qwen38-ud-q6-kxl-nomtp-262k,qwen38-ud-q3-kxl-nomtp-262k,qwen38-ud-q8-kxl-nomtp-248k,small-qwen-27b-iq4nl-50tps \
  --repeats 5 --set resmi_r1 --soul s2 \
  --preflight-timeout 1800 --preflight-interval 30 --preflight-probe-timeout 120 \
  --run-id b4_main_20261204
