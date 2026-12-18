# T26 v1 — ekran aşaması

Harici 26 item'lık davranış bataryasının bench02 sürümü. **Test grubu değil, baraj:**
R1'in önüne konur, R1 puanıyla aynı tabloya girmez.

- `bench_t26.py` — item seti birebir korunmuş harness + ölçüm düzeltmeleri
  (invalid/truncated ayrımı, resume'da retry, keyword yalnız content, mod+SHA kaydı).
  9 Ara: retry etkin tavanı gerçekten 2 katlar (2000→4000; doğrulama E1 — eski
  `mt*2` tabanın altında kalıyordu), `g_l4` content-only'ye çevrildi (E8).
- Testler: `../../tests/test_bench_t26.py` (ağ gerekmez, 8 test).

```bash
BENCH_BASE=http://127.0.0.1:11435/v1 BENCH_THINK=0 BENCH_OUT=~/t26_out \
  .venv/bin/python screen/t26/bench_t26.py <model>
```

Okuma kuralı: `score/scored` + `unscored`. Puanlanmayan (invalid/truncated) item
modele yazılmaz; base hata verirse önce endpoint düzeltilir, sonra skor okunur.
Baraj kuralı (doğrulama P0.2): 7 baraj item'ının (X2, C3, I3, X3, X1, C1, C2)
herhangi biri truncated/invalid ise o koşunun skoru OKUNMAZ — endpoint/tavan
düzeltilip yeniden koşılır (resume yalnız puanlanmayan item'ları yeniden dener).
Baraj ölçütü (uygunluk analizi §3): ayrıştırıcı 5 item (X2, C3, I3, X3, X1) + C1/C2.

Ayrıntı: `docs/test26-uygunluk-analizi-20261208.md`, `docs/r1v13-set-ayari-20261208.md`.
