#!/usr/bin/env python3
"""
FaktCheckr – Unit Tests (v4 – Groq/Llama)
==========================================
Tests ai_verifier.py (Groq) and factcheck_scraper.py.
Runs without Docker, without network access, without API keys.
All external dependencies are mocked.

Usage:
    python test_units.py
    python -m pytest test_units.py -v
"""

import os
import sys
import types
import unittest
import unittest.mock as mock

# ── Stub external packages BEFORE importing project modules ──
def _stub_external_packages():
    dotenv_mod = types.ModuleType("dotenv")
    dotenv_mod.load_dotenv = lambda *a, **kw: None
    sys.modules["dotenv"] = dotenv_mod
    sys.modules["requests"] = mock.MagicMock()
    sys.modules["bs4"] = mock.MagicMock()

_stub_external_packages()

sys.path.insert(0, "services/verification_service")
from ai_verifier       import (_parse_groq_response, GeminiVerifier,
                                _disabled_response, _error_response,
                                GROQ_MODEL, GROQ_API_URL)
from factcheck_scraper import (_infer_verdict_from_text, _clean_text,
                                FactCheckScraper)


# ═══════════════════════════════════════════════════════════
# _parse_groq_response
# ═══════════════════════════════════════════════════════════

class TestParseGroqResponse(unittest.TestCase):
    """Tests for _parse_groq_response() — Groq/Llama structured output parser."""

    def test_false_verdict(self):
        txt = "VERDICT: FALSE\nCONFIDENCE: 0.97\nEXPLANATION: Germany was defeated in WW2 and surrendered on May 8, 1945."
        r = _parse_groq_response(txt)
        self.assertEqual(r["verdict"], "FALSE")
        self.assertAlmostEqual(r["confidence"], 0.97, places=2)
        self.assertIn("1945", r["explanation"])
        self.assertIsNone(r["hf_error"])

    def test_true_verdict(self):
        txt = "VERDICT: TRUE\nCONFIDENCE: 0.99\nEXPLANATION: India gained independence from Britain on 15 August 1947."
        r = _parse_groq_response(txt)
        self.assertEqual(r["verdict"], "TRUE")
        self.assertGreater(r["confidence"], 0.95)

    def test_misleading_verdict(self):
        txt = "VERDICT: MISLEADING\nCONFIDENCE: 0.82\nEXPLANATION: Vitamin C may reduce cold duration but does not prevent colds."
        r = _parse_groq_response(txt)
        self.assertEqual(r["verdict"], "MISLEADING")
        self.assertAlmostEqual(r["confidence"], 0.82, places=2)

    def test_unverified_verdict(self):
        txt = "VERDICT: UNVERIFIED\nCONFIDENCE: 0.3\nEXPLANATION: This is a recent news claim that cannot be verified."
        r = _parse_groq_response(txt)
        self.assertEqual(r["verdict"], "UNVERIFIED")

    def test_case_insensitive_parsing(self):
        txt = "verdict: false\nconfidence: 0.88\nexplanation: debunked claim."
        r = _parse_groq_response(txt)
        self.assertEqual(r["verdict"], "FALSE")

    def test_confidence_clamped_to_1(self):
        txt = "VERDICT: TRUE\nCONFIDENCE: 1.5\nEXPLANATION: Very confident."
        r = _parse_groq_response(txt)
        self.assertLessEqual(r["confidence"], 1.0)

    def test_confidence_never_negative(self):
        txt = "VERDICT: FALSE\nCONFIDENCE: -0.2\nEXPLANATION: Odd value."
        r = _parse_groq_response(txt)
        self.assertGreaterEqual(r["confidence"], 0.0)

    def test_malformed_response_returns_unverified(self):
        txt = "I cannot determine this."
        r = _parse_groq_response(txt)
        self.assertEqual(r["verdict"], "UNVERIFIED")
        self.assertEqual(r["confidence"], 0.5)  # default

    def test_sources_always_present(self):
        txt = "VERDICT: TRUE\nCONFIDENCE: 0.9\nEXPLANATION: Test."
        r = _parse_groq_response(txt)
        self.assertIn("sources", r)
        self.assertIsInstance(r["sources"], list)
        self.assertGreater(len(r["sources"]), 0)
        self.assertIn("Groq", r["sources"][0])

    def test_explanation_truncated(self):
        long = "x" * 500
        txt = f"VERDICT: FALSE\nCONFIDENCE: 0.8\nEXPLANATION: {long}"
        r = _parse_groq_response(txt)
        self.assertLessEqual(len(r["explanation"]), 410)


