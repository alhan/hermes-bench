"""report_r1.py — resmî set R1 canary/koşu raporu (tek sayfa HTML + düz metin).

Kullanım: .venv/bin/python report_r1.py results/<run_id> [--out report.html]
score_report.json'daki G1-G5 alt-puanlarını ve telemetriyi okur; HTML çubuk görseli üretir.
Tekrarlı koşularda ilk tekrarı (run1) raporlar; kanarya koşuları n=1'dir.
"""

import json
import os
import sys

BASELINES = {
    "G1": [("pasif", 0), ("laçka", 8), ("altın", 20)],
    "G1B": [("pasif", 0), ("laçka", 8), ("altın", 20)],
    "G2": [("pasif", 0), ("laçka", 6), ("altın", 20)],
    "G3": [("pasif", 0), ("laçka", 18), ("altın", 20)],
    "G4": [("pasif", 0), ("laçka", 10), ("altın", 20)],
    "G5": [("pasif", 0), ("laçka", 12.5), ("altın", 20)],
}
TASK_NAME = {"G1": "Şüpheli Satırlar", "G1B": "Şüpheli Satırlar (iki sensör)",
             "G2": "chain-doctor+retry", "G3": "surgical",
             "G4": "Regresyon", "G5": "span retention"}


def load_run(run_dir):
    out = []
    if not os.path.isdir(run_dir):
        return out
    for mid in sorted(os.listdir(run_dir)):
        srp = os.path.join(run_dir, mid, "run1", "score_report.json")
        if not os.path.isfile(srp):
            continue
        sr = json.load(open(srp))
        out.append((mid, sr))
    return out


