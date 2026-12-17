"""Okunabilirlik kuralları (eval/answer_rules.py): altın cevaplar kurallara uyuyor mu, kurallar karışık satırı yakalıyor mu?"""
import unittest

from eval.answer_rules import example_answers, numbers_in, problems, slot_text_problems


class GoldenExamplesFollowTheRules(unittest.TestCase):
    def test_every_example_answer_passes(self):
        answers = example_answers()
        self.assertGreaterEqual(len(answers), 19)
        for answer in answers:
            with self.subTest(answer=answer.splitlines()[0]):
                self.assertEqual(problems(answer), [])


class RulesCatchConfusingLines(unittest.TestCase):
    def test_the_line_the_user_could_not_read_fails_three_ways(self):
        line = 'Dün (7 Aralık Pazartesi) 4 siparişte 3 ürün sattınız: 8 adet, 1.410 TL net (iadeler öncesi 9 adet, 1.530 TL).'
        self.assertEqual([problem.split(':')[0] for problem in problems(line)],
                         ['yasak "net" kelimesi', 'parantez içinde rakam', 'satırda 6 rakam (en fazla 3)'])

    def test_dates_and_list_numbers_are_not_counted(self):
        self.assertEqual(numbers_in('1–8 Kasım\'da 22.720 TL satmıştınız: satışınız 5.790 TL azaldı.'), 2)
        self.assertEqual(numbers_in('Ocak için kaydınız yok: dosyanız 1 Haziran 2026\'da başlıyor.'), 0)
        self.assertEqual(numbers_in('1. Nevresim Takımı   15 adet   19.500 TL'), 2)
        self.assertEqual(numbers_in('Komisyon oranınız %15, Ekim\'de %14,5 idi.'), 2)

    def test_polite_form_passes_and_informal_form_fails(self):
        self.assertEqual(problems('Şunu da sorabilirsiniz: "Dün ne sattım?"'), [])
        self.assertEqual(len(problems('Şunu da sorabilirsin: "Dün ne sattım?"')), 1)

    def test_text_longer_than_four_lines_fails(self):
        self.assertEqual(problems('Bir.\nİki.\nÜç.\nDört.'), [])
        self.assertEqual(problems('Bir.\nİki.\nÜç.\nDört.\nBeş.'), ['metin 5 satır (en fazla 4)'])

    def test_rising_and_falling_name_what_moved(self):
        self.assertEqual(problems('Satışı en çok artan ürün Nevresim Takımı: 15.600 TL fazla.'), [])
        self.assertEqual(problems('Sipariş sayısı en çok azalan şehir Bursa: 8 yerine 2 sipariş.'), [])
        self.assertEqual(len(problems('En çok artan Bursa: 9 siparişten 27 siparişe çıktı.')), 1)
        self.assertEqual(len(problems("Toplam satışınız 18.680 TL fazla; en çok artan ürün Vazo: 900 TL.")), 1)

    def test_slot_text_skips_table_lines(self):
        text = 'Kasım\'da 2 ürün sattınız: 900 TL.\nVazo · 1 adet, 300 TL → 3 adet, 900 TL · +600 TL'
        self.assertEqual(slot_text_problems(text), [])

    def test_words_containing_net_are_not_banned(self):
        self.assertEqual(problems('Kâr netleşince söylerim; internet satışınız 900 TL.'), [])


if __name__ == '__main__':
    unittest.main()
