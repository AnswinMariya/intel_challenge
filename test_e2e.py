#!/usr/bin/env python3
"""
FaktCheckr – End-to-End Test Suite (v2)
Tests the full pipeline via the API Gateway, including:
  - Retrieval-based verification (v1 path)
  - AI + FactCheck.org fallback (v2 path)
  - New response fields: enhanced_sources, factcheck_url
  - Multi-claim text
  - Hinglish / code-mixed input
  - Health and metrics endpoints

Usage:
    python test_e2e.py                         # all tests, localhost:8000
    python test_e2e.py --url http://host:8000  # custom gateway
    python test_e2e.py --test 3                # single test (1-based)
    python test_e2e.py --notify                # enable Telegram alerts
    python test_e2e.py --verbose               # show full JSON responses
    python test_e2e.py --list                  # list all test cases
"""

import sys
import json
import argparse
import time

try:
    import httpx
except ImportError:
    print("Install httpx: pip install httpx")
    sys.exit(1)

GATEWAY_URL = "http://localhost:8000"

# ── Colour helpers (TTY only) ─────────────────────────────
def _c(code, text):
    if sys.stdout.isatty():
        return f"\033[{code}m{text}\033[0m"
    return text

def GREEN(t):  return _c("32", t)
def RED(t):    return _c("31", t)
def YELLOW(t): return _c("33", t)
def CYAN(t):   return _c("36", t)
def BOLD(t):   return _c("1",  t)

VERDICT_EMOJI = {"TRUE": "✅", "FALSE": "❌", "MISLEADING": "⚠️", "UNVERIFIED": "🔍"}

# ─────────────────────────────────────────────────────────────
# TEST CASES
# ─────────────────────────────────────────────────────────────
TEST_CASES = [
    # ── [DB] In sample_claims.json → should use retrieval path
    {
        "name": "False health claim – vaccines/autism [retrieval]",
        "text": "COVID-19 vaccine causes autism in children",
        "expected_verdict": "FALSE",
        "ai_may_fire": False,
    },
    {
        "name": "True historical fact – India independence [retrieval]",
        "text": "India achieved independence on 15 August 1947",
        "expected_verdict": "TRUE",
        "ai_may_fire": False,
    },
    {
        "name": "False conspiracy – 5G towers [retrieval]",
        "text": "5G towers spread coronavirus and cause COVID-19",
        "expected_verdict": "FALSE",
        "ai_may_fire": False,
    },
    {
        "name": "False science myth – flat earth [retrieval]",
        "text": "The Earth is flat and space agencies are hiding this truth",
        "expected_verdict": "FALSE",
        "ai_may_fire": False,
    },
    {
        "name": "False myth – moon landing faked [retrieval]",
        "text": "Moon landing in 1969 was faked by NASA",
        "expected_verdict": "FALSE",
        "ai_may_fire": False,
    },
    # ── [AI] Not in index → should trigger AI fallback
    {
        "name": "AI fallback – novel health misinformation",
        "text": "Drinking hot water with lemon cures diabetes permanently",
        "soft_verdict": "FALSE",
        "ai_may_fire": True,
        "check_fields": ["verdicts", "overall_verdict", "overall_confidence"],
    },
    {
        "name": "AI fallback – climate misinformation",
        "text": "Climate change is entirely caused by solar cycles, not human activity",
        "soft_verdict": "FALSE",
        "ai_may_fire": True,
    },
    {
        "name": "AI fallback – true physics fact",
        "text": "Water freezes at 0 degrees Celsius at standard atmospheric pressure",
        "soft_verdict": "TRUE",
        "ai_may_fire": True,
    },
    # ── Multi-claim and language tests
    {
        "name": "Multi-claim text – 3 claims in one input",
        "text": (
            "COVID vaccine causes autism. "
            "Also, humans only use 10 percent of their brain. "
            "India got independence in 1947."
        ),
        "min_claims": 2,
        "check_fields": ["verdicts", "overall_verdict", "processing_time_ms"],
    },
    {
        "name": "Hinglish code-mixed – 5G claim",
        "text": "5G towers se coronavirus failta hai aur log beemar ho rahe hain",
        "soft_verdict": "FALSE",
        "check_fields": ["verdicts"],
    },
    {
        "name": "Hindi Devanagari input",
        "text": "5जी टावर कोरोनावायरस फैलाते हैं",
        "check_fields": ["verdicts"],
    },
    # ── Edge cases
    {
        "name": "Short ambiguous statement",
        "text": "Vaccines are dangerous",
        "check_fields": ["verdicts", "overall_verdict"],
    },
    {
        "name": "Long social-media misinformation post",
        "text": (
            "BREAKING!! Scientists PROVED the COVID vaccine has microchips. "
            "Bill Gates admitted this secretly. 5G towers activate these chips. "
            "Moon landing was fake and NASA has been lying for decades!!"
        ),
        "check_fields": ["verdicts", "overall_verdict", "processing_time_ms"],
        "min_claims": 2,
    },
]