# ═══════════════════════════════════════════════════════════
# GeminiVerifier (Groq-backed)
# ═══════════════════════════════════════════════════════════

class TestGroqVerifier(unittest.TestCase):

    def setUp(self):
        os.environ.pop("GROQ_API_KEY", None)

    def test_disabled_when_no_key(self):
        v = GeminiVerifier()
        self.assertFalse(v.is_enabled())

    def test_disabled_with_placeholder(self):
        os.environ["GROQ_API_KEY"] = "REPLACE_WITH_YOUR_GROQ_API_KEY"
        v = GeminiVerifier()
        self.assertFalse(v.is_enabled())

    def test_enabled_with_real_key(self):
        os.environ["GROQ_API_KEY"] = "gsk_test123abc"
        v = GeminiVerifier()
        self.assertTrue(v.is_enabled())

    def test_disabled_response_structure(self):
        import asyncio
        v = GeminiVerifier()
        loop = asyncio.new_event_loop()
        result = loop.run_until_complete(v.verify("test claim"))
        loop.close()
        self.assertEqual(result["verdict"], "UNVERIFIED")
        self.assertEqual(result["confidence"], 0.0)
        self.assertIn("GROQ_API_KEY", result["explanation"])
        self.assertIsInstance(result["sources"], list)


# ═══════════════════════════════════════════════════════════
# Helper responses
# ═══════════════════════════════════════════════════════════

class TestHelperResponses(unittest.TestCase):

    def test_disabled_response_mentions_groq(self):
        r = _disabled_response()
        self.assertEqual(r["verdict"], "UNVERIFIED")
        self.assertIn("GROQ_API_KEY", r["explanation"])
        self.assertIn("console.groq.com", r["explanation"])

    def test_error_response_contains_detail(self):
        r = _error_response("connection refused")
        self.assertEqual(r["verdict"], "UNVERIFIED")
        self.assertIn("connection refused", r["explanation"])
        self.assertEqual(r["hf_error"], "connection refused")


# ═══════════════════════════════════════════════════════════
# Model config sanity checks
# ═══════════════════════════════════════════════════════════

class TestModelConfig(unittest.TestCase):

    def test_groq_model_name(self):
        self.assertEqual(GROQ_MODEL, "llama-3.3-70b-versatile")

    def test_groq_api_url(self):
        self.assertIn("groq.com", GROQ_API_URL)

    def test_no_huggingface_references_in_module(self):
        src = open("services/verification_service/ai_verifier.py").read()
        self.assertNotIn("HF_API_KEY",           src)
        self.assertNotIn("bart-large-mnli",       src)
        self.assertNotIn("huggingface_hub",        src)
        self.assertNotIn("InferenceClient",        src)

    def test_no_gemini_references_in_module(self):
        src = open("services/verification_service/ai_verifier.py").read()
        self.assertNotIn("GOOGLE_API_KEY", src)
        self.assertNotIn("google-genai",   src)
        self.assertNotIn("gemini-2.0",     src)

    def test_retry_logic_present(self):
        src = open("services/verification_service/ai_verifier.py").read()
        self.assertIn("MAX_RETRIES",     src)
        self.assertIn("time.sleep",      src)
        self.assertIn("429",             src)
        self.assertIn("RETRY_WAIT_SECS", src)

    def test_requirements_no_huggingface_hub(self):
        req = open("services/verification_service/requirements.txt").read()
        self.assertNotIn("huggingface_hub", req)
        self.assertNotIn("google-genai",    req)
        self.assertIn("requests",           req)


# ═══════════════════════════════════════════════════════════
# factcheck_scraper.py
# ═══════════════════════════════════════════════════════════

