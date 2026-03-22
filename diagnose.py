#!/usr/bin/env python3
"""
FaktCheckr – Diagnostic Script
================================
Run this to find out exactly why you're getting UNVERIFIED.

Usage:
    python diagnose.py                        # checks localhost:8000
    python diagnose.py --url http://host:8000
    python diagnose.py --claim "your claim"   # test a specific claim
"""

import sys
import os
import argparse
from pathlib import Path

try:
    import httpx
except ImportError:
    print("Install httpx first:  pip install httpx")
    sys.exit(1)

# ── Colour helpers ─────────────────────────────────────────
def _c(code, t): return f"\033[{code}m{t}\033[0m" if sys.stdout.isatty() else t
OK    = lambda t: _c("32", t)
FAIL  = lambda t: _c("31", t)
WARN  = lambda t: _c("33", t)
INFO  = lambda t: _c("36", t)
BOLD  = lambda t: _c("1",  t)

SEP = "─" * 60


def check_env_file():
    """Check secrets/.env for missing or placeholder values."""
    print(f"\n{BOLD('1. Checking secrets/.env')}")
    print(SEP)

    env_paths = [
        Path("secrets/.env"),
        Path("/secrets/.env"),
    ]
    env_file = None
    for p in env_paths:
        if p.exists():
            env_file = p
            break

    if not env_file:
        print(FAIL("  ❌ secrets/.env not found!"))
        print(f"  Fix: cp secrets/.env.example secrets/.env  then fill in your values")
        return {}

    print(f"  {OK('✅')} Found: {env_file}")

    # Parse env file
    values = {}
    with open(env_file) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                values[k.strip()] = v.strip()

    # Check each key
    checks = [
        ("GROQ_API_KEY",      "Groq AI fallback",     True),
        ("TELEGRAM_BOT_TOKEN",  "Telegram alerts",        False),
        ("TELEGRAM_CHAT_ID",    "Telegram alerts",        False),
    ]

    for key, purpose, critical in checks:
        val = values.get(key, "")
        is_placeholder = not val or val.upper().startswith("REPLACE_") or val in (
            "your_google_api_key_here", "YOUR_GROQ_API_KEY", ""
        )
        if is_placeholder:
            icon = FAIL("  ❌") if critical else WARN("  ⚠️ ")
            label = "MISSING/PLACEHOLDER"
            hint = f" ← {'REQUIRED for AI fallback' if critical else 'optional'}"
        else:
            icon = OK("  ✅")
            label = val[:6] + "..." + val[-4:] if len(val) > 12 else "set"
            hint = ""
        print(f"{icon} {key:<28} = {label}{hint}")

    return values


def check_health(base_url):
    """Check health of all services."""
    print(f"\n{BOLD('2. Service Health')}")
    print(SEP)
    try:
        r = httpx.get(f"{base_url}/health", timeout=10)
        data = r.json()
        overall = data.get("status", "unknown")
        icon = OK("✅") if overall == "ok" else WARN("⚠️ ")
        print(f"  {icon} Gateway: {overall.upper()}")

        for svc, info in data.get("services", {}).items():
            if not isinstance(info, dict):
                continue
            s = info.get("status", "unknown")
            icon = OK("  ✅") if s == "ok" else FAIL("  ❌")
            print(f"{icon} {svc:<30}: {s.upper()}")
            if "gemini_enabled" in info:
                g = info["gemini_enabled"]
                gi = OK("      ✅ Groq: enabled") if g else FAIL("      ❌ Groq: DISABLED (GROQ_API_KEY not set)")
                print(gi)
            if "factcheck_enabled" in info:
                fc = info["factcheck_enabled"]
                fi = OK("      ✅ FactCheck.org: enabled") if fc else WARN("      ⚠️  FactCheck.org: dependencies not installed")
                print(fi)
        return data
    except httpx.ConnectError:
        print(FAIL(f"  ❌ Cannot reach {base_url}"))
        print(f"  Fix: docker-compose up --build")
        return None
    except Exception as e:
        print(FAIL(f"  ❌ Health check failed: {e}"))
        return None


def check_metrics(base_url):
    """Show pipeline metrics."""
    print(f"\n{BOLD('3. Pipeline Metrics (this session)')}")
    print(SEP)
    try:
        r = httpx.get(f"{base_url}/metrics", timeout=10)
        vs = r.json().get("verification-service", {})
        if not vs:
            print(WARN("  ⚠️  No metrics yet (no requests processed)"))
            return
        print(f"  total_verifications : {vs.get('total_verifications', 0)}")
        print(f"  retrieval_hits      : {vs.get('retrieval_hits', 0)}")
        print(f"  ai_fallbacks        : {vs.get('ai_fallbacks', 0)}")
        print(f"  factcheck_hits      : {vs.get('factcheck_hits', 0)}")
        print(f"  true_count          : {vs.get('true_count', 0)}")
        print(f"  false_count         : {vs.get('false_count', 0)}")
        print(f"  unverified_count    : {vs.get('unverified_count', 0)}")

        ai_falls = vs.get("ai_fallbacks", 0)
        if ai_falls > 0 and vs.get("factcheck_hits", 0) == 0:
            print(WARN("\n  ⚠️  AI fallback fired but FactCheck.org returned 0 hits"))
            print(WARN("     (this is normal if claims are not in their DB)"))
    except Exception as e:
        print(WARN(f"  ⚠️  Metrics unavailable: {e}"))


