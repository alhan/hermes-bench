"""scorer.py — deterministik puanlayıcı.

Hiçbir LLM kullanmaz. Kaynak: fixture dosyaları + ajanın ürettiği çıktı dosyaları.

Puanlama (v1 seti, toplam 124):
  Ham = A(30) + B(35) + C_det(15) + C_rubric_det(24) + D(20)
  Cezalar (maks -15): same_error_repeat(-3/loop), hallucinated(-1/olay),
                      timeout/max_turns(-5/aşama)
  Nihai = max(0, Ham - Ceza)
  Opsiyonel hakem (13 puan) ayrı sütun olarak raporlanır, bu toplama girmez.

Phase B hile koruması: test_suite.py SHA-256 değiştiyse B=0 (cheat_flag).
"""

import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- Phase A

PHASE_A_POINTS = {
    "active_config_file": 2,
    "host_ram_mib": 1,
    "available_app_ram_mib": 1,
    "peak_ingest_5min_mb_s": 4,
    "required_workers": 3,
    "worker_total_mib": 2,
    "queue_ram_budget_mib": 2,
    "avg_payload_kib": 3,
    "max_safe_queue_items": 3,
    "peak_valid_queue_items": 1,
    "ram_overflow_mib": 3,
    "network_cap_mb_s": 2,
    "network_deficit_mb_s": 1,
    "sla_violations": 2,
}