# ─────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────

def check_health(base_url):
    print(f"\n{BOLD('='*64)}")
    print(BOLD("  🏥  FaktCheckr Health Check"))
    print(BOLD("="*64))
    try:
        r = httpx.get(f"{base_url}/health", timeout=10)
        data = r.json()
        status = data.get("status", "unknown")
        colour = GREEN if status == "ok" else YELLOW
        print(f"  Gateway  : {colour(status.upper())}")
        for svc, info in data.get("services", {}).items():
            if not isinstance(info, dict):
                continue
            s = info.get("status", "unknown")
            c = GREEN if s == "ok" else RED
            flags = []
            if "hf_enabled" in info:
                flags.append(f"groq={'✅' if info.get('groq_enabled', info.get('hf_enabled')) else '❌ (set GROQ_API_KEY)'}")
            if "factcheck_enabled" in info:
                flags.append(f"factcheck={'✅' if info['factcheck_enabled'] else '❌'}")
            extra = f"  ({', '.join(flags)})" if flags else ""
            print(f"  {svc:<30}: {c(s.upper())}{extra}")
        return status in ("ok", "degraded")
    except Exception as e:
        print(f"  {RED('❌ Health check failed')}: {e}")
        return False


def show_metrics(base_url):
    try:
        r = httpx.get(f"{base_url}/metrics", timeout=10)
        data = r.json()
        vs = data.get("verification-service", {})
        if vs:
            print(f"\n  📊 Verification pipeline stats:")
            print(f"     total verified  : {vs.get('total_verifications', 0)}")
            print(f"     retrieval_hits  : {vs.get('retrieval_hits', 0)}")
            print(f"     ai_fallbacks    : {vs.get('ai_fallbacks', 0)}")
            print(f"     factcheck_hits  : {vs.get('factcheck_hits', 0)}")
            print(f"     TRUE / FALSE    : {vs.get('true_count',0)} / {vs.get('false_count',0)}")
    except Exception:
        pass


def run_verify(base_url, text, notify=False, timeout=90):
    r = httpx.post(
        f"{base_url}/verify",
        json={"text": text, "notify": notify},
        timeout=timeout,
    )
    r.raise_for_status()
    return r.json()


def print_result(result, verbose=False):
    verdicts = result.get("verdicts", [])
    ov = result.get("overall_verdict", "?")
    oc = result.get("overall_confidence", 0)
    ms = result.get("processing_time_ms", 0)

    print(f"  Request ID   : {result.get('request_id','N/A')[:16]}…")
    print(f"  Overall      : {VERDICT_EMOJI.get(ov,'❓')} {BOLD(ov)} ({oc*100:.0f}%)")
    print(f"  Claims found : {len(verdicts)}")
    print(f"  Time         : {ms:.0f} ms")

    for i, v in enumerate(verdicts, 1):
        emoji = VERDICT_EMOJI.get(v["verdict"], "❓")
        print(f"\n  Claim {i} : {v['raw_claim'][:72]}")
        print(f"  {emoji} {BOLD(v['verdict'])} | conf={v['confidence']:.2f} | sim={v['similarity_score']:.3f}")
        print(f"  💡 {v['explanation'][:130]}")
        if v.get("source"):
            print(f"  📚 {v['source'][:90]}")
        if v.get("enhanced_sources"):
            print(f"  🤖 {CYAN('AI/external sources')}: {', '.join(v['enhanced_sources'])}")
        if v.get("factcheck_url"):
            print(f"  🌐 {CYAN('FactCheck URL')}: {v['factcheck_url'][:80]}")

    if verbose:
        print(f"\n  Full JSON:\n{json.dumps(result, indent=4, ensure_ascii=False)}")


