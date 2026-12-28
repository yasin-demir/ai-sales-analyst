"""Cümlede kısa ürün adı: tekil olana kadar kelime eklenir, tablo satırı tam kalır."""
import unittest

from src.short_names import short_names, shorten

GUMUS = 'Mira Parlak Gümüş Yandan Tokalı Kalın Topuklu Ayakkabı'
GOLD = 'Mira Parlak Gold Yandan Tokalı Kalın Topuklu Ayakkabı'


class ShortNamesTests(unittest.TestCase):
    def test_three_words_when_they_are_enough(self):
        self.assertEqual(short_names([GUMUS, GOLD]), {GUMUS: 'Mira Parlak Gümüş', GOLD: 'Mira Parlak Gold'})

    def test_words_are_added_until_the_name_is_unique(self):
        found = short_names(['Nilay Kadın Siyah Rugan Arkası Açık Ayakkabı', 'Nilay Kadın Siyah Süet Arkası Açık Ayakkabı'])
        self.assertEqual(sorted(found.values()), ['Nilay Kadın Siyah Rugan', 'Nilay Kadın Siyah Süet'])

    def test_a_name_that_starts_another_stays_whole(self):
        one = 'Lina Bordo Süet Körüklü Kısa Bot'
        self.assertEqual(short_names([one, one + ' Yeni Sezon']), {one + ' Yeni Sezon': one + ' Yeni'})

    def test_readable_names_stay(self):
        self.assertEqual(short_names(['Nevresim Takımı', 'Siyah Deri Kadın Çanta']), {})

    def test_a_short_name_does_not_end_with_a_number_or_a_connector(self):
        self.assertEqual(list(short_names(['Selva Çizme 5 cm İnce Ökçeli', 'Kahve Fincanı ve Tabağı Altılı Set']).values()
                              ).count('Selva Çizme 5'), 0)
        self.assertIn('Kahve Fincanı ve Tabağı', short_names(['Kahve Fincanı ve Tabağı Altılı Set']).values())

    def test_only_sentences_are_shortened(self):
        text = shorten(f'En çok {GUMUS}: −1.250,40 TL.\n{GUMUS} da 2 iadeyle aynı sırada.\n{GUMUS} · −1.250,40 TL',
                       [GUMUS, GOLD])
        self.assertEqual(text.split('\n'), ['En çok Mira Parlak Gümüş: −1.250,40 TL.',
                                            'Mira Parlak Gümüş de 2 iadeyle aynı sırada.', f'{GUMUS} · −1.250,40 TL'])


if __name__ == '__main__':
    unittest.main()