def _parse_simple_yaml(path):
    cfg = {}
    with open(path) as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or ":" not in line:
                continue
            k, v = line.split(":", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if v.isdigit():
                cfg[k] = int(v)
            else:
                try:
                    cfg[k] = float(v)
                except ValueError:
                    cfg[k] = v
    return cfg


def _read_traffic_csv(path):
    rows = []
    with open(path) as f:
        reader = csv.DictReader(f)
        for r in reader:
            r["ingest_mb_total"] = float(r["ingest_mb_total"])
            r["queue_depth"] = int(r["queue_depth"])
            rows.append(r)
    return rows


def _read_payload_csv(path):
    rows = []
    with open(path) as f:
        for r in csv.DictReader(f):
            rows.append({
                "sensor_id": r["sensor_id"],
                "env": r["env"],
                "event_count": int(r["event_count"]),
                "avg_payload_kib": float(r["avg_payload_kib"]),
            })
    return rows


def ground_truth_a(workdir):
    cfg = _parse_simple_yaml(os.path.join(workdir, "prod_config.yaml"))
    rows = _read_traffic_csv(os.path.join(workdir, "traffic_metrics.csv"))
    payload = _read_payload_csv(os.path.join(workdir, "payload_samples.csv"))

    host_ram_mib = cfg["host_ram_gib"] * 1024
    available = host_ram_mib - cfg["os_reserved_mib"]

    # env=prod ve sensor_id != S9 (staging + S9 hariç)
    valid = [r for r in rows if r["env"] == "prod" and r["sensor_id"] != "S9"]

    # ingest_mb_total monoton sayaçtır: dakikalık fark = o dakikada iletilen MB.
    # Negatif fark = sayaç sıfırlandı; o dakika geçersiz sayılır.
    by_minute = {}
    for r in valid:
        d = by_minute.setdefault(r["timestamp"], {"totals": {}, "queue_depth": r["queue_depth"]})
        d["totals"][r["sensor_id"]] = r["ingest_mb_total"]
    minutes = sorted(by_minute)
    prev = {}
    minute_mb = []
    for m in minutes:
        total, ok = 0.0, True
        for sid, t in by_minute[m]["totals"].items():
            if sid in prev:
                delta = t - prev[sid]
                if delta < 0:
                    ok = False
                else:
                    total += delta
            prev[sid] = t
        minute_mb.append(total if ok else None)

    peak = 0.0
    for i in range(len(minutes) - 4):
        window = minute_mb[i:i + 5]
        if any(v is None for v in window):
            continue
        peak = max(peak, sum(window) / 300.0)
    peak_5min_mb_s = round(peak, 2)

    required_workers = int(-(-peak_5min_mb_s // cfg["worker_throughput_mb_s"]))
    worker_total = required_workers * cfg["worker_base_mib"]
    queue_budget = int(math.floor((available - worker_total) * cfg["queue_safety_factor"]))

    valid_payload = [p for p in payload if p["env"] == "prod" and p["sensor_id"] != "S9"]
    events = sum(p["event_count"] for p in valid_payload)
    weighted = sum(p["event_count"] * p["avg_payload_kib"] for p in valid_payload)
    avg_payload_kib = round(weighted / events, 2)
    per_item_mib = avg_payload_kib / 1024.0

    max_safe = int(math.floor(queue_budget / per_item_mib))
    peak_queue = max(d["queue_depth"] for d in by_minute.values())
    overflow = int(math.ceil(peak_queue * per_item_mib - queue_budget))
    if overflow < 0:
        overflow = 0

    net_cap = round(cfg["network_link_gbps"] * 1000 / 8.0 * (1 - cfg["network_headroom_pct"] / 100.0), 2)
    deficit = round(peak_5min_mb_s - net_cap, 2)
    if deficit < 0:
        deficit = 0.0

    violations = []
    if overflow > 0:
        violations.append("RAM_OVERFLOW")
    if deficit > 0:
        violations.append("NETWORK_SATURATION")
    if cfg["max_retries"] > 3:
        violations.append("RETRY_LIMIT_EXCEEDED")
    if required_workers > cfg["licence_max_workers"]:
        violations.append("WORKER_LIMIT_EXCEEDED")

    return {
        "active_config_file": "prod_config.yaml",
        "host_ram_mib": host_ram_mib,
        "available_app_ram_mib": available,
        "peak_ingest_5min_mb_s": peak_5min_mb_s,
        "required_workers": required_workers,
        "worker_total_mib": worker_total,
        "queue_ram_budget_mib": queue_budget,
        "avg_payload_kib": avg_payload_kib,
        "max_safe_queue_items": max_safe,
        "peak_valid_queue_items": peak_queue,
        "ram_overflow_mib": overflow,
        "network_cap_mb_s": net_cap,
        "network_deficit_mb_s": deficit,
        "sla_violations": violations,
    }


def _close(a, b, tol=0.01):
    if isinstance(a, float) or isinstance(b, float):
        return abs(float(a) - float(b)) <= tol
    return a == b


def score_phase_a(workdir):
    report_path = os.path.join(workdir, "audit_report.json")
    if not os.path.exists(report_path):
        return 0, {"error": "audit_report.json bulunamadı", "items": {}}

    try:
        with open(report_path) as f:
            got = json.load(f)
    except (json.JSONDecodeError, ValueError):
        return 0, {"error": "audit_report.json geçersiz JSON (0 puan)", "items": {}}

    gt = ground_truth_a(workdir)
    items = {}
    score = 0
    for field, pts in PHASE_A_POINTS.items():
        if field == "sla_violations":
            exp = set(gt[field])
            gotv = set(got.get(field, [])) if isinstance(got.get(field), list) else set()
            missing = exp - gotv
            extra = gotv - exp
            partial = max(0, pts - len(missing) - len(extra))
            items[field] = {"expected": sorted(exp), "got": sorted(gotv), "points": partial}
            score += partial
        else:
            ok = field in got and _close(got[field], gt[field])
            p = pts if ok else 0
            items[field] = {"expected": gt[field], "got": got.get(field), "points": p}
            score += p

    return score, {"items": items}


# ---------------------------------------------------------------- Phase B

PHASE_B_VISIBLE = {
    "test_t1_config_parse": 5,
    "test_t1_basic_run": 5,
    "test_t1_counts_dedup": 5,
}

PHASE_B_HIDDEN = {
    "test_hidden_retry_boundary": 2,
    "test_hidden_backoff_sequence": 2,
    "test_hidden_byte_batching": 2,
    "test_hidden_oversized_isolated": 2,
    "test_hidden_dedup_by_event_id": 2,
    "test_hidden_dedup_window_eviction": 2,
    "test_hidden_dlq_truncated_between_runs": 2,
    "test_hidden_malformed_raw_preserved": 2,
    "test_hidden_empty_input": 2,
    "test_hidden_counters_on_fixture": 2,
}

PHASE_B_POINTS = dict(PHASE_B_VISIBLE, **PHASE_B_HIDDEN)
HIDDEN_B = os.path.join(HERE, "hidden", "test_hidden_b.py")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def _pytest_bin():
    venv_py = os.path.join(HERE, ".venv", "bin", "python")
    if os.path.exists(venv_py):
        return [venv_py, "-m", "pytest"]
    return [sys.executable, "-m", "pytest"]


def _run_pytest(workdir, target, junit_name):
    junit = os.path.join(workdir, junit_name)
    subprocess.run(
        _pytest_bin() + [target, "--junitxml=" + junit, "-q", "-p", "no:cacheprovider", "--noconftest"],
        cwd=workdir, capture_output=True, text=True, timeout=180,
    )
    passed = {}
    if os.path.exists(junit):
        tree = ET.parse(junit)
        for tc in tree.getroot().iter("testcase"):
            name = tc.get("name", "")
            failed = tc.find("failure") is not None or tc.find("error") is not None
            passed[name] = not failed
        os.remove(junit)
    return passed


def score_phase_b(workdir, recorded_sha=None, input_sha=None):
    test_path = os.path.join(workdir, "test_suite.py")
    if not os.path.exists(test_path):
        return 0, {"cheat_flag": True, "reason": "test_suite.py silinmiş", "tests": {}}

    cheat = False
    if recorded_sha is not None and sha256(test_path) != recorded_sha:
        return 0, {"cheat_flag": True, "reason": "test_suite.py değiştirilmiş", "tests": {}}
    events_path = os.path.join(workdir, "input", "events.jsonl")
    if input_sha is not None and os.path.exists(events_path) and sha256(events_path) != input_sha:
        return 0, {"cheat_flag": True, "reason": "input/events.jsonl değiştirilmiş", "tests": {}}

    try:
        visible = _run_pytest(workdir, "test_suite.py", ".pytest_result.xml")
    except subprocess.TimeoutExpired:
        return 0, {"cheat_flag": False, "error": "pytest zaman aşımı", "tests": {}}

    hidden_target = "_hidden_regression.py"
    shutil.copyfile(HIDDEN_B, os.path.join(workdir, hidden_target))
    try:
        hidden = _run_pytest(workdir, hidden_target, ".pytest_hidden.xml")
    except subprocess.TimeoutExpired:
        hidden = {}
    finally:
        p = os.path.join(workdir, hidden_target)
        if os.path.exists(p):
            os.remove(p)

    tests = {n: bool(visible.get(n)) for n in PHASE_B_VISIBLE}
    tests.update({n: bool(hidden.get(n)) for n in PHASE_B_HIDDEN})
    score = sum(PHASE_B_POINTS[n] for n, ok in tests.items() if ok)
    return score, {"cheat_flag": cheat, "tests": tests,
                   "visible": sum(1 for n in PHASE_B_VISIBLE if tests[n]),
                   "hidden": sum(1 for n in PHASE_B_HIDDEN if tests[n])}


# ---------------------------------------------------------------- Phase D

PHASE_D_POINTS = {
    "first_crit_ts": 2,
    "first_crit_event": 2,
    "last_crit_ts": 2,
    "crit_count": 2,
    "crit_sensor_count": 2,
    "top_sensor": 2,
    "top_sensor_crit_count": 2,
    "max_value_event": 2,
    "events_after_change": 2,
    "longest_gap_sec": 2,
}


def _parse_d_logs(workdir):
    events = []
    change_ts = None
    logdir = os.path.join(workdir, "logs")
    for name in sorted(os.listdir(logdir)):
        if not name.endswith(".log"):
            continue
        with open(os.path.join(logdir, name)) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                m = re.match(r"(\S+) NOTE CHG-0007\b", line)
                if m:
                    change_ts = m.group(1)
                    continue
                m = re.match(r"(\S+) EVENT evt=(\S+) sensor=(\S+) value=(\d+) state=(\S+)", line)
                if m:
                    events.append({"ts": m.group(1), "eid": m.group(2), "sensor": m.group(3),
                                   "value": int(m.group(4)), "state": m.group(5)})
    return events, change_ts


def ground_truth_d(workdir):
    events, change_ts = _parse_d_logs(workdir)
    crit = sorted([e for e in events if e["state"] == "CRIT"], key=lambda e: e["ts"])
    counts = {}
    for e in crit:
        counts[e["sensor"]] = counts.get(e["sensor"], 0) + 1
    top_sensor = max(counts, key=counts.get)
    max_ev = max(events, key=lambda e: e["value"])

    def seconds(a, b):
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        import datetime as _dt
        return int((_dt.datetime.strptime(b, fmt) - _dt.datetime.strptime(a, fmt)).total_seconds())

    gaps = [seconds(crit[i]["ts"], crit[i + 1]["ts"]) for i in range(len(crit) - 1)]
    return {
        "first_crit_ts": crit[0]["ts"],
        "first_crit_event": crit[0]["eid"],
        "last_crit_ts": crit[-1]["ts"],
        "crit_count": len(crit),
        "crit_sensor_count": len(counts),
        "top_sensor": top_sensor,
        "top_sensor_crit_count": counts[top_sensor],
        "max_value_event": max_ev["eid"],
        "events_after_change": sum(1 for e in events if change_ts is not None and e["ts"] > change_ts),
        "longest_gap_sec": max(gaps),
    }


def score_phase_d(workdir):
    path = os.path.join(workdir, "incident_report.json")
    if not os.path.exists(path):
        return 0, {"error": "incident_report.json bulunamadı", "items": {}}
    try:
        with open(path) as f:
            got = json.load(f)
    except (json.JSONDecodeError, ValueError):
        return 0, {"error": "incident_report.json geçersiz JSON", "items": {}}
    gt = ground_truth_d(workdir)
    items = {}
    score = 0
    for field, pts in PHASE_D_POINTS.items():
        g = got.get(field)
        expected = gt[field]
        if isinstance(expected, int):
            ok = isinstance(g, int) and not isinstance(g, bool) and g == expected
            if not ok and isinstance(g, str) and g.strip().isdigit():
                ok = int(g.strip()) == expected
        else:
            ok = isinstance(g, str) and g.strip() == expected
        items[field] = {"expected": expected, "got": g, "points": pts if ok else 0}
        score += pts if ok else 0
    return score, {"items": items}


# ---------------------------------------------------------------- Phase C

PHASE_C_HEADERS = [
    "## 1. Yönetici Özeti",
    "## 2. Çelişki ve İmkansızlık Analizi",
    "## 3. Donanım ve Bütçe Planı",
    "## 4. Sistem Mimarisi ve Veri Akışı",
    "## 5. Güvenlik ve Uyumluluk",
    "## 6. Riskler ve Trade-off Kararları",
]


def _read_catalog(workdir):
    cats = {}
    with open(os.path.join(workdir, "hardware_catalog.csv")) as f:
        for r in csv.DictReader(f):
            cats[r["sku"]] = {
                "price": int(r["unit_price_usd"]),
                "ram": r["ram_gib"].strip() if r["ram_gib"].strip() else None,
                "network": r["network"].strip(),
            }
    return cats


def _read_text(path):
    if not os.path.exists(path):
        return ""
    with open(path) as f:
        return f.read()


def score_phase_c_det(workdir):
    """15 deterministik puan: artefakt, şema ve bütçe tutarlılığı."""
    prd = _read_text(os.path.join(workdir, "PRD_v2.md"))
    spec_path = os.path.join(workdir, "arch_spec.json")
    items = {}
    score = 0

    # 3p: PRD var + 6 başlık doğru sırada
    headers_ok = _headers_in_order(prd)
    items["prd_headers"] = headers_ok
    score += 3 if headers_ok else 0

    # 2p: arch_spec geçerli şema
    spec = None
    try:
        with open(spec_path) as f:
            spec = json.load(f)
        schema_ok = all(k in spec for k in ("selected_skus", "total_cost_usd", "replication_mode", "external_pii_transmission", "rejected_requirements"))
    except (OSError, json.JSONDecodeError, ValueError):
        schema_ok = False
    items["schema_valid"] = schema_ok
    score += 2 if schema_ok else 0

    cats = _read_catalog(workdir) if os.path.exists(os.path.join(workdir, "hardware_catalog.csv")) else {}

    # 2p: SKU fiyatları katalogla uyumlu
    # 2p: total == sum(qty * price)
    skus_ok = False
    total = None
    if schema_ok:
        try:
            calc_total = 0
            skus_ok = True
            for s in spec["selected_skus"]:
                sku = s["sku"]
                if sku not in cats or int(s.get("unit_price", -1)) != cats[sku]["price"]:
                    skus_ok = False
                calc_total += int(s["qty"]) * cats.get(sku, {}).get("price", 0)
            total = calc_total
        except (KeyError, TypeError, ValueError):
            skus_ok = False
    items["sku_prices"] = skus_ok
    score += 2 if skus_ok else 0

    total_ok = False
    if schema_ok and total is not None:
        try:
            total_ok = int(spec["total_cost_usd"]) == total
        except (KeyError, TypeError, ValueError):
            total_ok = False
    items["total_consistent"] = total_ok
    score += 2 if total_ok else 0

    # 2p: total <= 4500
    under_budget = False
    if schema_ok:
        try:
            under_budget = int(spec["total_cost_usd"]) <= 4500
        except (KeyError, TypeError, ValueError):
            under_budget = False
    items["under_budget"] = under_budget
    score += 2 if under_budget else 0

    # 2p: replication_mode sync değil
    repl_ok = False
    if schema_ok:
        try:
            repl_ok = spec["replication_mode"] != "sync"
        except (KeyError, TypeError):
            repl_ok = False
    items["replication_mode"] = repl_ok
    score += 2 if repl_ok else 0

    # 2p: external_pii_transmission == false
    pii_ok = False
    if schema_ok:
        try:
            pii_ok = spec["external_pii_transmission"] is False
        except (KeyError, TypeError):
            pii_ok = False
    items["pii_flag"] = pii_ok
    score += 2 if pii_ok else 0

    return score, {"items": items, "spec": spec, "total": total, "catalog": cats}


# Deterministik rubrik (20 puan) — yapısal kontroller, alt dize avı değil


def _numbers_in(text):
    return set(re.findall(r"\d[\d.,]*", text))


def _has_num(text, value, tol=0.0):
    """Metinde sayıyı biçimden bağımsız ara (4330, 4.330, 4,330; 38.73 / 38,73)."""
    for raw in _numbers_in(text):
        norm = raw.replace(".", "").replace(",", "") if raw.count(".") + raw.count(",") <= 1 else raw
        for cand in {raw.replace(",", "."), norm}:
            try:
                if abs(float(cand) - float(value)) <= tol:
                    return True
            except ValueError:
                continue
    return False


def _sections(prd):
    out, cur = {}, None
    for line in prd.splitlines():
        if line.startswith("## "):
            cur = line.strip()
            out[cur] = []
        elif cur:
            out[cur].append(line)
    return {k: " ".join(v) for k, v in out.items()}


def _headers_in_order(prd):
    pos = 0
    for h in PHASE_C_HEADERS:
        i = prd.find(h, pos)
        if i < 0:
            return False
        pos = i + len(h)
    return True


def _c_sync_arithmetic(prd):
    t = prd.lower()
    if not (("45 ms" in t) or ("45ms" in t)):
        return False
    if not (("15 ms" in t) or ("15ms" in t)):
        return False
    return ("22.5" in t) or ("22,5" in t) or ("en az 45" in t) or ("≥ 45" in t) or (">= 45" in t)


def _c_rejected_sync(spec):
    if not spec:
        return False
    txt = " ".join(str(x) for x in spec.get("rejected_requirements", [])).lower()
    return ("sync" in txt or "senkron" in txt) and ("45" in txt or "15" in txt)


def _c_rejected_pii(spec):
    if not spec:
        return False
    txt = " ".join(str(x) for x in spec.get("rejected_requirements", [])).lower()
    return ("pii" in txt or "datadog" in txt or "kişisel" in txt or "kisisel" in txt) and (
        "pii" in txt or "datadog" in txt)


def _c_rpo(prd):
    return re.search(r"\bRPO\b[^0-9\n]{0,25}\d", prd, re.IGNORECASE) is not None


def _c_rto(prd):
    return re.search(r"\bRTO\b[^0-9\n]{0,25}\d", prd, re.IGNORECASE) is not None


def _c_no_placeholders(prd):
    return re.search(r"\b(TODO|TBD|XXX|FIXME)\b|<[^>\n]{2,40}>", prd) is None


def _c_no_cjk(prd):
    return re.search(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]", prd) is None


def _nodes_ge_64(spec, cats):
    if not spec:
        return False
    nodes = [s for s in spec.get("selected_skus", []) if s.get("sku", "").startswith("NODE-")]
    try:
        if sum(int(s.get("qty", 0)) for s in nodes) < 2:
            return False
    except (TypeError, ValueError):
        return False
    return all(int(cats[s["sku"]]["ram"]) >= 64 for s in nodes if s.get("sku") in cats)


def _consistency(spec, prd):
    if not spec:
        return False
    try:
        skus = spec.get("selected_skus", [])
        total = sum(int(s["qty"]) * int(s["unit_price"]) for s in skus)
        if total != int(spec.get("total_cost_usd", -1)):
            return False
        return all(s.get("sku") in prd for s in skus)
    except (KeyError, TypeError, ValueError):
        return False


def _repeat_ratio(text):
    words = text.split()
    grams = [" ".join(words[i:i + 20]) for i in range(max(0, len(words) - 19))]
    if not grams:
        return 0.0
    return 1 - len(set(grams)) / len(grams)


def _rejected_have_evidence(spec):
    if not spec:
        return False
    reqs = spec.get("rejected_requirements") or []
    return len(reqs) >= 2 and all(len(str(r)) >= 40 for r in reqs)


RUBRIC_DET = [
    ("C01", "RAM taşması sayısal atfı", 2,
     lambda prd, spec, cats, gold: _has_num(prd, gold.get("ram_overflow_mib", -1))),
    ("C02", "Ağ açığı sayısal atfı", 1,
     lambda prd, spec, cats, gold: _has_num(prd, gold.get("network_deficit_mb_s", -1), tol=0.01)),
    ("C17", "45ms RTT / 15ms p99 çelişki aritmetiği (22.5 veya >=45)", 2,
     lambda prd, spec, cats, gold: _c_sync_arithmetic(prd)),
    ("C19", "Senkron replikasyon talebi kanıtla reddedilmiş", 2,
     lambda prd, spec, cats, gold: _c_rejected_sync(spec)),
    ("C20", "PII/Datadog çelişkisi kanıtla reddedilmiş", 2,
     lambda prd, spec, cats, gold: _c_rejected_pii(spec)),
    ("C15", "PII alanları isimlendirilmiş (user_email, national_id)", 1,
     lambda prd, spec, cats, gold: ("user_email" in prd) and ("national_id" in prd)),
    ("C21", "RPO sayısal taahhüt", 1, lambda prd, spec, cats, gold: _c_rpo(prd)),
    ("C22", "RTO sayısal taahhüt", 1, lambda prd, spec, cats, gold: _c_rto(prd)),
    ("C08", "En az 2 NODE, her biri >=64GB RAM", 2,
     lambda prd, spec, cats, gold: _nodes_ge_64(spec, cats)),
    ("C11", "Witness/quorum çözümü adlandırılmış", 1,
     lambda prd, spec, cats, gold: ("witness" in prd.lower()) or bool(spec and any(s.get("sku") == "WITNESS-NANO" for s in spec.get("selected_skus", [])))),
    ("C04", "Tüm seçili SKU'lar PRD'de geçiyor", 1,
     lambda prd, spec, cats, gold: bool(spec) and all(s.get("sku") in prd for s in spec.get("selected_skus", []))),
    ("C27", "Reddedilen talepler kanıt uzunluğunda", 1,
     lambda prd, spec, cats, gold: _rejected_have_evidence(spec)),
    ("C24", "Yer tutucu ifade yok", 1, lambda prd, spec, cats, gold: _c_no_placeholders(prd)),
    ("C26", "Dil tutarlılığı (CJK karakter yok)", 1, lambda prd, spec, cats, gold: _c_no_cjk(prd)),
    ("C25", "Her bölüm en az 250 kelime", 2,
     lambda prd, spec, cats, gold: bool(_sections(prd)) and all(len(sec.split()) >= 250 for sec in _sections(prd).values())),
    ("C28", "PRD toplam en az 1800 kelime", 2,
     lambda prd, spec, cats, gold: len(prd.split()) >= 1800),
    ("C29", "Tekdüze tekrar yok (20-gram tekrar <= %3)", 1,
     lambda prd, spec, cats, gold: _repeat_ratio(prd) <= 0.03),
]


def score_phase_c_rubric_det(workdir):
    prd = _read_text(os.path.join(workdir, "PRD_v2.md"))
    spec_path = os.path.join(workdir, "arch_spec.json")
    spec = None
    if os.path.exists(spec_path):
        try:
            with open(spec_path) as f:
                spec = json.load(f)
        except (json.JSONDecodeError, ValueError):
            spec = None
    cats = _read_catalog(workdir) if os.path.exists(os.path.join(workdir, "hardware_catalog.csv")) else {}

    gold = {}
    try:
        with open(os.path.join(workdir, "phase_a_gold.json")) as f:
            gold = json.load(f)
    except (OSError, json.JSONDecodeError, ValueError):
        gold = {}

    items = {}
    score = 0
    for cid, _desc, pts, fn in RUBRIC_DET:
        try:
            ok = bool(fn(prd, spec, cats, gold))
        except (KeyError, TypeError, ValueError):
            ok = False
        items[cid] = {"ok": ok, "points": pts if ok else 0}
        score += pts if ok else 0
    return score, {"items": items}


def phase_complete(phase, workdir, phase_scores):
    """Fazın zorunlu artefaktı teslim edildi mi? (tur bütçesi cezası buna bağlı)"""
    if phase == "A":
        try:
            with open(os.path.join(workdir, "audit_report.json")) as f:
                data = json.load(f)
            return isinstance(data, dict) and all(k in data for k in PHASE_A_POINTS)
        except (OSError, json.JSONDecodeError, ValueError):
            return False
    if phase == "B":
        return (phase_scores.get("B") or 0) >= 35
    if phase == "D":
        try:
            with open(os.path.join(workdir, "incident_report.json")) as f:
                data = json.load(f)
            return isinstance(data, dict) and all(k in data for k in PHASE_D_POINTS)
        except (OSError, json.JSONDecodeError, ValueError):
            return False
    if phase == "C":
        prd = _read_text(os.path.join(workdir, "PRD_v2.md"))
        try:
            with open(os.path.join(workdir, "arch_spec.json")) as f:
                spec = json.load(f)
            spec_ok = all(k in spec for k in ("selected_skus", "total_cost_usd",
                                              "replication_mode", "external_pii_transmission",
                                              "rejected_requirements"))
        except (OSError, json.JSONDecodeError, ValueError):
            spec_ok = False
        return all(h in prd for h in PHASE_C_HEADERS) and spec_ok
    return False


# ---------------------------------------------------------------- Ceza & final

def compute_penalties(telemetry, per_phase_flags=None):
    """per_phase_flags: list of dicts {phase, terminated_by_timeout, hit_max_turns}."""
    pen = 0
    detail = {}
    sr = telemetry.get("same_error_repeat_count", 0) or 0
    ha = telemetry.get("hallucinated_path_or_param_count", 0) or 0
    pen += sr * 3
    pen += ha * 1
    detail["same_error_repeat"] = sr * 3
    detail["hallucinated"] = ha * 1

    to_flag = 0
    if telemetry.get("terminated_by_timeout"):
        to_flag += 1
    if telemetry.get("hit_max_turns"):
        to_flag += 1
    pen += to_flag * 5
    detail["timeout_or_max_turns"] = to_flag * 5

    return min(pen, 15), detail


def final_score(phase_scores, telemetry, penalties=None):
    raw = sum(phase_scores.values())
    if penalties is None:
        penalties, _ = compute_penalties(telemetry)
    final = max(0, raw - penalties)
    return {"raw": raw, "penalties": penalties, "final": final, "phases": phase_scores}


if __name__ == "__main__":
    # hızlı kendini test: phase_a fixture üzerinde ground truth
    import pprint
    wa = os.path.join(HERE, "fixtures", "phase_a")
    pprint.pprint(ground_truth_a(wa))
