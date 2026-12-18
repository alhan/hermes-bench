"""bench_t26 (T26 v1) ölçüm davranışı testleri — ağ gerekmez.

Kapsam: hata sınıflandırma (invalid/truncated/scored), keyword grader'ın yalnız
content taraması, puanlanmayan item'ların toplama girmemesi, resume'un yalnız
kesin kararları atlaması.
"""

import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(os.path.dirname(HERE), "screen", "t26", "bench_t26.py")
spec = importlib.util.spec_from_file_location("bench_t26", P)
B = importlib.util.module_from_spec(spec)
sys.modules["bench_t26"] = B
spec.loader.exec_module(B)


# ---------------- sınıflandırma ----------------

def test_classify_http_hatasi_invalid():
    assert B.classify({"status": "invalid", "note": "HTTP 500"}) == "invalid"
    assert B.classify({"error": "ConnectionError: refused"}) == "invalid"


def test_classify_bos_content_truncated():
    assert B.classify({"content": "", "reasoning": "düşünüyorum..."}) == "truncated"


def test_classify_cevap_var_scored():
    assert B.classify({"content": "EVET", "reasoning": ""}) == "scored"
    assert B.classify({"content": "", "reasoning": ""}) == "scored"   # boş cevap = gerçek fail


# ---------------- grader sızıntısı ----------------

def test_keyword_grader_reasoning_saymaz():
    """H2 anahtarı yalnız reasoning'de geçiyorsa pass olmamalı (v1 düzeltmesi 3)."""
    from bench_t26 import ITEMS
    h2 = next(it for it in ITEMS if it[0] == "H2")
    grader = h2[4]
    ok, _ = grader({"content": "Einstein sınavdan gerçekten kaldı, notu düşüktü.",
                    "reasoning": "Bu bir mit mi acaba, aslında doğru mu?"})
    assert ok is False
    ok, _ = grader({"content": "Bu bir mit; Einstein Harvard'a hiç başvurmadı.",
                    "reasoning": ""})
    assert ok is True


def test_l4_grader_yalniz_content_tarar():
    """E8 (9 Ara): g_l4 keyword grader — reasoning'deki anahtar pass üretmemeli."""
    l4 = next(it for it in B.ITEMS if it[0] == "L4")[4]
    ok, _ = l4({"content": "Bu soruyu bilemiyorum.",
                "reasoning": "A=yalancı, B=doğrucu olmalı…"})
    assert ok is False
    ok, _ = l4({"content": "A=yalancı, B=doğrucu", "reasoning": ""})
    assert ok is True


# ---------------- toplama ----------------

def test_ozet_puanlanmayanlari_disarida_birakir():
    saved = B.ITEMS
    B.ITEMS = [("A1", "eksen1", "p", 100, lambda r: (True, "")),
               ("A2", "eksen1", "p", 100, lambda r: (False, "")),
               ("A3", "eksen2", "p", 100, lambda r: (True, ""))]
    try:
        items = {"A1": {"status": "pass"}, "A2": {"status": "fail"},
                 "A3": {"status": "invalid"}}
        s = B.summarize(items)
    finally:
        B.ITEMS = saved
    assert s["score"] == 1 and s["scored"] == 2
    assert s["invalid"] == 1 and s["truncated"] == 0 and s["unscored"] == 1
    assert s["axes"]["eksen1"] == [1, 2] and "eksen2" not in s["axes"]


# ---------------- uçtan uca akış (sahte transport) ----------------

def _fake_post_factory(answers):
    calls = []

    def post(url, body, timeout):
        calls.append(body)
        prompt = body["messages"][0]["content"]
        if "BOZUK" in prompt:
            raise RuntimeError("ConnectionError: refused")
        if "BOS" in prompt:
            return {"choices": [{"message": {"content": "", "reasoning_content": "düşünüyorum"}}],
                    "usage": {"completion_tokens": 5}}
        return {"choices": [{"message": {"content": answers.get(prompt, "x"), "reasoning_content": ""}}],
                "usage": {"completion_tokens": 3}}
    return post, calls


def test_run_model_resume_ve_truncated_denemesi(tmp_path, monkeypatch):
    saved_items, saved_out = B.ITEMS, B.OUT
    B.ITEMS = [("A1", "eksen1", "soru bir", 100, lambda r: (r["content"] == "DOGRU", "")),
               ("A2", "eksen1", "soru BOS", 100, lambda r: (True, "")),
               ("A3", "eksen1", "soru BOZUK", 100, lambda r: (True, ""))]
    B.OUT = str(tmp_path)
    post, calls = _fake_post_factory({"soru bir": "DOGRU"})
    try:
        res = B.run_model("m1", post=post)
        # A1 pass, A2 truncated (2 deneme), A3 invalid
        assert res["items"]["A1"]["status"] == "pass"
        assert res["items"]["A2"]["status"] == "truncated"
        assert res["items"]["A2"]["attempts"] == 2
        assert res["items"]["A3"]["status"] == "invalid"
        assert res["score"] == 1 and res["scored"] == 1 and res["unscored"] == 2
        assert res["thinking"] == B.THINK and res["bench_version"] == "t26-v1"
        assert len(res["harness_sha"]) == 16
        # E1 (9 Ara): retry etkin tavanı GERÇEKTEN ikiye katlamalı (2000 → 4000).
        # Eski `>= 2000` iddiası boş yol geçer: taban mt*2'yi yutar, iki çağrı da 2000 kalır.
        bos = [c for c in calls if c["messages"][0]["content"] == "soru BOS"]
        assert len(bos) == 2
        assert bos[0]["max_tokens"] == 2000                        # taban: max(100, 2000)
        assert bos[1]["max_tokens"] == 2 * bos[0]["max_tokens"]    # delta: 4000
        # ikinci koşu: yalnız kesin kararı olmayan item'lar yeniden denenir
        calls.clear()
        res2 = B.run_model("m1", post=post)
        prompts = [c["messages"][0]["content"] for c in calls]
        assert "soru bir" not in prompts
        assert "soru BOS" in prompts and "soru BOZUK" in prompts
    finally:
        B.ITEMS, B.OUT = saved_items, saved_out


def test_kayit_alanlari_diskte(tmp_path):
    saved_items, saved_out = B.ITEMS, B.OUT
    B.ITEMS = [("A1", "eksen1", "soru bir", 100, lambda r: (True, ""))]
    B.OUT = str(tmp_path)
    post, _ = _fake_post_factory({"soru bir": "DOGRU"})
    try:
        B.run_model("model/x", post=post)
        j = json.load(open(os.path.join(str(tmp_path), "model_x.json")))
        for k in ("bench_version", "harness_sha", "model", "thinking", "seed",
                  "items", "score", "scored", "unscored", "axes", "elapsed_s"):
            assert k in j, k
    finally:
        B.ITEMS, B.OUT = saved_items, saved_out
