"""Unit tests for kairo_verify_gate: every verdict path, parsing, budgets, proposers.

The small machines below are TEST-SIDE truth. The gate only ever receives them
through CallableSystem (alphabet + run), never their tables.

Run: py -3.12 -m unittest tests_kairo_verify_gate -v
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest

from kairo_r11.model import Model
from kairo_verify_gate import (ABSTAIN, PARSE_ERROR, REFUTED, VERIFIED, CallableSystem,
                               NullProposer, OpenAICompatibleProposer, ParseError,
                               ScriptedProposer, Verifier, VerifierConfig, VerifierGate,
                               parse_proposal)
from kairo_verify_gate.claims import EquivalenceClaim, OutputClaim
from kairo_verify_gate.proposers import ProposalRequest, model_status, read_key_file


# ---------------------------------------------------------------------------
# Test-side machines (truth lives only here) and a helper that wraps them.
# ---------------------------------------------------------------------------
DELAYED = {  # a,a,a then 'y' forever; b resets to start emitting 'r'
    0: {"a": (1, "x"), "b": (0, "r")},
    1: {"a": (2, "x"), "b": (0, "r")},
    2: {"a": (3, "x"), "b": (0, "r")},
    3: {"a": (3, "y"), "b": (0, "r")},
}

# A "combination lock": only the exact 6-step code a,b,b,a,b,a opens it ('z').
LOCK_CODE = ("a", "b", "b", "a", "b", "a")


def _table_system(name, table, alphabet=("a", "b"), counter=None):
    def run(word):
        if counter is not None:
            counter["runs"] += 1
        state, out = 0, []
        for symbol in word:
            state, value = table[state][symbol]
            out.append(value)
        return tuple(out)
    return CallableSystem(name, alphabet, run)


def _lock_system():
    def run(word):
        progress, out = 0, []
        for symbol in word:
            if progress == len(LOCK_CODE):
                out.append("open")
                continue
            if symbol == LOCK_CODE[progress]:
                progress += 1
                out.append("z" if progress == len(LOCK_CODE) else "k")
            else:
                progress = 1 if symbol == LOCK_CODE[0] else 0
                out.append("k")
        return tuple(out)
    return CallableSystem("lock", ("a", "b"), run)


def _claims(*items):
    return json.dumps({"claims": list(items)})


def _verifier(system=None, **config):
    return Verifier(system or _table_system("delayed", DELAYED), VerifierConfig(**config))


# ---------------------------------------------------------------------------
# Strict parsing: malformed proposer output is visible, never coerced.
# ---------------------------------------------------------------------------
class ParsingTests(unittest.TestCase):
    def test_all_four_kinds_parse(self):
        items = parse_proposal(_claims(
            {"kind": "output_for_inputs", "inputs": ["a"], "outputs": ["x"]},
            {"kind": "equivalent_sequences", "left": [], "right": ["b"]},
            {"kind": "output_reachable", "output": "y", "witness": ["a", "a", "a", "a"]},
            {"kind": "never_follows", "input": "b", "output": "y", "position": "same_step"}), ("a", "b"))
        self.assertEqual([type(i).__name__ for i in items],
                         ["OutputClaim", "EquivalenceClaim", "ReachabilityClaim", "NeverFollowsClaim"])

    def test_single_json_fence_is_accepted(self):
        text = "```json\n" + _claims({"kind": "output_reachable", "output": "y"}) + "\n```"
        self.assertEqual(type(parse_proposal(text, ("a", "b"))[0]).__name__, "ReachabilityClaim")

    def test_whole_proposal_errors(self):
        for text in (None, "", "   ", "the output is x", "Sure! " + _claims(), "[1,2]",
                     json.dumps({"claims": []}), json.dumps({"claims": {}}),
                     json.dumps({"claims": [], "note": 1}),
                     json.dumps({"claims": [{"kind": "output_reachable", "output": "y"}] * 33})):
            items = parse_proposal(text, ("a", "b"))
            self.assertEqual(len(items), 1, text)
            self.assertIsInstance(items[0], ParseError)
            self.assertIsNone(items[0].index)

    def test_duplicate_json_object_keys_are_rejected_at_every_depth(self):
        duplicate_proposals = (
            '{"claims":[],"claims":[{"kind":"output_reachable","output":"y"}]}',
            '{"claims":[{"kind":"output_reachable","output":"y","output":"z"}]}',
            '{"claims":[{"kind":"output_reachable","output":"y","out\\u0070ut":"z"}]}',
        )
        for text in duplicate_proposals:
            with self.subTest(text=text):
                result = parse_proposal(text, ("a", "b"))
                self.assertEqual(len(result), 1)
                self.assertIsInstance(result[0], ParseError)
                self.assertIsNone(result[0].index)
                self.assertIn("duplicate JSON object key", result[0].reason)

    def test_repeated_text_in_values_is_not_a_duplicate_key(self):
        text = '{"claims":[{"kind":"output_reachable","output":"output output"}]}'
        result = parse_proposal(text, ("a", "b"))
        self.assertEqual(len(result), 1)
        self.assertNotIsInstance(result[0], ParseError)
        self.assertEqual(result[0].output, "output output")

    def test_item_errors_are_per_item_and_not_coerced(self):
        bad = [
            {"kind": "output_for_inputs", "inputs": ["a"], "outputs": ["x", "y"]},   # length mismatch
            {"kind": "output_for_inputs", "inputs": ["q"], "outputs": ["x"]},        # outside alphabet
            {"kind": "output_for_inputs", "inputs": "a", "outputs": ["x"]},          # string not list
            {"kind": "output_for_inputs", "inputs": [], "outputs": []},              # empty
            {"kind": "output_for_inputs", "inputs": [1], "outputs": ["x"]},          # non-string
            {"kind": "equivalent_sequences", "left": ["a"]},                         # missing key
            {"kind": "never_follows", "input": "b", "output": "y", "position": "after"},
            {"kind": "never_follows", "input": "b", "output": "y"},                  # position required
            {"kind": "output_reachable", "output": "y", "confidence": 0.9},          # extra key
            {"kind": "frobnicate"},
            "output x",
        ]
        good = {"kind": "output_reachable", "output": "y"}
        items = parse_proposal(_claims(*bad, good), ("a", "b"))
        self.assertEqual(len(items), len(bad) + 1)
        for index, item in enumerate(items[:-1]):
            self.assertIsInstance(item, ParseError, bad[index])
            self.assertEqual(item.index, index)
        self.assertNotIsInstance(items[-1], ParseError)


# ---------------------------------------------------------------------------
# Verdict paths per claim kind.
# ---------------------------------------------------------------------------
class VerdictTests(unittest.TestCase):
    def check(self, verifier, claim):
        item = parse_proposal(_claims(claim), verifier.executor.alphabet)[0]
        return verifier.check(item, 0)

    def test_output_verified_by_fresh_execution(self):
        v = _verifier()
        verdict = self.check(v, {"kind": "output_for_inputs", "inputs": ["a", "a", "a", "a"],
                                 "outputs": ["x", "x", "x", "y"]})
        self.assertEqual((verdict.verdict, verdict.basis), (VERIFIED, "fresh_execution"))
        self.assertEqual(verdict.budget["confirmation_queries_spent_by_this_claim"], 2)
        self.assertEqual(verdict.budget["learning_queries_spent_by_this_claim"], 0)

    def test_output_refuted_with_confirmed_counterexample(self):
        v = _verifier()
        verdict = self.check(v, {"kind": "output_for_inputs", "inputs": ["a", "a", "a"],
                                 "outputs": ["x", "x", "y"]})  # subtly wrong: y comes one step later
        self.assertEqual(verdict.verdict, REFUTED)
        self.assertEqual(verdict.counterexample["observed_outputs"], ["x", "x", "x"])
        self.assertEqual(verdict.counterexample["first_mismatch_step"], 2)
        self.assertEqual(verdict.counterexample["fresh_executions"], 2)

    def test_equivalence_verified_is_model_conditional(self):
        v = _verifier()
        verdict = self.check(v, {"kind": "equivalent_sequences", "left": ["a", "a", "a"],
                                 "right": ["a", "a", "a", "a", "a"]})
        self.assertEqual((verdict.verdict, verdict.basis), (VERIFIED, "model_conditional"))
        self.assertIn("not a proof", verdict.reason)
        self.assertEqual(verdict.evidence["learned_states"], 4)

    def test_equivalence_subtly_wrong_is_refuted_by_fresh_continuation(self):
        v = _verifier()
        verdict = self.check(v, {"kind": "equivalent_sequences", "left": ["a", "a"],
                                 "right": ["a", "a", "a"]})
        self.assertEqual(verdict.verdict, REFUTED)
        cex = verdict.counterexample
        self.assertNotEqual(cex["left_continuation_outputs"], cex["right_continuation_outputs"])
        # Re-check the counterexample against test-side truth: it must be genuine.
        run = _table_system("t", DELAYED).run
        self.assertEqual(list(run(tuple(cex["left_inputs"]))[2:]), cex["left_continuation_outputs"])
        self.assertEqual(list(run(tuple(cex["right_inputs"]))[3:]), cex["right_continuation_outputs"])

    def test_equivalence_identity(self):
        verdict = self.check(_verifier(), {"kind": "equivalent_sequences", "left": ["b"], "right": ["b"]})
        self.assertEqual((verdict.verdict, verdict.basis), (VERIFIED, "identity"))

    def test_reachable_with_proposer_witness(self):
        verdict = self.check(_verifier(), {"kind": "output_reachable", "output": "y",
                                           "witness": ["a", "a", "a", "a"]})
        self.assertEqual((verdict.verdict, verdict.basis), (VERIFIED, "fresh_execution"))
        self.assertEqual(verdict.evidence["witness_source"], "proposer")

    def test_reachable_with_wrong_witness_found_by_kairo(self):
        verdict = self.check(_verifier(), {"kind": "output_reachable", "output": "y", "witness": ["a", "b"]})
        self.assertEqual(verdict.verdict, VERIFIED)
        self.assertEqual(verdict.evidence["witness_source"], "kairo_learned_model")
        self.assertIn("proposer_witness_failed", verdict.evidence)

    def test_unreachable_output_abstains_never_refutes(self):
        verdict = self.check(_verifier(), {"kind": "output_reachable", "output": "zzz"})
        self.assertEqual(verdict.verdict, ABSTAIN)
        self.assertEqual(verdict.evidence["model_conditional_assessment"], "claim appears false")

    def test_never_follows_true_and_false(self):
        v = _verifier()
        true = self.check(v, {"kind": "never_follows", "input": "b", "output": "y", "position": "same_step"})
        self.assertEqual((true.verdict, true.basis), (VERIFIED, "model_conditional"))
        false = self.check(v, {"kind": "never_follows", "input": "a", "output": "y", "position": "next_step"})
        self.assertEqual(false.verdict, REFUTED)
        self.assertEqual(false.counterexample["observed_outputs"][false.counterexample["violating_step"]], "y")
        # The second universal claim reused the already-learned model.
        self.assertEqual(false.budget["learning_queries_spent_by_this_claim"], 0)

    def test_dt_learner_variant(self):
        v = _verifier(learner="dt")
        verdict = self.check(v, {"kind": "equivalent_sequences", "left": [], "right": ["b"]})
        self.assertEqual((verdict.verdict, verdict.basis), (VERIFIED, "model_conditional"))
        self.assertEqual(verdict.evidence["learner"], "kairo_r97.discrimination_tree")


# ---------------------------------------------------------------------------
# Budgets, counterexample confirmation, nondeterminism, honest limits.
# ---------------------------------------------------------------------------
class BoundaryTests(unittest.TestCase):
    def test_learning_budget_exhaustion_abstains(self):
        v = _verifier(learning_query_budget=3)
        item = parse_proposal(_claims({"kind": "never_follows", "input": "b", "output": "y",
                                       "position": "same_step"}), ("a", "b"))[0]
        verdict = v.check(item, 0)
        self.assertEqual(verdict.verdict, ABSTAIN)
        self.assertIn("budget", verdict.reason)
        self.assertLessEqual(verdict.budget["cumulative"]["learning"]["queries"], 3)

    def test_confirmation_budget_exhaustion_abstains(self):
        v = _verifier(confirmation_query_budget=1)
        verdict = v.check(OutputClaim(("a",), ("x",)), 0)
        self.assertEqual(verdict.verdict, ABSTAIN)
        self.assertIn("confirmation query budget", verdict.reason)

    def test_unconfirmed_model_counterexample_is_not_a_refutation(self):
        # Inject a deliberately wrong learned model: it claims b leads somewhere different.
        v = _verifier()
        wrong = Model(("a", "b"), (((1, "x"), (0, "r")), ((1, "x"), (1, "WRONG"))))
        v._learned = {"model": wrong, "converged": True, "status": "injected", "learner": "test",
                      "states": 2, "conformance": "none",
                      "learning_usage_after": {"queries": 0, "symbols": 0}}
        verdict = v.check(EquivalenceClaim(("b",), ("a", "b")), 0)
        self.assertEqual(verdict.verdict, ABSTAIN)
        self.assertIn("did not confirm", verdict.reason)

    def test_nondeterministic_system_abstains(self):
        state = {"n": 0}

        def flaky(word):
            state["n"] += 1
            return tuple("x" if state["n"] % 2 else "y" for _ in word)
        v = Verifier(CallableSystem("flaky", ("a",), flaky))
        verdict = v.check(OutputClaim(("a",), ("x",)), 0)
        self.assertEqual(verdict.verdict, ABSTAIN)
        self.assertIn("non-deterministic", verdict.reason)

    def test_hidden_lock_shows_model_conditional_limit(self):
        # Honest-limit test: with small conformance settings the learner misses the
        # 6-step lock, so a FALSE universal claim is accepted -- but only ever with
        # basis model_conditional, never as fresh-execution proof.
        v = Verifier(_lock_system(), VerifierConfig(middle_depth=1, max_middle_depth=1,
                                                    random_probes=0, random_max_length=1))
        claim = parse_proposal(_claims({"kind": "never_follows", "input": "a", "output": "z",
                                        "position": "same_step"}), ("a", "b"))[0]
        verdict = v.check(claim, 0)
        self.assertEqual(_lock_system().run(LOCK_CODE)[-1], "z")   # truth: the claim is false
        self.assertEqual(verdict.verdict, VERIFIED)
        self.assertEqual(verdict.basis, "model_conditional")
        # A wider conformance search finds the lock and refutes the same claim.
        wide = Verifier(_lock_system(), VerifierConfig(random_probes=2000, random_max_length=16))
        self.assertEqual(wide.check(claim, 0).verdict, REFUTED)


# ---------------------------------------------------------------------------
# Gate behaviour: answers contain only VERIFIED content; advisory is labeled.
# ---------------------------------------------------------------------------
class GateTests(unittest.TestCase):
    def test_null_proposer_abstains_without_inventing(self):
        gate = VerifierGate(_table_system("delayed", DELAYED), NullProposer())
        result = gate.ask("what does a do?")
        self.assertEqual((result.status, result.answer), ("no_proposal", []))
        self.assertIn("does not invent", result.abstain_reason)

    def test_direct_claims_in_no_model_mode(self):
        gate = VerifierGate(_table_system("delayed", DELAYED))
        result = gate.check_claims(_claims({"kind": "output_for_inputs", "inputs": ["b"], "outputs": ["r"]}))
        self.assertEqual(result.status, "answered")
        self.assertEqual(result.counts[VERIFIED], 1)

    def test_only_verified_content_is_answered(self):
        raw = _claims(
            {"kind": "output_for_inputs", "inputs": ["a"], "outputs": ["x"]},
            {"kind": "output_for_inputs", "inputs": ["a"], "outputs": ["y"]},
            {"kind": "equivalent_sequences", "left": [], "right": ["a"]},
            {"kind": "never_follows", "input": "b", "output": "r", "position": "same_step"},
            {"kind": "bogus"})
        proposer = ScriptedProposer({"q": raw}, proposer_id="script-1")
        gate = VerifierGate(_table_system("delayed", DELAYED), proposer)
        result = gate.ask("q")
        self.assertEqual(result.counts[VERIFIED], 1)
        self.assertEqual(result.counts[REFUTED], 3)
        self.assertEqual(result.counts[PARSE_ERROR], 1)
        self.assertEqual(len(result.answer), 1)
        self.assertEqual(result.answer[0]["claim"]["outputs"], ["x"])
        self.assertEqual(result.advisory["raw_text"], raw)
        self.assertTrue(result.advisory["label"].startswith("advisory-unverified"))
        self.assertEqual(result.advisory["proposer_id"], "script-1")
        # The proposer saw only public context.
        seen = proposer.requests[0]
        self.assertEqual(set(vars(seen)), {"question", "system_name", "alphabet", "observations"})

    def test_all_refuted_means_abstained(self):
        gate = VerifierGate(_table_system("delayed", DELAYED), ScriptedProposer(
            {"q": _claims({"kind": "output_for_inputs", "inputs": ["b"], "outputs": ["x"]})}))
        result = gate.ask("q")
        self.assertEqual((result.status, result.answer), ("abstained", []))

    def test_malformed_proposal_is_visible(self):
        gate = VerifierGate(_table_system("delayed", DELAYED), ScriptedProposer({"q": "I think a gives x."}))
        result = gate.ask("q")
        self.assertEqual(result.status, "abstained")
        self.assertEqual(result.counts[PARSE_ERROR], 1)
        self.assertEqual(result.verdicts[0]["verdict"], PARSE_ERROR)

    def test_raising_proposer_does_not_break_kairo(self):
        def boom(request):
            raise RuntimeError("model crashed")
        result = VerifierGate(_table_system("delayed", DELAYED), ScriptedProposer(boom)).ask("q")
        self.assertEqual(result.status, "no_proposal")
        self.assertIn("RuntimeError", result.abstain_reason)


# ---------------------------------------------------------------------------
# OpenAI-compatible proposer against a throwaway loopback fake server.
# ---------------------------------------------------------------------------
class _FakeHandler(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        self._reply({"data": [{"id": "m1", "status": {"value": "loaded"}}, {"id": "m2", "status": "unloaded"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _FakeHandler.seen.append({"auth": self.headers.get("Authorization"), "body": body})
        self._reply({"model": body["model"], "choices": [{"finish_reason": "stop", "message": {
            "content": _claims({"kind": "output_for_inputs", "inputs": ["a"], "outputs": ["x"]})}}]})

    def _reply(self, payload):
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class OpenAIProposerTests(unittest.TestCase):
    def test_key_file_comments_and_request_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            key_file = Path(tmp) / "key.txt"
            key_file.write_text("# comment line\n\nsecret-test-key\n", encoding="utf-8")
            self.assertEqual(read_key_file(key_file), "secret-test-key")
            self.assertIsNone(read_key_file(Path(tmp) / "missing.txt"))
            server = HTTPServer(("127.0.0.1", 0), _FakeHandler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                proposer = OpenAICompatibleProposer(
                    "m1", f"http://127.0.0.1:{server.server_port}/v1", key_file=key_file)
                self.assertEqual([model_status(m) for m in proposer.list_models()], ["loaded", "unloaded"])
                gate = VerifierGate(_table_system("delayed", DELAYED), proposer)
                result = gate.ask("what does a do first?")
            finally:
                server.shutdown()
                server.server_close()
        self.assertEqual(result.counts[VERIFIED], 1)
        self.assertEqual(_FakeHandler.seen[-1]["auth"], "Bearer secret-test-key")
        self.assertNotIn("secret-test-key", json.dumps(result.to_dict()))
        self.assertNotIn("secret-test-key", repr(proposer.__dict__))

    def test_unreachable_endpoint_reports_without_secrets(self):
        proposer = OpenAICompatibleProposer("m", "http://127.0.0.1:9/v1", key_file="nope", timeout=2)
        proposal = proposer.propose(ProposalRequest("q", "s", ("a",)))
        self.assertIsNone(proposal.raw_text)
        self.assertIn("unreachable", proposal.error)


if __name__ == "__main__":
    unittest.main()
