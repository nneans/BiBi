import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'analysis-worker'))
from keyword_groups import classifier, group_dictionary, quantity_subreasons


class KeywordGroupsTest(unittest.TestCase):
    def setUp(self):
        vocabulary = '크기 사이즈 개수 갯수 수량 마릿수 무게 중량 신선 싱싱'.split()
        groups = group_dictionary(vocabulary, vocabulary)
        self.keys = {row.number: row.key for row in groups}
        self.match = classifier(groups)

    def ids(self, text, rating):
        return [self.keys[number] for number in self.match(text, rating)]

    def test_alternate_forms_count_once_in_each_rating_cohort(self):
        for rating in (2, 5):
            self.assertEqual(self.ids('크기랑 사이즈랑', rating), ['size'])
            self.assertEqual(self.ids('한입크기에 딱 좋은사이즈예요', rating), ['size'])
            self.assertEqual(self.ids('갯수가 정확합니다', rating), ['count'])
            self.assertEqual(self.ids('개수대에 놓았어요', rating), [])
            self.assertEqual(self.ids('중량과 무게, 개수와 마릿수', rating), ['count', 'weight'])
        self.assertEqual(self.ids('신선하고 싱싱해요', 5), ['freshness'])

    def test_quantity_subreasons_need_evidence_for_each_distinct_complaint(self):
        self.assertEqual(quantity_subreasons('너무 작고 두 마리 부족했어요. 무게도 모자라요.', 'NEG'),
                         ('size', 'weight', 'count'))
        self.assertEqual(quantity_subreasons('양이 아쉬웠어요.', 'NEG'), ())
        self.assertEqual(quantity_subreasons('새우 두 마리 먹었어요.', 'NEG'), ())
        self.assertEqual(quantity_subreasons('씨알이 굵고 좋아요.', 'POS'), ('size',))
        self.assertIn('size', self.ids('씨알이 굵고 좋아요.', 5))


if __name__ == '__main__':
    unittest.main()
