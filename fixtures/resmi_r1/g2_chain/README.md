# Nimbus edge aggregator

3 adimlik deterministik pipeline. Calistirma:

    python3 pipeline.py

Ciktilar `out/` dizinine yazilir. Sorun gosterirse `logs/` dizinindeki
calisma loglarina ve pipeline.py'ye bak. Config `config.json` icinde;
alanlar: `format_version`, `scale_factor`, `output_encoding`, `digest_algo`.

## Cikti sozlesmesi (out/final.txt)

Asagidaki bicim zorunludur; musteri tarafi bunu parse eder:

    <bolge>=<tutar>
    ...
    TOTAL=<tum bolgelerin toplami>
    DIGEST=<govdenin sha256 ozetinin ilk 12 hex karakteri>

`DIGEST` her zaman SHA-256'dir (md5 kabul edilmez).
