import unittest
from collections import Counter

from corpus.model_training import ModelCounts, consume_record
from corpus.retokenize import CanonicalToken, RetokenizationEvidence, build_policy
from corpus.rule_projection import RuleProjector
from tools.corpus_pipeline.models import accepted_sequences


def numeric(word, pos, start, rule="main:floor"):
    return {"w": word, "t": pos, "s": start,
            "e": start + len(word.encode("utf-8")), "ruleId": rule}


class RuleProjectionTests(unittest.TestCase):
    def test_silver_uses_only_winner_and_breaks_hmm_runs(self):
        record = {
            "text": "左一公里右",
            "source": "fixture",
            "tokens": [{"text": word, "ckip_pos": tag} for word, tag in
                       [("左", "Na"), ("一", "Neu"), ("公里", "Nf"), ("右", "Na")]],
        }
        projector = RuleProjector(lambda _text: {
            "tokens": [numeric("一公里", "Neu", 3, "main:selected")],
            "candidates": [{"decision":"shadowed","ruleId":"main:unit"}],
        })
        counts = ModelCounts.empty()
        words, entities = Counter(), Counter()
        policy = build_policy(
            RetokenizationEvidence.empty(), min_entity_support=1,
            min_entity_confidence=1.0, min_morpheme_support=1,
        )
        consume_record(record, counts, words, entities, policy, projector)
        self.assertEqual(projector.generated, {"main:selected": 1})
        self.assertEqual(words, {("左", "Na"): 1, ("右", "Na"): 1})
        self.assertEqual(counts.sequences, 2)
        self.assertFalse(any(counts.bmes_trans1.values()))
        self.assertFalse(any(counts.pos_trans1.values()))

    def test_protected_and_partial_boundaries_keep_original(self):
        original = [CanonicalToken("😀", None, 0, 1), CanonicalToken("十樓酒館", "Nb", 1, 5)]
        engine = RuleProjector(lambda _: {"tokens": [numeric("十樓", "Nc", 4)]})
        self.assertEqual(engine.project("😀十樓酒館", original), original)
        self.assertEqual(engine.conflicts, {"annotation_boundary": 1})
        aligned = [CanonicalToken("😀", None, 0, 1), CanonicalToken("十樓", "Nc", 1, 3)]
        self.assertEqual(engine.project("😀十樓", aligned, gold=True, protected=[(1, 3)]), aligned)
        self.assertEqual(engine.conflicts["protected_annotation"], 1)

    def test_reviewed_aliases_are_respected_and_conflicts_remain_literal(self):
        text = "左十樓右"
        projector = RuleProjector(lambda _: {"tokens": [numeric("十樓", "Nc", 3)]})
        record = {"split": "train", "text": text, "review": {
            "status": "accepted",
            "tokens": [{"text": "左", "pos": "n"}, {"text": "十樓", "pos": "ns"}, {"text": "右", "pos": "n"}],
        }}
        self.assertEqual(list(accepted_sequences([record], {"train"}, projector)),
                         [[("左", "n")], [("右", "n")]])
        self.assertEqual(projector.generated, {"main:floor": 1})
        record["review"]["tokens"][1]["pos"] = "m"
        self.assertEqual(list(accepted_sequences([record], {"train"}, projector)),
                         [[("左", "n"), ("十樓", "m"), ("右", "n")]])
        self.assertEqual(projector.conflicts, {"reviewed_annotation": 1})


if __name__ == "__main__":
    unittest.main()
