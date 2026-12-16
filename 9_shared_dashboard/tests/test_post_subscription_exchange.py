from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

WORKER = Path(__file__).resolve().parents[1] / "analysis-worker"
sys.path.insert(0, str(WORKER))
from post_subscription_exchange import prepare_post_exchange


def item():
    return dict(pid="private-product", rid="private-review", text_hash="1"*64, analysis_hash="2"*64,
                checkpoint_id="3"*64, spans=[[0, 7], [8, 20]],
                payload={"units": [{"id": 1, "text": "택배가 늦었어요"}, {"id": 2, "text": "상자도 터졌어요"}]},
                model_units=[{"id": 1, "aspects": {}}, {"id": 2, "aspects": {"quality": "NEG"}}])


def reply(packet, *, aspect="packaging", unit=2, decision="rejected", cause="wrong_aspect"):
    return dict(schema=packet["schema"], batch_id=packet["batch_id"], reviews=[dict(
        alias=packet["reviews"][0]["alias"],
        events=[dict(aspect=aspect, unit=unit, context=[], scope="own", polarity="negative")],
        verdicts=[dict(aspect="quality", unit=2, context=[], decision=decision, cause=cause)],
    )])


class PostSubscriptionTest(unittest.TestCase):
    def test_masked_request_and_verified_difference_report(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            path = Path(directory)
            request, response = path / "claude-input.json", path / "claude-output.json"
            report = path / "post-review-report.json"
            review = item()
            self.assertTrue(prepare_post_exchange(path, [review]))
            payload = request.read_text(encoding="utf-8")
            for value in ("private-product", "private-review", "3"*64, "model_units"):
                self.assertNotIn(value, payload)
            packet = json.loads(payload)
            self.assertEqual(packet["schema"], 3)
            self.assertEqual(packet["reviews"][0]["candidates"], [{"aspect":"quality","units":[2]}])
            response.write_text(json.dumps(reply(packet, unit=3)), encoding="utf-8")
            self.assertTrue(prepare_post_exchange(path, [review]))
            self.assertFalse(report.exists())
            response.write_text(json.dumps(reply(packet, aspect="not_an_aspect")), encoding="utf-8")
            self.assertTrue(prepare_post_exchange(path, [review]))
            response.write_text(json.dumps(reply(packet) | {"batch_id": "0"*32}), encoding="utf-8")
            self.assertTrue(prepare_post_exchange(path, [review]))
            response.write_text(json.dumps(reply(packet)), encoding="utf-8")
            self.assertFalse(prepare_post_exchange(path, [review]))
            result = json.loads(report.read_text(encoding="utf-8"))["reviews"][0]
            self.assertEqual(result["claude_only"], ["packaging"])
            self.assertEqual(result["model_only"], ["quality"])
            self.assertEqual(result["claude_evidence"][0]["span"], [8, 20])
            self.assertEqual(result["verdicts"][0], dict(aspect="quality", decision="rejected", cause="wrong_aspect",
                                                        unit=2, context=[], span=[8, 20]))
            self.assertEqual(review["model_units"][1]["aspects"], {"quality": "NEG"})
            self.assertFalse(prepare_post_exchange(path, [review]))

    def test_true_multiple_issues_and_rejected_generic_have_separate_evidence(self):
        review = item()
        review["model_units"] = [dict(id=1, aspects={"delivery":"NEG", "overall_satisfaction":"NEG"}),
                                 dict(id=2, aspects={"packaging":"NEG"})]
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            path = Path(directory)
            self.assertTrue(prepare_post_exchange(path, [review]))
            packet = json.loads((path/"claude-input.json").read_text(encoding="utf-8"))
            events = [dict(unit=i, context=[], aspect=aspect, scope="own", polarity="negative")
                      for i, aspect in [(1,"delivery"), (2,"packaging")]]
            verdicts = [dict(unit=e["unit"], context=[], aspect=e["aspect"], decision="supported", cause="current_issue")
                        for e in events]
            verdicts.append(dict(unit=1, context=[2], aspect="overall_satisfaction",
                                 decision="rejected", cause="nonspecific_duplicate"))
            def answer(selected):
                message = dict(schema=3, batch_id=packet["batch_id"],
                               reviews=[dict(alias="R001", events=selected, verdicts=verdicts)])
                (path/"claude-output.json").write_text(json.dumps(message))
                return prepare_post_exchange(path, [review])

            self.assertTrue(answer(events + [events[0] | {"aspect":"overall_satisfaction"}]))
            self.assertFalse(answer(events))
            report = json.loads((path/"post-review-report.json").read_text(encoding="utf-8"))["reviews"][0]
            self.assertEqual(report["model_only"], ["overall_satisfaction"])
            self.assertEqual([e["aspect"] for e in report["claude_evidence"]], ["delivery", "packaging"])

    def test_empty_candidates_can_recover_a_real_missed_complaint_or_confirm_none(self):
        review = item() | {"model_units":[dict(id=1, aspects={}), dict(id=2, aspects={"taste":"POS"})]}
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            path=Path(directory)
            self.assertTrue(prepare_post_exchange(path,[review]))
            packet=json.loads((path/"claude-input.json").read_text(encoding="utf-8"))
            self.assertEqual(packet["reviews"][0]["candidates"],[])
            data=reply(packet)
            data["reviews"][0]["verdicts"]=[]
            (path/"claude-output.json").write_text(json.dumps(data))
            self.assertFalse(prepare_post_exchange(path,[review]))
            report=json.loads((path/"post-review-report.json").read_text(encoding="utf-8"))["reviews"][0]
            self.assertEqual(report["claude_only"], ["packaging"])
            self.assertEqual(report["verdicts"], [])

    def test_upgrade_reissues_old_event_only_packet_and_ignores_old_cached_conclusion(self):
        review = item()
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            path = Path(directory)
            self.assertTrue(prepare_post_exchange(path, [review]))
            old_key = "a" * 64
            db = path / ".state" / "exchange.sqlite3"
            with closing(sqlite3.connect(db)) as conn, conn:
                old = json.loads(conn.execute("SELECT manifest FROM pending WHERE id=1").fetchone()[0])
                old["request"].update(schema=2, batch_id="0" * 32)
                del old["request"]["reviews"][0]["candidates"]
                old["bindings"]["R001"]["key"] = old_key
                conn.execute("UPDATE pending SET manifest=? WHERE id=1", (json.dumps(old),))
                conn.execute("INSERT INTO accepted VALUES (?, ?)", (old_key, json.dumps({"schema":2,"events":[]})))
            stale = dict(schema=2, batch_id=old["request"]["batch_id"], reviews=[dict(alias="R001", events=[])])
            (path/"claude-output.json").write_text(json.dumps(stale))
            self.assertTrue(prepare_post_exchange(path, [review]))
            packet = json.loads((path/"claude-input.json").read_text(encoding="utf-8"))
            self.assertEqual(packet["schema"], 3)
            self.assertNotEqual(packet["batch_id"], stale["batch_id"])
            self.assertFalse((path/"post-review-report.json").exists())

    def test_omitted_uncited_inconsistent_or_duplicate_verdicts_never_clear_reasons(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            path=Path(directory)
            request, response=path/"claude-input.json", path/"claude-output.json"
            self.assertTrue(prepare_post_exchange(path,[item()]))
            packet=json.loads(request.read_text(encoding="utf-8"))
            valid=reply(packet)["reviews"][0]
            verdict=valid["verdicts"][0]
            invalid=[[], [verdict,verdict], [dict(verdict, unit=0)], [dict(verdict, context=[2])],
                     [dict(verdict,aspect="taste")], [dict(verdict,cause="guess")],
                     [dict(verdict,decision="supported",cause="current_issue")],
                     [dict(verdict,decision="uncertain")], [dict(verdict,decision="rejected",cause="ambiguous")]]
            for verdicts in invalid:
                response.write_text(json.dumps(reply(packet) | {"reviews":[valid | {"verdicts":verdicts}]}))
                self.assertTrue(prepare_post_exchange(path,[item()]), verdicts)
            for answers in [reply(packet,aspect="quality"), reply(packet,aspect="quality",decision="uncertain",cause="ambiguous")]:
                response.write_text(json.dumps(answers))
                self.assertTrue(prepare_post_exchange(path,[item()]))
            response.write_text(json.dumps(reply(packet, decision="uncertain", cause="ambiguous")))
            self.assertFalse(prepare_post_exchange(path,[item()]))
            result=json.loads((path/"post-review-report.json").read_text(encoding="utf-8"))
            self.assertEqual(result['reviews'][0]['verdicts'][0]['decision'],'uncertain')
            self.assertEqual(result['reviews'][0]['model_only'], [])

    def test_all_batches_are_bound_to_source_and_active_model_and_empty_scope_replaces_old_report(self):
        with tempfile.TemporaryDirectory(dir=WORKER.parent) as directory:
            path=Path(directory)
            items=[item() | {"rid":str(i)} for i in range(3)]
            for i in range(3):
                self.assertTrue(prepare_post_exchange(path,items,max_reviews=1))
                packet=json.loads((path/"claude-input.json").read_text(encoding="utf-8"))
                (path/"claude-output.json").write_text(json.dumps(reply(packet,aspect="quality",decision="supported",cause="current_issue")))
            self.assertFalse(prepare_post_exchange(path,items,max_reviews=1))
            result=json.loads((path/"post-review-report.json").read_text(encoding="utf-8"))
            self.assertEqual({r['review_id'] for r in result['reviews']},{'0','1','2'})
            self.assertTrue(prepare_post_exchange(path,[items[0] | {"checkpoint_id":"4"*64}]))
            self.assertFalse(prepare_post_exchange(path,[]))
            self.assertEqual(json.loads((path/"post-review-report.json").read_text(encoding="utf-8"))['reviews'],[])


if __name__ == "__main__":
    unittest.main()