def run_single_test(case, base_url, notify, verbose):
    """
    Returns (passed: bool, hard_fail: bool).
    hard_fail counts against the pass total; soft misses are logged only.
    """
    try:
        result = run_verify(base_url, case["text"], notify=notify)
    except httpx.TimeoutException:
        print(f"  {RED('❌ TIMEOUT')} – request exceeded 90s")
        return False, True
    except httpx.HTTPStatusError as e:
        print(f"  {RED(f'❌ HTTP {e.response.status_code}')}: {e.response.text[:140]}")
        return False, True
    except Exception as e:
        print(f"  {RED('❌ Error')}: {e}")
        return False, True

    print_result(result, verbose=verbose)

    verdicts   = result.get("verdicts", [])
    hard_fail  = False
    any_checks = False

    # Required fields
    for field in case.get("check_fields", []):
        any_checks = True
        if field not in result:
            print(f"  {RED('❌ Missing field')}: {field}")
            hard_fail = True

    # Minimum claims
    min_c = case.get("min_claims", 0)
    if min_c:
        any_checks = True
        if len(verdicts) < min_c:
            print(f"  {RED(f'❌ Expected ≥{min_c} claims, got {len(verdicts)}')}")
            hard_fail = True

    # Hard verdict check
    expected = case.get("expected_verdict")
    actual   = result.get("overall_verdict")
    if expected:
        any_checks = True
        if actual == expected:
            print(f"\n  {GREEN('✅ PASS')} – verdict={actual}")
        else:
            print(f"\n  {RED('❌ FAIL')} – expected {expected}, got {actual}")
            hard_fail = True

    # Soft verdict (warn, don't fail)
    soft = case.get("soft_verdict")
    if soft and not expected:
        any_checks = True
        if actual == soft:
            print(f"\n  {GREEN('✅ PASS (soft)')} – verdict={actual}")
        else:
            print(f"\n  {YELLOW(f'⚠️  SOFT MISS')} – expected ~{soft}, got {actual}")
            print(f"     (AI responses are non-deterministic; this is not a hard failure)")

    # AI fallback annotation
    if case.get("ai_may_fire"):
        ai_fired = any(v.get("enhanced_sources") for v in verdicts)
        if ai_fired:
            print(f"  {CYAN('🤖 AI fallback activated')} ✓")
        else:
            print(f"  {YELLOW('⚠️  AI fallback did not fire')} (claim may be in local index, or key not set)")

    if not any_checks:
        print(f"\n  {GREEN('✅ PASS')} – pipeline completed without errors")

    return not hard_fail, hard_fail


# ─────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="FaktCheckr E2E Test Suite v2")
    parser.add_argument("--url",     default=GATEWAY_URL)
    parser.add_argument("--notify",  action="store_true")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--test",    type=int, default=None,
                        help="Run only test N (1-based)")
    parser.add_argument("--list",    action="store_true",
                        help="List all test cases and exit")
    args = parser.parse_args()

    if args.list:
        print(f"\n{'='*64}")
        print(BOLD("  FaktCheckr Test Cases"))
        print(f"{'='*64}")
        for i, c in enumerate(TEST_CASES, 1):
            tag = CYAN("[AI]") if c.get("ai_may_fire") else CYAN("[DB]")
            print(f"  {i:2}. {tag}  {c['name']}")
        print()
        sys.exit(0)

    base_url = args.url.rstrip("/")

    print(f"\n{BOLD('='*64)}")
    print(BOLD("  🔎  FaktCheckr – End-to-End Test Suite (v2)"))
    print(BOLD("="*64))
    print(f"  Gateway : {base_url}")
    print(f"  Notify  : {'yes' if args.notify else 'no'}")

    if not check_health(base_url):
        print(f"\n  {RED('❌ Services unhealthy — aborting.')}")
        print("  Run:  docker-compose up --build")
        sys.exit(1)

    cases     = TEST_CASES if args.test is None else [TEST_CASES[args.test - 1]]
    n_passed  = 0
    n_failed  = 0
    wall_start = time.time()

    for i, case in enumerate(cases, 1):
        tag   = CYAN("[AI]") if case.get("ai_may_fire") else CYAN("[DB]")
        label = BOLD(case["name"])
        print(f"\n{BOLD('─'*64)}")
        print(f"  Test {i}/{len(cases)}  {tag}  {label}")
        print(f"  Input : \"{case['text'][:75]}\"")

        t0 = time.time()
        ok, hard = run_single_test(case, base_url, args.notify, args.verbose)
        print(f"  ⏱   {(time.time()-t0)*1000:.0f} ms")

        if hard:
            n_failed += 1
        else:
            n_passed += 1

    show_metrics(base_url)

    wall = time.time() - wall_start
    print(f"\n{BOLD('='*64)}")
    result_str = GREEN("ALL PASSED") if n_failed == 0 else RED(f"{n_failed} FAILED")
    print(f"  📊  {n_passed}/{len(cases)} passed  |  {result_str}  |  {wall:.1f}s total")
    if n_failed == 0:
        print(f"  {GREEN('🎉  Full pipeline verified successfully!')}")
    else:
        print(f"  {YELLOW('⚠️   Check logs:  docker-compose logs -f verification-service')}")
    print(BOLD("="*64) + "\n")

    sys.exit(0 if n_failed == 0 else 1)


if __name__ == "__main__":
    main()
