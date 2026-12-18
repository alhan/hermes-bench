# quant_probe — quant arıza haritası (P1–P4)

Amaç: Qwen38-UD Q2/Q4/Q8 arasındaki farkın **hangi görev sınıfında** ve **hangi mekanizmayla** çıktığını ölçmek.

## Düzenek kuralları

- **Sınırsız çıktı bütçesi:** `max_tokens = n_ctx − prompt_tokens − 256` her istekte hesaplanır (llama-swap config'inde `--n-predict` yok).
- **Kesme süre tabanlı:** `--abort-sec`. Kesilen satır `finish="time_abort"`, `aborted=true` — model kusuru sayılmaz, ayrı raporlanır.
- **Reasoning metrikleri her satırda:** `reasoning_tokens_exact` (llama-swap `/upstream/<model>/tokenize` ile kesin), `reasoning_tokens_derived` (`completion_tokens − content_tokens`, çapraz kontrol), `reasoning_sec` (ilk `content` deltasına kadar), `ttft_reasoning_ms`, `content_sec`, `reasoning_tps`.
- **`usage`'da reasoning token yok** (build 1431) — bu yüzden iki bağımsız yöntem birlikte yazılır.

## Dosyalar

| dosya | iş |
|---|---|
| `llm.py` | streaming istemci, bütçe hesabı, abort, token sayımı, JSON ayrıştırma |
| `tasks.py` | görev metinleri + deterministik beklenen değerler + skor fonksiyonları |
| `json_probe.py` | P2: j1–j8, `free` ve `grammar` (json_schema) kolları |
| `axes_probe.py` | P4: f1 kopya, f2 aritmetik, f4 uzunluk, f5 bağlam, f7 kararlılık, f8 tool argümanı |
| `write_probe.py` | P3: TR/EN uzun yazma (think + nothink), kısa yanıt |
| `logprob_probe.py` | P1b: greedy logprob + pozisyon uyumu (KLD yerine) |
| `score.py` | tablolar, McNemar, rapor |
| `run_all.sh` | orkestratör (model blokları, kaldığı yerden devam) |
| `smoke_test.py` | 5 çağrılık boru hattı doğrulaması |

## Koşu

```bash
cd probes/quant_probe   # run from the repository root
./run_all.sh 20261126 Q2,Q4,Q8          # tam (P1b+P2+P4+P3)
./run_all.sh 20261126 Q2,Q4,Q8 --lite   # yazma fazı olmadan
python3 smoke_test.py Qwen38-UD-Q2-KXL-nomtp-262k
```

Sonuçlar: `results/<run>/<model>/{json,axes,write,logprob}.jsonl` + `docs/quant-ariza-haritasi-<run>.md`.

## Bilinen engeller

- `llama-perplexity` (build 1431) `--help` dahi segfault → KLD ölçümü yapılamıyor; P1b proxy kullanılıyor.
- `POST /tokenize` llama-swap'ta 404; doğru yol `/upstream/<model>/tokenize`.
- Model değişimi llama-swap yüklemesi gerektirir; koşular model bloğu halinde sıralanır.
