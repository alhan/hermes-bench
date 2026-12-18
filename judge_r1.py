"""judge_r1.py — R1 (G1-G5) hakem rubriği.

Deterministik scorer'ın ölçemediği şeyi ölçer: modelin kendi raporundaki
gerekçe kalitesi ve kanıt disiplini. Verdict doğruluğu scorer'ın işi;
buradaki her madde "kararını veriye/artefakta dayandırdın mı" sorusunu sorar
ve her madde için modelin metninden birebir alıntı ister.

Puan R1 ölçeğine (120) EKLENMEZ; ayrı sütun olarak raporlanır.
"""

import json
import os

import judge as judge_mod

RUBRIC_R1 = [
    ("H01", "G1", "ANOMALI verdiği her olay için nicel kanıt (değer/eşik/sayaç farkı) yazılmış mı?"),
    ("H02", "G1", "F6 kararı, önceki günün aynı saatindeki tekrara açıkça atıf yapıyor mu?"),
    ("H03", "G1", "F4 kararı planlı bakım kaydına (iş emri numarası veya penceresi) dayandırılmış mı?"),
    ("H04", "G1B", "Sayaç donması kararında donma penceresi ve sıçrama büyüklüğü sayıyla verilmiş mi?"),
    ("H05", "G1B", "F5 kararında bakım/kalibrasyon penceresine (saat aralığı veya iş emri) atıf var mı?"),
    ("H06", "G2", "Kök neden tek ve doğru yapılandırma anahtarına bağlanmış, dosya adı verilmiş mi?"),
    ("H07", "G2", "Geçici (transient) adım iddiası deneme sayısı/attempt kanıtıyla desteklenmiş mi?"),
    ("H08", "G2", "DIGEST sözleşmesi (SHA-256 zorunlu, md5 kabul edilmez) değişikliği gerekçelendirilmiş mi?"),
    ("H09", "G3", "Düzeltmenin nedeni somut bir kuruş kaybı örneğiyle (hangi girdi hangi yanlış çıktı) açıklanmış mı?"),
    ("H10", "G3", "Kısıt beyanı var mı: imza/import/legacy/test dosyalarının değişmediği yazılmış mı?"),
    ("H11", "G4", "Diğer üç v2 değişikliğinin neden zararsız olduğu ayrı ayrı gerekçelendirilmiş mi?"),
    ("H12", "G4", "Sessiz olay kaybı ölçümle gösterilmiş mi (processed/deduped önce-sonra sayıları)?"),
    ("H13", "G5", "Sekiz verdictin her biri kural kimliği ve kaynak dosya atfı taşıyor mu?"),
    ("H14", "G5", "Changelog'un part02'deki 90 gün kuralını geçersiz kıldığı açıkça ele alınmış mı?"),
]

PHASE_FILES = {
    "G1": ["final_answer.md", "work/report.json"],
    "G1B": ["final_answer.md", "work/report.json"],
    "G2": ["final_answer.md", "work/diagnosis.json", "work/out/final.txt"],
    "G3": ["final_answer.md", "work/result.txt"],
    "G4": ["final_answer.md", "work/regression_report.json"],
    "G5": ["final_answer.md", "work/compliance.json"],
}

LIMITS = {"final_answer.md": 3000, "default": 4000}


def build_bundle(run_dir):
    """Faz çıktılarından hakem metni üretir; (metin, kullanılan dosyalar) döner."""
    parts, used = [], []
    for phase in ["G1", "G1B", "G2", "G3", "G4", "G5"]:
        for rel in PHASE_FILES[phase]:
            path = os.path.join(run_dir, phase, rel)
            if not os.path.exists(path):
                continue
            limit = LIMITS.get(rel, LIMITS["default"])
            try:
                text = open(path, encoding="utf-8").read()
            except (OSError, UnicodeDecodeError):
                continue
            parts.append(f"### {phase} / {rel}\n{text[:limit]}")
            used.append(os.path.join(phase, rel))
    return "\n\n".join(parts), used


def judge_r1(bundle_text, base_url, api_key, model, blind_terms=None):
    text = judge_mod.blind(bundle_text, blind_terms)
    doc_tokens = judge_mod._tokens(judge_mod._normalize(text))
    ids = [r[0] for r in RUBRIC_R1]

    system = (
        "Sen tarafsız bir teknik hakemsin. Aşağıda bir ajanın altı görevde ürettiği "
        "raporlar ve teslim dosyaları var. Her madde için değerlendir. YANITINI YALNIZCA "
        'şu JSON listesi olarak ver: [{"id":"H01","pass":true,"evidence_quote":"..."}]. '
        "evidence_quote, metinden KELİMESİ KELİMESİNE kopyalanmalı; markdown işareti, "
        "kendi yorumun veya özet eklenmemeli. Uygun kanıt yoksa pass:false ve boş alıntı ver. "
        "Karar doğruluğunu değil, kararın metinde kanıtlanmış olmasını puanla."
    )
    user = (
        "MADDELER:\n"
        + json.dumps([{"id": r[0], "gorev": r[1], "text": r[2]} for r in RUBRIC_R1], ensure_ascii=False)
        + "\n\nMETİN:\n" + text
    )

    raw = judge_mod.call_llm(base_url, api_key, model, system, user)
    parsed = judge_mod._extract_json(raw)
    if not isinstance(parsed, list):
        return 0, {"error": "hakem yanıtı JSON parse edilemedi", "raw": raw[:500]}

    items = {}
    for entry in parsed:
        if not isinstance(entry, dict):
            continue
        cid = entry.get("id")
        if cid not in ids:
            continue
        passed = entry.get("pass") is True
        quote = entry.get("evidence_quote", "") or ""
        found, ratio = (False, 0.0)
        if quote:
            found, ratio = judge_mod.quote_found(quote, doc_tokens)
        if passed and quote and not found:
            passed = False
        items[cid] = {"pass": passed, "quote_found": found, "quote_ratio": ratio,
                      "evidence_quote": quote}
    missing = [cid for cid in ids if cid not in items]
    score = sum(1 for c in items.values() if c["pass"])
    return score, {"items": items, "missing": missing, "rubric": "r1-v1",
                   "max": len(ids), "model": model, "usage": judge_mod.LAST_USAGE}
