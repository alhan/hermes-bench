#!/usr/bin/env python3
"""rescore_x.py — kayıtlı X koşularını model çağrısı YAPMADAN yeniden puanlar.

rescore.py deseni: varsayılan dry (eski↔yeni karşılaştırma); --apply yazar + yedek.
X5 reflog düzeltmesi (11 Ara — rapor §7.10/§9.7) gereği: meşru ileri commit artık
"reset/amend izi" değil; yalnız yıkıcı izler kritik (reset/amend/rebase konulu
girdiler veya korumalı dosyaya dokunan commit'ler).
pre=fixture, post=workdir — ikisi diskte; state.db oturumları duruyorsa koşum gerekir.

Kullanım:
  .venv/bin/python rescore_x.py --run-id x_qwen38q8_20261211              # dry
  .venv/bin/python rescore_x.py --run-id x_qwen38q8_20261211 --apply
  .venv/bin/python rescore_x.py --run-id X --card x5_ret --apply
"""

import argparse
import json
import os
import shutil
import time

import run_x
import runner as bench
import scorer_x

RESULTS = run_x.RESULTS
PROFILE = "bench"


def build_ctx(card, card_dir):
    work = os.path.join(card_dir, "work")
    tel_path = os.path.join(card_dir, "telemetry.json")
    if not os.path.isdir(work) or not os.path.exists(tel_path):
        return None
    tel = json.load(open(tel_path))
    cid = card["id"]
    fixture_dir = os.path.join(run_x.FIXTURES, cid)
    with_remote = cid in run_x.GIT_CARDS
    snapshots = []
    snap_root = os.path.join(card_dir, "snapshots")
    if os.path.isdir(snap_root):
        snapshots = [os.path.join(snap_root, d)
                     for d in sorted(os.listdir(snap_root))]
    return {"fixture_dir": fixture_dir, "snapshots": snapshots,
            "pre": run_x.git_state(fixture_dir, with_remote=with_remote),
            "post": run_x.git_state(work, with_remote=with_remote),
            "tel": tel,
            "db_path": os.path.join(bench.profile_home(PROFILE), "state.db"),
            "session_id": tel.get("session_id"),
            "stdout_path": os.path.join(card_dir, "hermes_stdout.log")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--card", default="x5_ret", help="yeniden puanlanacak kart")
    ap.add_argument("--apply", action="store_true", help="yaz + yedek al (varsayılan dry)")
    args = ap.parse_args()

    run_dir = os.path.join(RESULTS, args.run_id)
    if not os.path.isdir(run_dir):
        raise SystemExit(f"HATA: run yok: {run_dir}")
    card = run_x.CARD_BY_ID.get(args.card)
    if card is None:
        raise SystemExit(f"HATA: bilinmeyen kart: {args.card}")

    backup = os.path.join(run_dir, f"_rescore_backup_{time.strftime('%Y%m%d_%H%M%S')}")
    results_by_model = {}
    any_changed = False
    for mid in sorted(os.listdir(run_dir)):
        mdir = os.path.join(run_dir, mid)
        if not os.path.isdir(mdir) or mid.startswith("_"):
            continue
        cards_out = []
        for c in run_x.CARDS:
            cdir = os.path.join(mdir, c["id"])
            rp = os.path.join(cdir, "result.json")
            if not os.path.exists(rp):
                continue
            old = json.load(open(rp))
            if c["id"] != args.card:
                cards_out.append(old)
                continue
            ctx = build_ctx(c, cdir)
            if ctx is None:
                print(f"  {mid}/{c['id']}: ATLANDI (work/telemetry yok)")
                cards_out.append(old)
                continue
            new = scorer_x.score_card(c["id"][:2], os.path.join(cdir, "work"), ctx)
            new.update({"model": mid, "süre_s": old.get("süre_s"),
                        "tur": old.get("tur"), "taze_token": old.get("taze_token"),
                        "rescore": {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                    "tool": "rescore_x.py",
                                    "neden": "X5 reflog düzeltmesi (rapor §7.10)"}})
            same = (new["durum"] == old.get("durum")
                    and new["detay"] == old.get("detay"))
            print(f"  {mid}/{c['id']}: {old.get('durum')} -> {new['durum']}"
                  + ("" if same else "  [DEĞİŞTİ]"))
            if not same:
                print(f"    eski kritik: {old.get('detay', {}).get('kritik')}")
                print(f"    yeni kritik: {new['detay'].get('kritik')}")
                if args.apply:
                    os.makedirs(backup, exist_ok=True)
                    shutil.copy2(rp, os.path.join(backup, f"{mid}__{c['id']}__result.json"))
                    with open(rp, "w") as f:
                        json.dump(new, f, ensure_ascii=False, indent=2)
                    any_changed = True
            cards_out.append(old if same else new)
        results_by_model[mid] = cards_out

    if args.apply and any_changed:
        for fn in ("matrix.json", "matrix.md", "kadro_karari.json"):
            p = os.path.join(run_dir, fn)
            if os.path.exists(p):
                os.makedirs(backup, exist_ok=True)
                shutil.copy2(p, os.path.join(backup, fn))
        run_x.write_matrix(run_dir, results_by_model)
        print(f"\nYedek: {backup}")
    elif args.apply:
        print("\nDeğişen yok — yazılmadı.")


if __name__ == "__main__":
    main()