class TestInferVerdictFromText(unittest.TestCase):

    def test_false_from_keywords(self):
        v, c = _infer_verdict_from_text("This claim is false and has been debunked")
        self.assertEqual(v, "FALSE")
        self.assertGreater(c, 0.4)

    def test_true_from_keywords(self):
        v, c = _infer_verdict_from_text("This is accurate and has been confirmed as verified")
        self.assertEqual(v, "TRUE")
        self.assertGreater(c, 0.4)

    def test_misleading_from_keywords(self):
        v, c = _infer_verdict_from_text("This claim is misleading and lacks context, partially true")
        self.assertEqual(v, "MISLEADING")

    def test_unverified_no_signal(self):
        v, c = _infer_verdict_from_text("A random article about cooking recipes")
        self.assertEqual(v, "UNVERIFIED")

    def test_confidence_in_range(self):
        for text in ["false debunked", "true accurate", "misleading context", "random text"]:
            v, c = _infer_verdict_from_text(text)
            self.assertGreaterEqual(c, 0.0)
            self.assertLessEqual(c, 1.0)


class TestCleanText(unittest.TestCase):

    def test_strips_whitespace(self):
        self.assertEqual(_clean_text("  hello   world  "), "hello world")

    def test_collapses_newlines(self):
        self.assertEqual(_clean_text("line1\n\n\nline2"), "line1 line2")

    def test_truncates(self):
        self.assertLessEqual(len(_clean_text("x" * 500)), 405)


class TestFactCheckScraper(unittest.TestCase):

    def test_init_does_not_crash(self):
        s = FactCheckScraper()
        self.assertIsInstance(s.is_enabled(), bool)

    def test_error_response_structure(self):
        r = FactCheckScraper._error_response("test error")
        self.assertEqual(r["found"], False)
        self.assertEqual(r["verdict"], "UNVERIFIED")
        self.assertIn("test error", r["summary"])

    def test_timeout_response_structure(self):
        r = FactCheckScraper._timeout_response()
        self.assertEqual(r["found"], False)
        self.assertEqual(r["verdict"], "UNVERIFIED")


# ═══════════════════════════════════════════════════════════
# Combination logic (mirrors main.py exactly)
# ═══════════════════════════════════════════════════════════

class TestCombinationLogic(unittest.TestCase):

    def _combine(self, ai_v, ai_c, fc_v, fc_c, fc_found):
        ai_resolved = ai_v != "UNVERIFIED" and ai_c > 0.3
        fc_resolved = fc_v != "UNVERIFIED" and fc_c > 0.3 and fc_found
        if ai_resolved and fc_resolved:
            if ai_v == fc_v:
                return ai_v, round(min((ai_c + fc_c)/2 + 0.10, 0.95), 3), "both_agree"
            return ai_v, round(ai_c * 0.75, 3), "disagree"
        if ai_resolved:
            return ai_v, round(ai_c * 0.85, 3), "ai_only"
        if fc_resolved:
            return fc_v, round(fc_c * 0.85, 3), "fc_only"
        return "UNVERIFIED", 0.0, "neither"

    def test_both_agree(self):
        v, c, m = self._combine("FALSE", 0.97, "FALSE", 0.70, True)
        self.assertEqual(v, "FALSE")
        self.assertEqual(m, "both_agree")
        self.assertLessEqual(c, 0.95)

    def test_disagree_ai_wins(self):
        v, c, m = self._combine("FALSE", 0.97, "TRUE", 0.65, True)
        self.assertEqual(v, "FALSE")
        self.assertEqual(m, "disagree")

    def test_ai_only(self):
        v, c, m = self._combine("FALSE", 0.97, "UNVERIFIED", 0.0, False)
        self.assertEqual(v, "FALSE")
        self.assertEqual(m, "ai_only")

    def test_fc_only(self):
        v, c, m = self._combine("UNVERIFIED", 0.0, "FALSE", 0.70, True)
        self.assertEqual(v, "FALSE")
        self.assertEqual(m, "fc_only")

    def test_neither(self):
        v, c, m = self._combine("UNVERIFIED", 0.0, "UNVERIFIED", 0.0, False)
        self.assertEqual(v, "UNVERIFIED")
        self.assertEqual(c, 0.0)

    def test_low_confidence_not_resolved(self):
        v, c, m = self._combine("FALSE", 0.2, "UNVERIFIED", 0.0, False)
        self.assertEqual(v, "UNVERIFIED")

    def test_fc_not_found_ignored(self):
        v, c, m = self._combine("UNVERIFIED", 0.0, "FALSE", 0.90, False)
        self.assertEqual(v, "UNVERIFIED")

    def test_both_agree_capped_at_95(self):
        v, c, m = self._combine("TRUE", 0.95, "TRUE", 0.95, True)
        self.assertLessEqual(c, 0.95)


# ── Runner ────────────────────────────────────────────────
if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite  = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