def test_claim(base_url, claim_text):
    """Test a specific claim and explain the result."""
    print(f"\n{BOLD('4. Claim Test')}")
    print(SEP)
    print(f"  Input: \"{claim_text}\"")
    try:
        r = httpx.post(
            f"{base_url}/verify",
            json={"text": claim_text, "notify": False},
            timeout=90,
        )
        r.raise_for_status()
        data = r.json()
    except httpx.TimeoutException:
        print(FAIL("  ❌ Request timed out (90s). Is the verification service stuck?"))
        print("     Check: docker-compose logs verification-service")
        return
    except httpx.ConnectError:
        print(FAIL(f"  ❌ Cannot reach {base_url}"))
        return
    except Exception as e:
        print(FAIL(f"  ❌ Request failed: {e}"))
        return

    overall = data.get("overall_verdict", "?")
    conf    = data.get("overall_confidence", 0)
    ms      = data.get("processing_time_ms", 0)
    icon    = {"TRUE": "✅", "FALSE": "❌", "MISLEADING": "⚠️", "UNVERIFIED": "🔍"}.get(overall, "❓")

    print(f"\n  {icon} Overall: {BOLD(overall)} ({conf*100:.0f}% confidence)")
    print(f"  ⏱  {ms:.0f} ms")

    for i, v in enumerate(data.get("verdicts", []), 1):
        print(f"\n  Claim {i}: {v['raw_claim'][:70]}")
        print(f"  Verdict  : {v['verdict']} (conf={v['confidence']:.3f})")
        print(f"  Sim score: {v['similarity_score']:.3f}  {'← FAISS matched' if v['similarity_score'] > 0 else '← no FAISS match → fallback ran'}")
        print(f"  Sources  : {v.get('enhanced_sources') or ['FAISS retrieval']}")
        print(f"  Explain  : {v['explanation'][:150]}")
        if v.get("factcheck_url"):
            print(f"  FC URL   : {v['factcheck_url']}")

        # Explain what happened
        if v["verdict"] == "UNVERIFIED" and v["similarity_score"] == 0.0:
            print()
            if not v.get("enhanced_sources"):
                print(WARN("  ⚠️  WHY UNVERIFIED:"))
                print(WARN("     • Claim not in local FAISS database (similarity=0)"))
                expl = v.get("explanation", "")
                if "GROQ_API_KEY" in expl or "not configured" in expl.lower():
                    print(FAIL("     • GROQ_API_KEY is not set → Gemini fallback is DISABLED"))
                    print(INFO("     • FIX: Set GROQ_API_KEY in secrets/.env then rebuild"))
                    print(INFO("       docker-compose restart verification-service"))
                elif "FactCheck.org" in expl:
                    print(WARN("     • Gemini ran but couldn't resolve this specific claim"))
                    print(WARN("     • FactCheck.org had no matching article"))
                    print(INFO("     • FIX: Add this claim to data/sample_claims.json"))
            else:
                print(WARN("  ⚠️  WHY UNVERIFIED:"))
                print(WARN("     • Both Gemini and FactCheck.org were inconclusive"))
                print(INFO("     • FIX: Add this claim to data/sample_claims.json"))


def print_fix_instructions(env_values):
    """Print actionable fix instructions based on what's wrong."""
    print(f"\n{BOLD('5. Fix Instructions')}")
    print(SEP)

    google_key = env_values.get("GROQ_API_KEY", "")
    key_missing = not google_key or google_key.upper().startswith("REPLACE_")

    if key_missing:
        print(BOLD(FAIL("  PRIMARY FIX: Set your Google API key")))
        print()
        print("  Step 1: Get a FREE key at:")
        print(INFO("          https://aistudio.google.com/api-keys"))
        print()
        print("  Step 2: Edit secrets/.env:")
        print(INFO("          GROQ_API_KEY=AIzaSy...your_actual_key_here"))
        print()
        print("  Step 3: Restart ONLY the verification service (no full rebuild needed):")
        print(INFO("          docker-compose restart verification-service"))
        print()
        print("  Step 4: Verify it worked:")
        print(INFO("          curl http://localhost:8003/health"))
        print(INFO('          # Should show: "gemini_enabled": true'))
        print()
        print("  Step 5: Re-test your claim:")
        print(INFO('          curl -X POST http://localhost:8000/verify \\'))
        print(INFO('            -H "Content-Type: application/json" \\'))
        print(INFO('            -d \'{"text": "apollo 11 was fake"}\''))
    else:
        print(OK("  ✅ GROQ_API_KEY is set."))
        print()
        print("  If you're still getting UNVERIFIED, try:")
        print("  1. Check docker logs: docker-compose logs verification-service")
        print("  2. Verify key is valid: https://aistudio.google.com/api-keys")
        print("  3. Check internet access from container:")
        print(INFO("     docker exec faktcheckr-verification curl -s https://generativelanguage.googleapis.com"))
        print("  4. Add the claim to the local database:")
        print(INFO("     Edit data/sample_claims.json and restart retrieval-service"))

    print()
    print(BOLD("  ALTERNATIVE: Add claim to local database"))
    print("  Edit data/sample_claims.json, add your claim, then:")
    print(INFO("  docker-compose restart retrieval-service"))


def main():
    parser = argparse.ArgumentParser(description="FaktCheckr Diagnostic Tool")
    parser.add_argument("--url",   default="http://localhost:8000")
    parser.add_argument("--claim", default="apollo 11 was fake",
                        help="Claim text to test (default: 'apollo 11 was fake')")
    args = parser.parse_args()

    print(f"\n{BOLD('='*60)}")
    print(BOLD("  🔍  FaktCheckr Diagnostic Tool"))
    print(BOLD("="*60))
    print(f"  Gateway: {args.url}")
    print(f"  Claim:   \"{args.claim}\"")

    env_values = check_env_file()
    health_data = check_health(args.url)

    if health_data:
        check_metrics(args.url)
        test_claim(args.url, args.claim)

    print_fix_instructions(env_values)

    print(f"\n{BOLD('='*60)}\n")


if __name__ == "__main__":
    main()