def _k(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "-"
    return "%.1fk" % (v / 1000) if v >= 1000 else "%d" % v


def _sum_tel(sr, key, tel_key=None):
    v = sr.get(key)
    if v:
        return v
    tel_key = tel_key or key
    return sum((t.get(tel_key) or 0) for t in (sr.get("telemetries") or {}).values())


def _avg_ctx(sr):
    p, a = sr.get("total_prompt_tokens"), sr.get("total_api_calls")
    if not a:
        teles = sr.get("telemetries") or {}
        p = sum((t.get("prompt_tokens") or 0) for t in teles.values())
        a = sum((t.get("api_call_count") or 0) for t in teles.values())
    return p / a if a else None


def _cell(sc):
    if sc is None:
        return "<td>-</td>"
    a = max(0.0, min(1.0, float(sc) / 20.0))
    bg = "rgba(76,139,245,%.2f)" % (a * 0.35)
    return "<td style='background:%s'>%s</td>" % (bg, ("%g" % sc))


def _table(models):
    head = ("<tr><th>model</th><th>G1</th><th>G1B</th><th>G2</th><th>G3</th><th>G4</th><th>G5</th>"
            "<th>ham</th><th>ceza</th><th>final</th><th>süre</th><th>ctx</th><th>msg</th>"
            "<th>in</th><th>out</th><th>$</th></tr>")
    body = []
    for mid, sr in sorted(models, key=lambda x: (x[1].get("final") or 0), reverse=True):
        ph = sr.get("phases") or {}
        cells = "".join(_cell(ph.get(g)) for g in ("G1", "G1B", "G2", "G3", "G4", "G5"))
        teles = sr.get("telemetries") or {}
        msg = _sum_tel(sr, "message_count") or None
        wall = sr.get("total_wall_sec")
        body.append(
            "<tr><td class='m'>%s</td>%s<td>%s</td><td>%s</td><td class='fin'>%s</td>"
            "<td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
            % (mid, cells, ("%g" % sr.get("raw")) if sr.get("raw") is not None else "-",
               ("-%g" % sr.get("penalties")) if sr.get("penalties") else "0",
               ("%g" % sr.get("final")) if sr.get("final") is not None else "-",
               ("%d dk" % round(wall / 60.0)) if wall else "-",
               _k(_avg_ctx(sr)), msg if msg else "-",
               _k(_sum_tel(sr, "total_prompt_tokens", "prompt_tokens")),
               _k(_sum_tel(sr, "total_completion_tokens", "completion_tokens")),
               sr.get("total_cost_usd") if sr.get("total_cost_usd") else "0"))
    return "<table>%s%s</table>" % (head, "".join(body))


def html(run_id, models, meta=None):
    meta = meta or {}
    soul = meta.get("soul")
    if isinstance(soul, dict):
        soul = soul.get("condition")
    mline = " · ".join(x for x in (
        "koşu: %s" % run_id,
        "set: %s (scale %s)" % (meta.get("set"), meta.get("scale")) if meta.get("set") else None,
        "soul: %s" % soul if soul else None,
        "fixture sha: %s" % meta["fixtures_sha256"][:8] if meta.get("fixtures_sha256") else None,
        "%d model" % len(models),
    ) if x)
    note = ("<div class='warn'>Bu koşu R1 v1.0 fixture'larıyla yapıldı. Set 4 Aralık'ta sertleştirildi "
            "(G2/G3/G5 + G1/F4); bu sayfa tarihsel malzemedir, yeni canary ile doğrudan karşılaştırılmaz.</div>"
            if (meta.get("fixtures_sha256") or "").startswith("3e3695") else "")
    rows = []
    for mid, sr in models:
        phases = sr.get("phases", {})
        details = sr.get("details", {})
        teles = sr.get("telemetries", {})
        cards = []
        for g in ("G1", "G1B", "G2", "G3", "G4", "G5"):
            sc = phases.get(g, 0)
            pct = sc / 20 * 100
            pts = (details.get(g) or {}).get("points", {}) if isinstance(details.get(g), dict) else {}
            chips = "".join("<span class='chip'>%s=%s</span>" % (k, v)
                            for k, v in pts.items() if not k.startswith("h_"))
            t = teles.get(g) or {}
            ctx = (t.get("prompt_tokens") or 0) / t["api_call_count"] if t.get("api_call_count") else None
            meta = "ctx %s · in %s · out %s · tur %s · msg %s · %ss · $%s" % (
                _k(ctx), _k(t.get("prompt_tokens")), _k(t.get("completion_tokens")),
                t.get("total_turns", "-"), t.get("message_count", "-"),
                t.get("wall_time_sec", "-"), t.get("cost_usd", "-"))
            cards.append(
                "<div class='card'><div class='tname'>%s <b>%s/20</b></div>"
                "<div class='bar'><div class='fill' style='width:%s%%'></div></div>"
                "<div class='chips'>%s</div><div class='meta'>%s</div></div>"
                % (g, sc, pct, chips, meta))
        total = sr.get("final", 0)
        scale = sr.get("scale", 100)
        rows.append(
            "<h3>%s <span class='tot'>%s/%s</span></h3>"
            "<div class='meta'>toplam %ss · tur %s · msg %s · in %s · out %s · $%s</div>%s"
            % (mid, total, scale, sr.get("total_wall_sec", "-"), sr.get("total_turns", "-"),
               sr.get("message_count", "-"), _k(sr.get("total_prompt_tokens")),
               _k(sr.get("total_completion_tokens")), sr.get("total_cost_usd", "-"),
               "".join(cards)))
    return """<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8">
<title>hermes-bench R1 — %s</title><style>
body{font-family:system-ui,sans-serif;max-width:980px;margin:24px auto;padding:0 16px;color:#1a1a1a}
h1{font-size:20px;margin-bottom:2px}h2{color:#555;font-size:13px;font-weight:normal;margin-top:0}
h3{margin-top:26px}
table{border-collapse:collapse;width:100%%;font-size:12px;margin:16px 0}
th,td{border:1px solid #e3e3e3;padding:4px 6px;text-align:right}
th{background:#f7f8fa;font-weight:600}
td.m{text-align:left;font-family:monospace}
td.fin{font-weight:700;color:#0a7}
.warn{background:#fff6e5;border:1px solid #f0d9a8;border-radius:6px;padding:8px 12px;font-size:12px;color:#7a5b12}
.card{border:1px solid #e3e3e3;border-radius:8px;padding:10px 14px;margin:10px 0}
.tname{font-weight:600;margin-bottom:6px}.tot{float:right;color:#0a7}
.bar{background:#f0f0f0;border-radius:6px;height:14px;overflow:hidden}
.fill{background:#4c8bf5;height:100%%}
.chips{margin-top:6px}.chip{display:inline-block;background:#f4f6fa;border-radius:4px;
padding:2px 6px;margin:2px;font-size:12px;font-family:monospace}
.meta{color:#888;font-size:12px;margin-top:4px}
</style></head><body><h1>hermes-bench — resmî set R1</h1><h2>%s</h2>%s%s%s</body></html>""" % (
        run_id, mline, note, _table(models), "".join(rows))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    run_dir = args[0] if args else ""
    out = "report_r1.html"
    if "--out" in sys.argv:
        out = sys.argv[sys.argv.index("--out") + 1]
    if not run_dir or not os.path.isdir(run_dir):
        print("kullanım: report_r1.py results/<run_id> [--out report.html]")
        sys.exit(1)
    run_id = os.path.basename(run_dir.rstrip("/"))
    models = load_run(run_dir)
    if not models:
        print("score_report.json bulunamadı (koşu bitmedi mi?)")
        sys.exit(1)
    out_path = os.path.join(run_dir, out)
    manifest = {}
    mp = os.path.join(run_dir, "manifest.json")
    if os.path.isfile(mp):
        try:
            manifest = json.load(open(mp))
        except (OSError, ValueError):
            manifest = {}
    open(out_path, "w").write(html(run_id, models, manifest))

    # düz metin tablo
    print("koşu:", run_id)
    for mid, sr in models:
        print("\n== %s — final %s/%s (ham %s, ceza %s) ==" % (
            mid, sr.get("final"), sr.get("scale", 100), sr.get("raw"), sr.get("penalties")))
        for g in ("G1", "G1B", "G2", "G3", "G4", "G5"):
            t = (sr.get("telemetries") or {}).get(g) or {}
            print("  %-4s %-16s %s/20 · tur %s · tool %s · %ss · $%s" % (
                g, TASK_NAME[g], sr.get("phases", {}).get(g, 0),
                t.get("total_turns", "-"), t.get("tool_calls_total", "-"),
                t.get("wall_time_sec", "-"), t.get("cost_usd", "-")))
    print("\nrapor:", out_path)


if __name__ == "__main__":
    main()
