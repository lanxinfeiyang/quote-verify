import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from quote_verify import extract_quotes, verify, normalize, cjk_ratio  # noqa: E402

SRC = """金钱的历史是一部关于信任的历史。人们最初用贝壳和盐作为交换媒介，
后来出现了金属货币，最终演化为现代的信用货币体系。通货膨胀是所有现代
经济体的常态，但它对储蓄者的伤害往往是缓慢而隐蔽的。
The habit of saving is a form of self-respect, said Morgan Housel.
"""


def run(md: str, ocr: bool = False):
    return verify(extract_quotes(md), SRC, ocr=ocr)


class TestQuoteVerify(unittest.TestCase):
    def test_exact_cjk_quote_passes(self):
        qs = run("> 通货膨胀是所有现代经济体的常态，但它对储蓄者的伤害往往是缓慢而隐蔽的。\n")
        self.assertEqual(len(qs), 1)
        self.assertTrue(qs[0].passed, qs[0])
        self.assertGreaterEqual(qs[0].coverage, 0.995)

    def test_fabricated_quote_fails(self):
        qs = run("> 通货膨胀是穷人的税，是对储蓄者最残酷的掠夺，历史上从未改变。\n")
        self.assertEqual(len(qs), 1)
        self.assertFalse(qs[0].passed, qs[0])

    def test_one_char_typo_in_cjk_quote_fails(self):
        qs = run("> 通货膨胀是所有现代经济体的常态，但它对储蓄者的伤害往往是缓慢而隐密的。\n")
        self.assertFalse(qs[0].passed, qs[0])

    def test_ocr_mode_tolerates_error(self):
        qs = run("> 通货膨胀是所有现代经济体的常态，但它对储蓄者的伤害往往是缓慢而隐密的。\n", ocr=True)
        self.assertTrue(qs[0].passed, qs[0])

    def test_multi_line_blockquote(self):
        qs = run("> 金钱的历史是一部关于信任的历史。人们最初用贝壳和盐作为交换媒介，\n> 后来出现了金属货币，最终演化为现代的信用货币体系。\n")
        self.assertEqual(len(qs), 1)
        self.assertTrue(qs[0].passed, qs[0])

    def test_latin_quote(self):
        qs = run("> The habit of saving is a form of self-respect.\n")
        self.assertTrue(qs[0].passed, qs[0])

    def test_short_quotes_ignored(self):
        qs = run("> 没错\n")
        self.assertEqual(qs, [])

    def test_normalize_strips_punct(self):
        self.assertEqual(normalize("你好，世界！ Hello."), "你好世界Hello")


if __name__ == "__main__":
    unittest.main(verbosity=2)
