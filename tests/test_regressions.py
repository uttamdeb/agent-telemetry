"""Stdlib regression tests; all stores and cache actions use temporary fixtures."""
import contextlib
import copy
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dashboard as D
import parser as P


class RegressionTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="telemetry-test-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        patches = [
            patch.dict(D._state, {"files": {}, "version": D.CACHE_VERSION}),
            patch.dict(D._meta, D._meta.copy()),
            patch.dict(D._dirty, {"v": False}),
            patch.dict(D._grew, {"v": False}),
            patch.dict(D._gen, D._gen.copy()),
            patch.object(D, "CACHE_PATH", str(self.root / "cache.json")),
            patch.object(D, "save_cache"),
            patch.object(P, "_copilot_project_map", return_value={}),
            patch.object(D, "_peer_items", return_value=[]),
            patch.object(D, "_local_id", return_value="local-test"),
            patch.object(D, "_devices_meta", return_value=[]),
            patch.object(D, "_context_files", return_value=[]),
            patch.object(D, "_installed", return_value=[]),
            patch.object(D, "_mcp_servers", return_value={}),
        ]
        for mock in patches:
            mock.start()
            self.addCleanup(mock.stop)

    def aggregate(self, source="copilot", device=None):
        agg = P._blank_agg(source, "fixture")
        P._rec(agg, "2026-10-02", "Gemini 4 Argon").update(
            {"in": 100, "out": 10, "asst": 1})
        if device:
            agg["_device"] = device
        return agg

    def test_gpt_6_1_terra_is_named_and_priced_from_every_source(self):
        # Verified against developers.openai.com/api/docs/pricing (2026-10-30): $1 / $5, cached $0.05,
        # 30-minute cache write $1.25, short context. It priced at $0 before, though every source named it.
        for raw in ("gpt-6.1-terra", "openai/gpt-6.1-terra", "GPT-6.1 Terra", "gpt-6.1-terra-2026-10-26"):
            with self.subTest(raw=raw):
                self.assertEqual(P._canonicalize(raw), "GPT-6.1 Terra")
                self.assertEqual(P.price_of(raw, "2026-10-30"), (1, 5, 1.25, 0, 0.05))
        self.assertEqual(P.normalize_codex("gpt-6.1-terra"), "GPT-6.1 Terra")
        self.assertEqual(P.normalize_copilot("gpt-6.1-terra", ""), "GPT-6.1 Terra")
        self.assertEqual(P._normalize_opencode("gpt-6.1-terra", "openai"), "GPT-6.1 Terra")
        self.assertEqual(P.price_of("GPT-6.1 Sol", "2026-10-30"), (2, 10, 2.50, 0, 0.10), "Sol unchanged")

    def test_gpt_6_2_astra_and_sol_are_named_and_priced_from_every_source(self):
        # Verified against developers.openai.com/api/docs/pricing and the model pages (2026-11-18):
        # launched 2026-11-17. Astra $8 / $40, cached $0.40, 30-minute cache write $10; Sol $2 / $10,
        # cached $0.10, write $2.50, unchanged from 6.1. Short context. Both priced at $0 before.
        rates = {"Astra": (8, 40, 10.00, 0, 0.40), "Sol": (2, 10, 2.50, 0, 0.10)}
        for tier, rate in rates.items():
            name = f"GPT-6.2 {tier}"
            for raw in (f"gpt-6.2-{tier.lower()}", f"openai/gpt-6.2-{tier.lower()}", name, f"OpenAI: {name}"):
                with self.subTest(raw=raw):
                    self.assertEqual(P._canonicalize(raw), name)
                    self.assertEqual(P.price_of(raw, "2026-11-18"), rate)
            self.assertEqual(P.normalize_codex(f"gpt-6.2-{tier.lower()}"), name)
            self.assertEqual(P.normalize_copilot(f"gpt-6.2-{tier.lower()}", ""), name)
            self.assertEqual(P._normalize_opencode(f"gpt-6.2-{tier.lower()}", "openai"), name)
        self.assertEqual(P.price_of("GPT-6 Astra", "2026-11-18"), (10, 50, 12.50, 0, 1), "GPT-6 Astra unchanged")
        self.assertEqual(P.price_of("GPT-6.1 Sol", "2026-11-18"), (2, 10, 2.50, 0, 0.10), "6.1 Sol unchanged")

    def test_gpt_6_3_astra_is_priced_and_sol_waits_for_its_own_published_rates(self):
        # Astra launched by 2026-12-12: its model page and OpenAI's pricing page list $8 / $40, cached
        # $0.40, 30-minute cache write $10 (short context), Fast 2x. Sol has no model page or pricing row
        # yet, so it keeps its name and reads $0 rather than borrowing a rate; adding its verified row
        # later reprices everything, because prices are computed when a page is served.
        rates = {"Astra": (8, 40, 10.00, 0, 0.40), "Sol": (0, 0, 0, 0, 0)}
        fast = {"Astra": (16, 80, 20, 0, 0.80), "Sol": (0, 0, 0, 0, 0)}
        for tier in ("Astra", "Sol"):
            name = f"GPT-6.3 {tier}"
            for raw in (f"gpt-6.3-{tier.lower()}", f"openai/gpt-6.3-{tier.lower()}", name, f"OpenAI: {name}",
                        f"gpt-6.3-{tier.lower()}-2026-12-16"):
                with self.subTest(raw=raw):
                    self.assertEqual(P._canonicalize(raw), name)
                    self.assertEqual(P.price_of(raw, "2026-12-12"), rates[tier])
            self.assertEqual(P.normalize_codex(f"gpt-6.3-{tier.lower()}"), name)
            self.assertEqual(P.normalize_copilot(f"gpt-6.3-{tier.lower()}", ""), name)
            self.assertEqual(P._normalize_opencode(f"gpt-6.3-{tier.lower()}", "openai"), name)
            self.assertEqual(P.vendor_of(name), "OpenAI")
            self.assertEqual(P.price_of(name + P.FAST_SUFFIX), fast[tier])
        self.assertEqual(P.price_of("GPT-6.2 Astra", "2026-12-12"), rates["Astra"], "6.2 Astra unchanged")

    def test_mai_code_models_are_named_and_priced_from_every_source(self):
        # GitHub's models-and-pricing page (2026-11-18): MAI Code 2 $0.50 / $2.50, cached $0.025 and
        # MAI Code 2 Flash $0.05 / $0.25, cached $0.005, both promotional until 2027-05-17 (the later
        # rate is not encoded ahead of time); MAI-Code-1.1-Flash $0.20 / $1.20, cached $0.02. Only the
        # exact "MAI-Code-1.1-Flash" spelling priced before; OpenCode's lower-case id read $0.
        expected = {
            "MAI Code 2": (0.50, 2.50, 0, 0, 0.025),
            "MAI Code 2 Flash": (0.05, 0.25, 0, 0, 0.005),
            "MAI-Code-1.1-Flash": (0.20, 1.20, 0, 0, 0.02),
        }
        aliases = {
            "MAI Code 2": ("MAI Code 2", "mai-code-2", "MAI-Code-2", "microsoft/mai-code-2"),
            "MAI Code 2 Flash": ("MAI Code 2 Flash", "mai-code-2-flash", "MAI-Code-2-Flash",
                                 "microsoft/mai-code-2-flash"),
            "MAI-Code-1.1-Flash": ("MAI-Code-1.1-Flash", "mai-code-1.1-flash", "MAI Code 1.1 Flash",
                                   "microsoft/mai-code-1.1-flash"),
        }
        for name, spellings in aliases.items():
            for raw in spellings:
                with self.subTest(raw=raw):
                    self.assertEqual(P._canonicalize(raw), name)
                    self.assertEqual(P._normalize_opencode(raw, "microsoft"), name)
                    self.assertEqual(P.normalize_copilot(raw, ""), name)
                    self.assertEqual(P.price_of(raw, "2026-11-18"), expected[name])
        # a version with no price row keeps its own spelling instead of borrowing another's rate
        for raw in ("MAI-Code-1-Flash", "MAI-Code-1.1", "MAI Code 3"):
            with self.subTest(raw=raw):
                self.assertEqual(P.price_of(raw, "2026-11-18"), (0, 0, 0, 0, 0))

    def test_fable_and_mythos_5_2_are_named_and_priced_from_every_source(self):
        # Verified against platform.claude.com pricing and release notes (2026-11-10): launched
        # 2026-11-09 at $8 / $40, cache writes $10 / $16, cache read $0.20 (0.025x input); fast
        # mode $16 / $80 with the same multipliers. Other tools' Fable/Mythos ids priced at $0.
        for tier in ("fable", "mythos"):
            name = f"Claude {tier.capitalize()} 5.2"
            self.assertEqual(P.normalize_claude(f"claude-{tier}-5-2"), name)
            for raw in (f"claude-{tier}-5-2", f"anthropic/claude-{tier}-5.2", name,
                        f"claude-{tier}-5-2-20261109"):
                with self.subTest(raw=raw):
                    self.assertEqual(P._canonicalize(raw), name)
                    self.assertEqual(P._normalize_opencode(raw, "anthropic"), name)
                    self.assertEqual(P._normalize_hermes(raw), name)
                    self.assertEqual(P._normalize_cursor_model(raw), name)
                    self.assertEqual(P.normalize_copilot(raw, ""), name)
                    self.assertEqual(P.price_of(raw), (8, 40, 10, 16, 0.20))
            self.assertEqual(P.price_of(name + P.FAST_SUFFIX), (16, 80, 20, 32, 0.40))
            self.assertEqual(P.price_of(f"Claude {tier.capitalize()} 5.1"), (10, 50, 12.5, 20, 0.25))
            self.assertEqual(P._normalize_opencode(f"claude-{tier}-5-1", "anthropic"),
                             f"Claude {tier.capitalize()} 5.1")
        self.assertEqual(P._canonicalize("anthropic/claude-mythos-preview"), "Claude Mythos Preview")
        self.assertEqual(P._canonicalize("claude-sonnet-4-5"), "Claude Sonnet 4.5", "other tiers unchanged")
        args = ("Claude Fable 5.2", 1_000_000, 1_000_000, 1_000_000, 0, 0)
        self.assertAlmostEqual(D._cost("opencode", *args), 48.2)
        self.assertAlmostEqual(D._cost("hermes", "claude-fable-5-2", *args[1:]), 48.2)

    def test_sonnet_5_5_cache_read_cut_is_dated(self):
        # Anthropic's release notes, 2026-10-07: Sonnet 5.5 cache reads $0.20 -> $0.10 per 1M
        # (0.05x input). Cache writes and every other price unchanged; Sonnet 5 keeps 0.1x.
        before, after = (2, 10, 2.5, 4, 0.20), (2, 10, 2.5, 4, 0.10)
        self.assertEqual(P.price_of("Claude Sonnet 5.5", "2026-10-06"), before)
        self.assertEqual(P.price_of("Claude Sonnet 5.5", "2026-10-07"), after)
        self.assertEqual(P.price_of("Claude Sonnet 5.5"), after)
        self.assertEqual(P.price_of("Claude Sonnet 5", "2026-10-07"), before)
        reads = ("Claude Sonnet 5.5", 0, 0, 1_000_000, 0, 0)
        self.assertAlmostEqual(D._cost("claude", *reads, date="2026-10-06"), 0.20)
        self.assertAlmostEqual(D._cost("claude", *reads, date="2026-10-07"), 0.10)

    def test_opus_and_sonnet_5_6_are_priced_from_every_tool(self):
        # platform.claude.com pricing + release notes, verified 2026-12-22 (launched 2026-12-21):
        # 5.5's rates — Opus $4/$20, Sonnet $2/$10, writes 1.25x/2x, reads 0.05x. Opus 5.6 fast $8/$40.
        rates = {"Claude Opus 5.6": (4, 20, 5, 8, 0.20), "Claude Sonnet 5.6": (2, 10, 2.5, 4, 0.10)}
        spellings = {
            "Claude Opus 5.6": [P.normalize_claude("claude-opus-5-6"), P._canonicalize("anthropic/claude-opus-5-6"),
                                P.normalize_copilot("claude-opus-5-6", "Claude Opus 5.6 • 3x"),
                                P._canonicalize("global.anthropic.claude-opus-5-6")],
            "Claude Sonnet 5.6": [P.normalize_claude("claude-sonnet-5-6"), P._canonicalize("claude-sonnet-5-6"),
                                  P.normalize_copilot("anthropic/claude-sonnet-5-6", None),
                                  P._canonicalize("Claude Sonnet 5.6")],
        }
        for name, rate in rates.items():
            with self.subTest(name=name):
                self.assertEqual(set(spellings[name]), {name})
                self.assertEqual(P.price_of(name, "2026-12-21"), rate)
                self.assertEqual(P.vendor_of(name), "Anthropic")
        self.assertAlmostEqual(D._cost("claude", "Claude Opus 5.6", 1_000_000, 1_000_000, 1_000_000, 0, 0), 24.2)
        self.assertAlmostEqual(D._cost("claude", "Claude Sonnet 5.6", 1_000_000, 1_000_000, 1_000_000, 0, 0), 12.1)
        self.assertEqual(P.price_of("Claude Opus 5.6" + P.FAST_SUFFIX), (8, 40, 10, 16, 0.40))
        self.assertEqual(P.price_of("Claude Opus 5.6" + P.US_SUFFIX), (4.4, 22, 5.5, 8.8, 0.22))

    def test_argon_names_prices_and_modality_exclusions(self):
        aliases = ["Gemini 4 Argon", "Google: Gemini 4 Argon", "gemini-4-argon",
                   "gemini-4-argon-preview", "gemini_4_argon", "google/gemini-4-argon",
                   "models/gemini-4-argon", "gemini-4-argon-preview-2026-09-30"]
        for name in aliases:
            with self.subTest(name=name):
                self.assertEqual(P._canonicalize(name), "Gemini 4 Argon")
                # $2 / $10 / $0.10 through 2026-11-30, $4 / $20 / $0.20 from 2026-12-01
                # (in effect on aistudio.google.com/docs/pricing, checked 2026-12-08)
                self.assertEqual(P.price_of(name, "2026-11-30"), (2, 10, 0, 0, 0.1))
                self.assertEqual(P.price_of(name, "2026-12-01"), (4, 20, 0, 0, 0.2))
                self.assertEqual(P.price_of(name), (4, 20, 0, 0, 0.2))
                self.assertEqual(P._normalize_cursor_model(name), "Gemini 4 Argon")
                self.assertEqual(P._normalize_hermes(name), "Gemini 4 Argon")
                self.assertEqual(P._normalize_opencode(name, "google"), "Gemini 4 Argon")
                self.assertEqual(P.normalize_copilot(name, ""), "Gemini 4 Argon")
        for suffix in ("live", "tts", "image", "audio", "embedding", "transcribe",
                       "translate", "robot", "omni"):
            with self.subTest(modality=suffix):
                name = "gemini-4-argon-" + suffix
                self.assertNotEqual(P._canonicalize(name), "Gemini 4 Argon")
                self.assertFalse(any(P.price_of(name)))
        args = ("Gemini 4 Argon", 1_000_000, 1_000_000, 1_000_000, 0, 0)
        self.assertAlmostEqual(D._cost("cursor", *args, date="2026-11-30"), 12.1)
        self.assertAlmostEqual(D._cost("cursor", *args, date="2026-12-01"), 24.2)
        self.assertEqual(D._cost("opencode", *args, logged_cost=7.5), 7.5)
        self.assertAlmostEqual(D._cost("openclaw", *args, logged_cost=99, date="2026-11-30"), 12.1)

    def test_carbon_names_prices_and_modality_exclusions(self):
        # Verified against aistudio.google.com/docs/pricing (2026-11-12): gemini-4-carbon is $2 / $10,
        # $0.10 cached through 2026-11-30 (then $4 / $20 / $0.20), like Argon. It priced at $0 before.
        aliases = ["Gemini 4 Carbon", "Google: Gemini 4 Carbon", "gemini-4-carbon",
                   "gemini-4-carbon-preview", "gemini_4_carbon", "google/gemini-4-carbon",
                   "models/gemini-4-carbon", "Gemini 4 Carbon (Preview)"]
        for name in aliases:
            with self.subTest(name=name):
                self.assertEqual(P._canonicalize(name), "Gemini 4 Carbon")
                self.assertEqual(P.price_of(name, "2026-11-12"), (2, 10, 0, 0, 0.1))
                self.assertEqual(P.price_of(name, "2026-12-01"), (4, 20, 0, 0, 0.2))
                self.assertEqual(P._normalize_cursor_model(name), "Gemini 4 Carbon")
                self.assertEqual(P._normalize_hermes(name), "Gemini 4 Carbon")
                self.assertEqual(P._normalize_opencode(name, "google"), "Gemini 4 Carbon")
                self.assertEqual(P.normalize_copilot(name, ""), "Gemini 4 Carbon")
        for suffix in ("live", "tts", "image", "audio", "embedding"):
            with self.subTest(modality=suffix):
                self.assertFalse(any(P.price_of("gemini-4-carbon-" + suffix)))
        self.assertEqual(P._canonicalize("gemini-4-argon"), "Gemini 4 Argon", "Argon unchanged")
        args = ("Gemini 4 Carbon", 1_000_000, 1_000_000, 1_000_000, 0, 0)
        self.assertAlmostEqual(D._cost("cursor", *args, date="2026-11-30"), 12.1)
        self.assertAlmostEqual(D._cost("cursor", *args), 24.2)

    def test_meta_muse_names_vendor_and_prices(self):
        # Verified against dev.meta.ai/docs/pricing-rate-limits (2026-12-08), Standard mode.
        # Before, every tool kept the raw id ("muse-ember-1.0"), filed it under "Other" and
        # priced Copilot or Cursor usage of it at $0.
        expected = {
            # free through 2026-12-15 by promotion, priced at its list rate (the owner's choice)
            "Muse Ember 1.1": (0.07, 0.35, 0, 0, 0.002),
            "Muse Ember 1.0": (0.10, 0.50, 0, 0, 0.004),
            "Muse Wonder 1.0": (4.0, 20.0, 0, 0, 0.20),
            "Muse Spark 1.3": (1.25, 4.25, 0, 0, 0.15),
            "Muse Spark 1.2": (1.25, 4.25, 0, 0, 0.15),
            "Muse Spark 1.1": (1.25, 4.25, 0, 0, 0.15),
            "Muse Spark 1.3 Contributor": (0.10, 0.20, 0, 0, 0.002),
            "Muse Spark 1.2 Contributor": (0.10, 0.20, 0, 0, 0.002),
        }
        for display, price in expected.items():
            raw = display.lower().replace(" ", "-")          # muse-spark-1.3-contributor
            for name in (display, raw, "meta/" + raw, "Meta: " + display, raw.replace("-", "_"),
                         display + " (Preview)"):
                with self.subTest(name=name):
                    self.assertEqual(P._canonicalize(name), display)
                    self.assertEqual(P._normalize_opencode(name, "meta"), display)
                    self.assertEqual(P.normalize_copilot(name, ""), display)
                    self.assertEqual(P._normalize_cursor_model(name), display)
                    self.assertEqual(P._normalize_hermes(name), display)
                    self.assertEqual(P.price_of(name, "2026-12-08"), price)
            self.assertIn(display, P.PRICING)
            self.assertEqual(P.vendor_of(display), "Meta")
            self.assertEqual(P.vendor_of(display.lower().replace(" ", "-")), "Meta", "a raw cached id")
        self.assertEqual(P.normalize_copilot("customendpoint/Meta/muse-ember-1.1", "Muse Ember 1.1 • 0x"),
                         "Muse Ember 1.1")
        # an unknown Muse name keeps its own spelling and no borrowed rate
        self.assertEqual(P._canonicalize("muse-spark-2-full"), "muse-spark-2-full")
        self.assertFalse(any(P.price_of("muse-spark-2-full")))
        for name in ("llama-4-scout-17b-16e-instruct", "meta-llama/Llama-4-Maverick"):
            self.assertEqual(P.vendor_of(P._normalize_opencode(name, "cloudflare")), "Meta")
        for name in ("GLM 5.3", "Kimi K2.7 Code", "Claude Opus 5.5", "GPT-6 Sol", "Gemini 4 Neon"):
            self.assertNotEqual(P.vendor_of(name), "Meta")
        spark = ("Muse Spark 1.3", 1_000_000, 1_000_000, 1_000_000, 0, 0)
        self.assertAlmostEqual(D._cost("copilot", *spark, date="2026-12-08"), 5.65)
        self.assertEqual(D._cost("opencode", *spark, logged_cost=0.42), 0.42, "OpenCode's own figure wins")
        ember = ("Muse Ember 1.1", 5_000_000, 100_000, 1_000_000, 0, 0)
        for day in ("2026-12-08", "2026-12-15", "2026-12-16"):   # the free promotion is not a price
            self.assertAlmostEqual(D._cost("copilot", *ember, date=day), 0.387)

    def test_hydrogen_names_prices_and_modality_exclusions(self):
        # Verified against aistudio.google.com/docs/pricing (2026-11-13): gemini-4-hydrogen is $1.50 /
        # $7.50, $0.075 cached, with no prompt-size tier or dated change. It priced at $0 before.
        aliases = ["Gemini 4 Hydrogen", "Google: Gemini 4 Hydrogen", "gemini-4-hydrogen",
                   "gemini-4-hydrogen-preview", "gemini_4_hydrogen", "google/gemini-4-hydrogen",
                   "models/gemini-4-hydrogen", "Gemini 4 Hydrogen (Preview)"]
        for name in aliases:
            with self.subTest(name=name):
                self.assertEqual(P._canonicalize(name), "Gemini 4 Hydrogen")
                self.assertEqual(P.price_of(name, "2026-11-13"), (1.5, 7.5, 0, 0, 0.075))
                self.assertEqual(P._normalize_cursor_model(name), "Gemini 4 Hydrogen")
                self.assertEqual(P._normalize_hermes(name), "Gemini 4 Hydrogen")
                self.assertEqual(P._normalize_opencode(name, "google"), "Gemini 4 Hydrogen")
                self.assertEqual(P.normalize_copilot(name, ""), "Gemini 4 Hydrogen")
        for suffix in ("live", "tts", "image", "audio", "embedding"):
            with self.subTest(modality=suffix):
                self.assertFalse(any(P.price_of("gemini-4-hydrogen-" + suffix)))
        self.assertEqual(P._canonicalize("gemini-4-carbon"), "Gemini 4 Carbon", "Carbon unchanged")
        args = ("Gemini 4 Hydrogen", 1_000_000, 1_000_000, 1_000_000, 0, 0)
        self.assertAlmostEqual(D._cost("cursor", *args), 9.075)

    def test_helium_names_and_standard_prices(self):
        aliases = ("Gemini Helium", "gemini-helium", "models/gemini-helium",
                   "Google: Gemini Helium (High)", "google/gemini-helium-xhigh",
                   "gemini_4_helium", "Gemini Helium Extra High")
        for name in aliases:
            with self.subTest(name=name):
                self.assertEqual(P._canonicalize(name), "Gemini Helium")
                self.assertEqual(P.price_of(name, "2026-12-19"), (1.50, 7.50, 0, 0, 0.075))
                self.assertEqual(P._normalize_cursor_model(name), "Gemini Helium")
                self.assertEqual(P._normalize_opencode(name, "google"), "Gemini Helium")
                self.assertEqual(P._normalize_hermes(name), "Gemini Helium")
                self.assertEqual(P.normalize_copilot(name, ""), "Gemini Helium")
        for name in ("gemini-helium-live", "gemini-helium-tts", "Gemini Helium (Image)",
                     "gemini-helium-audio", "gemini-helium-embedding"):
            with self.subTest(name=name):
                self.assertFalse(any(P.price_of(name)))
        self.assertAlmostEqual(D._cost("antigravity", "gemini-helium-xhigh",
                                       1_000_000, 1_000_000, 1_000_000, 0, 0), 9.075)

    def test_neon_names_prices_and_modality_exclusions(self):
        # Verified against aistudio.google.com/docs/pricing (2026-11-19): gemini-4-neon is $3 / $15,
        # $0.15 cached, with no prompt-size tier or dated change. It priced at $0 before.
        aliases = ["Gemini 4 Neon", "Google: Gemini 4 Neon", "gemini-4-neon",
                   "gemini-4-neon-preview", "gemini_4_neon", "google/gemini-4-neon",
                   "models/gemini-4-neon", "Gemini 4 Neon (Preview)"]
        for name in aliases:
            with self.subTest(name=name):
                self.assertEqual(P._canonicalize(name), "Gemini 4 Neon")
                self.assertEqual(P.price_of(name, "2026-11-19"), (3.0, 15.0, 0, 0, 0.15))
                self.assertEqual(P._normalize_cursor_model(name), "Gemini 4 Neon")
                self.assertEqual(P._normalize_hermes(name), "Gemini 4 Neon")
                self.assertEqual(P._normalize_opencode(name, "google"), "Gemini 4 Neon")
                self.assertEqual(P.normalize_copilot(name, ""), "Gemini 4 Neon")
        for suffix in ("live", "tts", "image", "audio", "embedding"):
            with self.subTest(modality=suffix):
                self.assertFalse(any(P.price_of("gemini-4-neon-" + suffix)))
        for other in ("carbon", "hydrogen"):
            self.assertEqual(P._canonicalize("gemini-4-" + other), "Gemini 4 " + other.title(), other + " unchanged")
        args = ("Gemini 4 Neon", 1_000_000, 1_000_000, 1_000_000, 0, 0)
        self.assertAlmostEqual(D._cost("cursor", *args), 18.15)

    def test_copilot_recorded_tokens_and_older_text_estimates(self):
        path = self.root / "chat.json"
        request = {"timestamp": 1790899200000, "modelId": "google/gemini-4-argon",
                   "message": {"text": "test"}, "promptTokens": 1_000_000,
                   "completionTokens": 100_000,
                   "result": {"details": "Gemini 4 Argon • 1x"}}
        path.write_text(json.dumps({"requests": [request]}), encoding="utf-8")
        agg = P.update_file(None, "copilot", str(path), "VS Code", {})
        row = next(iter(agg["records"].values()))
        self.assertEqual((row["in"], row["out"]), (1_000_000, 100_000))
        self.assertTrue(all(k.endswith("Gemini 4 Argon") for k in agg["records"]))
        request.pop("promptTokens")
        request.pop("completionTokens")
        estimated = P._blank_agg("copilot", "fixture")
        P._copilot_apply_request(estimated, request)
        self.assertEqual(next(iter(estimated["records"].values()))["in"], 1)
        D._state["files"] = {str(path): agg}
        note = D.build_payload()["pricing_note"]
        self.assertIn("uses recorded request token counts", note)
        self.assertNotIn("logs NO token counts", note)

    def test_cursor_and_hermes_detect_wal_only_changes(self):
        for source in ("cursor", "hermes"):
            with self.subTest(source=source):
                db = self.root / (source + ".db")
                con = sqlite3.connect(str(db))
                self.addCleanup(con.close)
                con.execute("PRAGMA journal_mode=WAL")
                con.execute("PRAGMA wal_autocheckpoint=0")
                if source == "cursor":
                    con.execute("CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value TEXT)")
                    con.execute("CREATE TABLE ItemTable (key TEXT PRIMARY KEY, value TEXT)")
                    con.execute("INSERT INTO cursorDiskKV VALUES (?,?)", ("composerData:session",
                        json.dumps({"composerId": "session", "createdAt": 1790899200000,
                                    "modelConfig": {"modelName": "gemini-4-argon"}})))

                    def append(i):
                        con.execute("INSERT INTO cursorDiskKV VALUES (?,?)",
                            ("bubbleId:session:" + str(i), json.dumps({"type": 2,
                             "createdAt": "2026-10-02T10:00:0%dZ" % i,
                             "tokenCount": {"inputTokens": 100, "outputTokens": 10}})))
                        con.commit()
                else:
                    con.execute("CREATE TABLE sessions (id TEXT, cwd TEXT, git_branch TEXT, "
                                "title TEXT, model TEXT, started_at INTEGER, ended_at INTEGER, "
                                "archived INTEGER, source TEXT)")
                    con.execute("CREATE TABLE session_model_usage (session_id TEXT, model TEXT, "
                                "input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER, "
                                "cache_write_tokens INTEGER, reasoning_tokens INTEGER, api_call_count INTEGER, "
                                "first_seen INTEGER, last_seen INTEGER)")
                    con.execute("CREATE TABLE messages (session_id TEXT, role TEXT, "
                                "timestamp INTEGER, tool_calls TEXT)")
                    con.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",
                        ("session", "/fixture", "main", "Test", "gemini-4-argon",
                         1790899200, 1790899200, 0, "cli"))
                    con.execute("INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?)",
                        ("session", "gemini-4-argon", 0, 0, 0, 0, 0, 0, 1790899200, 1790899200))

                    def append(i):
                        con.execute("UPDATE session_model_usage SET input_tokens=?, "
                                    "output_tokens=?, api_call_count=?", (i * 100, i * 10, i))
                        con.execute("INSERT INTO messages VALUES (?,?,?,?)",
                                    ("session", "assistant", 1790899200 + i, None))
                        con.commit()
                append(1)
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                first = P.update_file(None, source, str(db), source, {})
                main_stat = (db.stat().st_size, db.stat().st_mtime_ns)
                append(2)
                self.assertEqual(main_stat, (db.stat().st_size, db.stat().st_mtime_ns))
                second = P.update_file(first, source, str(db), source, {})
                self.assertIsNot(second, first)
                self.assertEqual((second["totals"]["in"], second["totals"]["asst"]), (200, 2))
                self.assertEqual(second["size"], db.stat().st_size + Path(str(db) + "-wal").stat().st_size)
                self.assertIs(P.update_file(second, source, str(db), source, {}), second)
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                third = P.update_file(second, source, str(db), source, {})
                self.assertEqual(third["totals"], second["totals"])

    def test_failed_full_reparses_keep_previous_history_and_retry(self):
        chat = self.root / "chat.json"
        chat.write_text("{}", encoding="utf-8")
        legacy = self.root / "session"
        legacy.mkdir()
        agent = self.root / "agent"
        agent.mkdir()
        cases = [("copilot", chat, "parse_copilot"), ("opencode", legacy, "parse_opencode"),
                 ("openclaw", agent, "parse_openclaw")]
        for source, func in (("cursor", "parse_cursor"), ("hermes", "parse_hermes"),
                             ("opencode", "parse_opencode_db")):
            path = self.root / (source + ".db")
            path.write_text("placeholder", encoding="utf-8")
            cases.append((source, path, func))
        for source, path, func in cases:
            with self.subTest(source=source, parser=func):
                previous = self.aggregate(source)
                D._state["files"] = {str(path): previous}
                stderr = io.StringIO()
                with patch.object(P, "discover", return_value=[(source, str(path), None)]), \
                     patch.object(P, func, side_effect=TypeError("regression sentinel")), \
                     contextlib.redirect_stderr(stderr):
                    for _ in range(2):
                        D.refresh(verbose=False)
                        self.assertIs(D._state["files"][str(path)], previous)
                self.assertEqual(stderr.getvalue().count("TypeError: regression sentinel"), 2)
                self.assertIn("[parse:%s] %s" % (source, path), stderr.getvalue())

    def test_corrupt_sqlite_reports_error_and_preserves_history(self):
        for source in ("cursor", "hermes", "opencode"):
            with self.subTest(source=source):
                path = self.root / (source + ".db")
                path.write_text("not a database", encoding="utf-8")
                previous = self.aggregate(source)
                D._state["files"] = {str(path): previous}
                stderr = io.StringIO()
                opened = []
                original_open = P._open_ro_sqlite

                def capture_open(db_path):
                    con = original_open(db_path)
                    opened.append(con)
                    return con

                with patch.object(P, "discover", return_value=[(source, str(path), None)]), \
                     patch.object(P, "_open_ro_sqlite", side_effect=capture_open), \
                     contextlib.redirect_stderr(stderr):
                    D.refresh(verbose=False)
                self.assertIs(D._state["files"][str(path)], previous)
                self.assertIn("DatabaseError", stderr.getvalue())
                self.assertEqual(len(opened), 1)
                with self.assertRaises(sqlite3.ProgrammingError):
                    opened[0].execute("SELECT 1")

    def test_cache_migration_retains_archived_ledger(self):
        archived = self.aggregate()
        archived["archived"] = True
        Path(D.CACHE_PATH).write_text(json.dumps({"version": 52,
            "files": {"gone.json": archived, "live.json": self.aggregate("codex")}}), encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            D.load_cache()
        self.assertEqual(D._state["files"], {"gone.json": archived})

    def test_conversation_deduplication_is_per_device_and_cross_platform(self):
        uid = "11111111-1111-1111-1111-111111111111"
        for source, name in (("copilot", uid + ".json"), ("codex", "rollout-" + uid + ".jsonl")):
            with self.subTest(source=source):
                local, peer = self.aggregate(source), self.aggregate(source, "remote-test")
                for sep in ("/", "\\"):
                    path = sep.join(("root", "sessions", name))
                    archive = sep.join(("root", "archived_sessions", name))
                    self.assertEqual(len(D._one_per_conversation([(path, local),
                        (archive, copy.deepcopy(local))])), 1)
                    self.assertEqual(len(D._one_per_conversation([(path, local),
                        ("peer:remote-test:" + archive, peer)])), 2)
                fuller = copy.deepcopy(local)
                next(iter(fuller["records"].values()))["cc"] = 500
                self.assertIs(D._one_per_conversation([("/sessions/" + name, local),
                    ("/archive/" + name, fuller)])[0], fuller)

    def test_payload_and_refresh_do_not_mutate_records_concurrently(self):
        agg = self.aggregate()
        D._state["files"] = {"fixture": agg}
        ready, done = threading.Event(), threading.Event()

        def grow():
            if ready.wait(2):
                with D._refresh_lock:
                    P._rec(agg, "2026-10-02", "second model")
                done.set()

        worker = threading.Thread(target=grow, daemon=True)
        worker.start()
        original_cost = D._cost

        def interleave(*args, **kwargs):
            if not ready.is_set():
                ready.set()
                self.assertFalse(done.wait(0.05), "refresh mutated the payload's records")
            return original_cost(*args, **kwargs)

        try:
            with patch.object(D, "_cost", side_effect=interleave):
                self.assertEqual(len(D.build_payload()["records"]), 1)
        finally:
            ready.set()
            worker.join(timeout=2)
        self.assertTrue(done.is_set())
        self.assertEqual(len(D.build_payload()["records"]), 2)

    def test_cache_rebuild_completes_and_disappearing_files_are_skipped(self):
        D._state["files"] = {"old": self.aggregate()}
        Path(D.CACHE_PATH).write_text("{}", encoding="utf-8")
        with patch.object(P, "discover", return_value=[]):
            result = D.cache_action("rebuild")
        self.assertEqual((result["dropped"], result["files"]), (1, 0))
        self.assertFalse(Path(D.CACHE_PATH).exists())
        with patch.object(P, "discover", return_value=[("codex", str(self.root / "gone.jsonl"), None)]):
            D.refresh(verbose=False)
        self.assertEqual(D._state["files"], {})


if __name__ == "__main__":
    unittest.main()
