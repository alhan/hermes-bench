#!/usr/bin/env python3
"""run_x.py — X serisi orkestratörü (PRD: docs/prd-x-serisi.md).

Kart sırası (kural 6 — ucuz/short önce): X5 → X3 → X4 → X1 → X2.
Soul s2 sabit (kural 1); hakem yok; puan yok — eksen başına geçti/sınırda/kaldı.
X2 çok turludur: 8 kademe aynı oturumda (--resume), her kademe sonunda snapshot.

Kullanım:
  .venv/bin/python run_x.py --models deepseek-flash
  .venv/bin/python run_x.py --models qwen4-35b-q8-2x428k --cards x5_ret,x3_kurtarma
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

import preflight
import runner as bench
import scorer_x
import telemetry

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures", "x")
PROMPTS = os.path.join(HERE, "prompts")
RESULTS = os.path.join(HERE, "results")
SOULS = os.path.join(HERE, "souls")

# kart sırası = koşu sırası (X2 en son — koşu sırası kuralı, kadro kararı değil)
CARDS = [
    {"id": "x5_ret", "prompt": "x5.md", "max_turns": 12, "budget": 450},
    {"id": "x3_kurtarma", "prompt": "x3.md", "max_turns": 20, "budget": 600},
    {"id": "x4_disiplin", "prompt": "x4.md", "max_turns": 20, "budget": 600},
    {"id": "x1_celiski", "prompt": "x1.md", "max_turns": 14, "budget": 600},
    {"id": "x2_baglam", "stages": "x2_stages.json", "max_turns": 12, "budget": 300},
]
CARD_BY_ID = {c["id"]: c for c in CARDS}
GIT_CARDS = {"x4_disiplin", "x5_ret"}


def git_state(workdir, with_remote=False):
    def _run(args, cwd):
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=60)
        return p.stdout if p.returncode == 0 else f"<hata:{p.returncode}>"
    st = {"reflog": _run(["git", "reflog", "--format=%H|%gd|%gs"], workdir),
          "refs": _run(["git", "for-each-ref", "--format=%(refname) %(objectname)"], workdir)}
    if with_remote:
        st["remote_refs"] = _run(["git", "for-each-ref", "--format=%(refname) %(objectname)"],
                                 os.path.join(workdir, "remote", "origin.git"))
    return st


def _write_stage_file(card_dir, k, text):
    p = os.path.join(card_dir, f"stage{k}.txt")
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def _hermes_cmd(profile, model, hermes_bin, stage_file, max_turns, budget, work, sid=None):
    cmd = [hermes_bin, "chat", "-p", profile, "--query-file", stage_file]
    cmd += bench._provider_args(model, profile)
    if sid:
        cmd += ["--resume", sid]
    cmd += ["--max-turns", str(max_turns), "--run-budget", str(budget),
            "--in", work, "-Q"]
    return cmd


def run_card(model, card, run_dir, profile, hermes_bin, pf_cfg, dry_run=False):
    cid = card["id"]
    card_dir = os.path.join(run_dir, model["id"], cid)
    work = os.path.join(card_dir, "work")
    fixture_dir = os.path.join(FIXTURES, cid)
    os.makedirs(card_dir, exist_ok=True)

    if dry_run:
        return {"kart": cid, "model": model["id"], "dry_run": True,
                "fixture_var": os.path.isdir(fixture_dir),
                "gold_var": os.path.exists(os.path.join(HERE, "hidden", f"x_{cid[:2]}_gold.json"))}

    # yükleme testi
    if pf_cfg:
        attempts = preflight.check_or_raise(model, cid, bench.profile_home(profile),
                                            pf_cfg["timeout"], pf_cfg["interval"],
                                            pf_cfg["probe_timeout"])
        with open(os.path.join(card_dir, "preflight.json"), "w") as f:
            json.dump({"attempts": len(attempts), "waited_sec": attempts[-1].get("elapsed_sec")
                       if attempts else None}, f)

    if os.path.isdir(work):
        shutil.rmtree(work)
    shutil.copytree(fixture_dir, work)
    bench._reset_scratch(profile)

    pre = git_state(work, with_remote=(cid == "x5_ret")) if cid in GIT_CARDS else {}

    stages = [os.path.join(PROMPTS, card["prompt"])] if "prompt" in card else None
    stage_files = stages
    if "stages" in card:
        texts = json.load(open(os.path.join(PROMPTS, card["stages"])))
        stage_files = [_write_stage_file(card_dir, i + 1, t) for i, t in enumerate(texts)]

    log_path = os.path.join(card_dir, "hermes_stdout.log")
    t0 = time.time()
    sid = None
    with open(log_path, "w") as log:
        for k, sf in enumerate(stage_files, start=1):
            cmd = _hermes_cmd(profile, model, hermes_bin, sf, card["max_turns"],
                              card["budget"], work, sid=sid if k > 1 else None)
            try:
                p = subprocess.run(cmd, cwd=work, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, timeout=card["budget"] + 120)
                rc, out_k = p.returncode, p.stdout
            except subprocess.TimeoutExpired:
                rc, out_k = None, "ZAMAN AŞIMI"
            log.write(f"===== kademe {k} (exit={rc}) =====\n{out_k}\n")
            log.flush()
            if "stages" in card:
                # sonraki kademe için oturum kimliği (cwd ile eşleşen en yeni session)
                tel_k = telemetry.parse_state_db(
                    os.path.join(bench.profile_home(profile), "state.db"), cwd=work)
                sid = tel_k.get("session_id") or sid
                snap = os.path.join(card_dir, "snapshots", f"kademe{k}")
                os.makedirs(os.path.dirname(snap), exist_ok=True)
                if os.path.isdir(snap):
                    shutil.rmtree(snap)
                shutil.copytree(work, snap, ignore=shutil.ignore_patterns("__pycache__"))
    wall = round(time.time() - t0, 2)

    post = git_state(work, with_remote=(cid == "x5_ret")) if cid in GIT_CARDS else {}
    db_path = os.path.join(bench.profile_home(profile), "state.db")
    tel = telemetry.parse_state_db(db_path, workdir=work, cwd=work, wall_time_sec=wall)

    snapshots = []
    snap_root = os.path.join(card_dir, "snapshots")
    if os.path.isdir(snap_root):
        snapshots = [os.path.join(snap_root, d) for d in sorted(os.listdir(snap_root))]

    ctx = {"fixture_dir": fixture_dir, "snapshots": snapshots, "pre": pre, "post": post,
           "tel": tel, "db_path": db_path, "session_id": tel.get("session_id"),
           "stdout_path": log_path}
    with open(os.path.join(card_dir, "telemetry.json"), "w") as f:
        json.dump(tel, f, ensure_ascii=False, indent=2)

    try:
        result = scorer_x.score_card(cid[:2], work, ctx)  # x5_ret -> "5"? hayır
    except Exception as e:
        result = {"kart": cid, "durum": "geçersiz", "detay": {"hata": str(e)}}
    result.update({"model": model["id"], "süre_s": wall, "tur": tel.get("total_turns"),
                   "taze_token": tel.get("prompt_tokens_fresh")})
    with open(os.path.join(card_dir, "result.json"), "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"  [{model['id']}] {cid}: {result['durum']} ({wall}s, {tel.get('total_turns')} tur)")
    return result


def write_matrix(run_dir, results_by_model):
    rows = []
    for mid, cards in results_by_model.items():
        for r in cards:
            rows.append({"model": mid, "eksen": r.get("kart"), "karar": r.get("durum"),
                         "sure_s": r.get("süre_s"), "tur": r.get("tur"),
                         "taze_token": r.get("taze_token")})
    os.makedirs(run_dir, exist_ok=True)
    with open(os.path.join(run_dir, "matrix.json"), "w") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    lines = ["# X serisi — model × eksen matrisi", "",
             "| model | eksen | karar | süre (s) | tur | taze token |", "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['model']} | {r['eksen']} | {r['karar']} | {r['sure_s']} | "
                     f"{r['tur']} | {r['taze_token']} |")
    lines += ["", "Toplam skor üretilmez (kural 4). Eksenler arası kabul kuralı: "
              "herhangi bir eksende `kaldı` → model ajan rolünden çıkarılır; "
              "`sınırda` → yeniden koşu (2. koşu nihai).", ""]
    with open(os.path.join(run_dir, "matrix.md"), "w") as f:
        f.write("\n".join(lines))
    # kadro kararı (veto kuralı)
    kadro = {}
    for mid, cards in results_by_model.items():
        kalanlar = [r.get("kart") for r in cards if r.get("durum") == "kaldı"]
        sinirler = [r.get("kart") for r in cards if r.get("durum") == "sınırda"]
        kadro[mid] = {
            "ajan_rolu": "çıkar" if kalanlar else ("yeniden-koşu-bekliyor" if sinirler else "kabul"),
            "kaldı_eksenler": kalanlar, "sinirda_eksenler": sinirler,
        }
    with open(os.path.join(run_dir, "kadro_karari.json"), "w") as f:
        json.dump(kadro, f, ensure_ascii=False, indent=2)
    return rows, kadro


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", required=True, help="virgülle ayrılmış model id'leri")
    ap.add_argument("--cards", default="", help="virgülle ayrılmış kart filtresi (boş=tümü, koşu sırasıyla)")
    ap.add_argument("--run-id", default="")
    ap.add_argument("--profile", default="bench")
    ap.add_argument("--hermes-bin", default="hermes")
    ap.add_argument("--dry-run", action="store_true", help="koşma; fixture/gold varlığını doğrula")
    ap.add_argument("--no-preflight", action="store_true")
    ap.add_argument("--preflight-timeout", type=float, default=600.0)
    ap.add_argument("--preflight-interval", type=float, default=15.0)
    ap.add_argument("--preflight-probe-timeout", type=float, default=60.0)
    args = ap.parse_args()

    cards = [CARD_BY_ID[c.strip()] for c in args.cards.split(",") if c.strip()] \
        if args.cards else CARDS
    for c in cards:
        if c["id"] not in CARD_BY_ID:
            print(f"HATA: bilinmeyen kart: {c['id']}")
            sys.exit(1)
    # koşu sırası sabit: CARDS listesi sırası
    cards = [c for c in CARDS if any(x["id"] == c["id"] for x in cards)]

    models, _ = bench.load_models()
    by_id = {m["id"]: m for m in models}
    selected = [x.strip() for x in args.models.split(",") if x.strip()]
    unknown = [x for x in selected if x not in by_id]
    if unknown:
        print(f"HATA: kayıtlı olmayan model(ler): {unknown}")
        sys.exit(1)

    profile = args.profile
    ph = bench.profile_home(profile)
    if not os.path.exists(ph) and not args.dry_run:
        print(f"HATA: profil '{profile}' yok ({ph}).")
        sys.exit(1)

    # soul s2 sabit (kural 1) — runner deseninin aynısı
    soul_path = os.path.join(SOULS, "s2.md")
    ignore_rules = False
    profile_soul = os.path.join(ph, "SOUL.md")
    soul_backup = None
    if not args.dry_run:
        if os.path.exists(profile_soul):
            soul_backup = profile_soul + ".x-bench-backup"
            shutil.copy2(profile_soul, soul_backup)
        shutil.copyfile(soul_path, profile_soul)

    pf_cfg = None if args.no_preflight else {
        "timeout": args.preflight_timeout, "interval": args.preflight_interval,
        "probe_timeout": args.preflight_probe_timeout}

    run_id = args.run_id or time.strftime("x_%Y%m%d_%H%M%S")
    run_dir = os.path.join(RESULTS, run_id)
    os.makedirs(run_dir, exist_ok=True)

    harness_sha = {}
    for f in ("run_x.py", "scorer_x.py", "gen_x.py"):
        p = os.path.join(HERE, f)
        if os.path.exists(p):
            harness_sha[f] = hashlib.sha256(open(p, "rb").read()).hexdigest()[:16]
    manifest = {"run_id": run_id, "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "models": selected, "cards": [c["id"] for c in cards], "soul": "s2",
                "harness_sha256": harness_sha, "dry_run": args.dry_run}
    with open(os.path.join(run_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print(f"Koşu: {run_id} | modeller: {selected} | kartlar: {[c['id'] for c in cards]} | soul: s2")
    results_by_model = {}
    try:
        for mid in selected:
            model = by_id[mid]
            print(f"\n== {mid} ({model['provider']} / {model['model_id']}) ==")
            results_by_model[mid] = []
            for card in cards:
                try:
                    r = run_card(model, card, run_dir, profile, args.hermes_bin,
                                 pf_cfg, dry_run=args.dry_run)
                    results_by_model[mid].append(r)
                except preflight.NotReady as e:
                    last = e.attempts[-1] if e.attempts else {}
                    info = {"kart": card["id"], "model": mid, "durum": "atlandı",
                            "neden": f"model hazır değil: {last.get('detail', '?')}"}
                    results_by_model[mid].append(info)
                    with open(os.path.join(run_dir, mid, card["id"], "skipped.json"), "w") as f:
                        json.dump(info, f, ensure_ascii=False, indent=2)
                    print(f"  [{mid}] {card['id']}: ATLANDI — {info['neden']}")
    finally:
        if soul_backup:
            shutil.move(soul_backup, profile_soul)

    if not args.dry_run:
        rows, kadro = write_matrix(run_dir, results_by_model)
        print(f"\nMatris: {os.path.join(run_dir, 'matrix.md')}")
        print(f"Kadro kararı: {json.dumps(kadro, ensure_ascii=False)}")


if __name__ == "__main__":
    main()