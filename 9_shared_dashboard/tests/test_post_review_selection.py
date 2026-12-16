from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis-worker"))
from post_review_selection import select_candidate


def choose(text, outcomes, rating=5):
    return select_candidate(text, [(0, len(text))],
                            [{"aspect_sentiments": labels} for labels in outcomes], rating)


class PostReviewSelectionTest(unittest.TestCase):
    def test_ranks_a_missing_second_reason_above_a_single_miss(self):
        two_issues = choose("배송이 이틀 지연됐고 포장 상자가 터졌어요.", [{"packaging": "NEG"}])
        single_issue = choose("맛은 좋아요. 배송이 이틀 지연됐어요.", [{"taste": "POS"}])
        self.assertIsInstance(single_issue, int)
        self.assertLess(two_issues, single_issue)

    def test_checks_high_rating_false_negative_and_skips_plain_praise(self):
        self.assertIsNotNone(choose("맛있는데 포장 봉지가 터졌어요.", [{"taste": "POS"}]))
        self.assertIsNotNone(choose("평소 맛있어요. 이번 식감이 아쉽네요.", [{"taste": "POS"}]))
        self.assertIsNone(choose("맛있어요. 또 주문할게요.", [{"taste": "POS"}]))
        self.assertIsNone(choose("맛있어요. 또 주문할게요.", [{"taste": "POS"}], rating=2))

    def test_uses_model_uncertainty_and_same_aspect_disagreement(self):
        self.assertIsNotNone(choose("생각할수록 애매하네요.", [{"quality": "REVIEW"}]))
        self.assertIsNotNone(choose("받은 상태가 매번 달라요.", [{"quality": "POS"}, {"quality": "NEG"}]))
        self.assertIsNotNone(choose("다시 살지는 모르겠어요.", [{"overall_satisfaction": "NEG"}]))

    def test_each_high_rating_negative_is_reviewed_even_without_a_textual_signal(self):
        for stars in (4, 5):
            self.assertIsNotNone(choose("배송이 지연됐어요.", [{"delivery": "NEG"}], rating=stars))
            self.assertIsNotNone(choose("잘 먹었습니다.", [{"cooking_result": "NEG"}], rating=stars))
        self.assertIsNone(choose("배송이 지연됐어요.", [{"delivery": "NEG"}], rating=3))
        self.assertIsNone(choose("배송이 지연됐어요. " * 200, [{"delivery": "REVIEW"}]))


if __name__ == "__main__":
    unittest.main()
