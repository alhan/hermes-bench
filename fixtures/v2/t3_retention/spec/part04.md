# Erişim Kontrolü (part 04/08)

## Rol Tabanlı Erişim (RBAC)
- Roller: admin, ops, reader, auditor.
- Roller 90 günde bir gözden geçirilir; kullanılmayan erişim kaldırılır.
- Üretim verisine doğrudan erişim yalnızca admin rolündedir ve kayıt altına alınır.

## Kimlik Doğrulama
- MFA zorunludur (tüm roller).
- API anahtarları 90 günlik ömür ile verilir.
