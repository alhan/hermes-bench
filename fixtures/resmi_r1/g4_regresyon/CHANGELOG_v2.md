# CHANGELOG v2

v1 -> v2 değişiklikleri:

1. dedup: "performans: hash tabanlı dedup" — dedup anahtarı hash tabanlı yapıldı.
2. retry: "backoff'a jitter eklendi" — backoff hesaplamasına jitter eklendi.
3. batching: "flush eşiği 100→50" — batch flush eşiği düşürüldü.
4. dlq: "docstring temizliği" — docstring sadeleştirildi.
