"""Kısa sunum (src/presentation.py): A = Python yedeği, B = modelin ana cümlesi ve madde seçimi.

Bu sorular artık yuvalı cevapla gösteriliyor (tests/test_answer_writer.py); eski yol slots=False ile ölçülür,
B yolu kaldırılana kadar.

Veri: eval/data.py'nin sabit dosyası (2026-06-01 – 2026-12-08, Ağustos kayıtsız). Rakamlar o dosyadan; eval ile aynı.
"""
import json
from pathlib import Path
import tempfile
import unittest

from eval import data
from src.importing import ImportConfig
from src.presentation import DETAILS_HINT, parse_choice
from src.sales_tools import answer_with_tools, tool_conversation

THREE_MONTHS = {'metric': 'profit', 'period': {'type': 'last_n', 'n': 3, 'unit': 'month'}}
SEVEN_DAYS_AGO = {'metric': 'sales', 'period': {'type': 'relative_day', 'days_ago': 7}}
YEAR_TO_DATE = {'metric': 'sales', 'period': {'type': 'year_to_date'}}


def tool_reply(call):
    return {'choices': [{'finish_reason': 'tool_calls', 'message': {'content': '', 'tool_calls': [
        {'function': {'name': 'query', 'arguments': json.dumps(call)}}]}}]}


def text_reply(content):
    return {'choices': [{'finish_reason': 'stop', 'message': {'content': content}}]}


class _File(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.path = data.write_dataset(Path(cls.dir.name) / 'eval_data.csv')
        cls.config = ImportConfig(mapping=dict(data.COLUMNS), mapping_reviewed=True, currency='TRY',
                                  allow_returns=True)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def ask(self, question, call, *replies, present=True, summarize=False):
        sent = []

        def transport(payload):
            sent.append(payload)
            return tool_reply(call) if len(sent) == 1 else replies[len(sent) - 2]

        result = answer_with_tools(question, self.path, self.config, data.TODAY, transport=transport,
                                   returns_rule=data.RETURN_RULE, present=present, summarize=summarize,
                                   slots=False)
        return result, sent


class PythonPresentationTests(_File):
    """A: model yok, ana cümle ve seçim sabit kurallarla."""

    def test_three_month_profit(self):
        result, _ = self.ask('Son 3 ayda kârım ne kadar?', THREE_MONTHS)
        self.assertEqual(result['text'].split('\n\n'), [
            'Eylül – Kasım 2026: toplam kâr 31.715 TL.',
            '• En çok kâr getirenler: Nevresim Takımı (6.300 TL), Avize (5.700 TL), Masa Lambası (5.670 TL).\n'
            '⚠ 2 ürün zararda: Çaydanlık (1.960 TL), Duvar Saati (1.275 TL).',
            'Not: “Bugün” olarak dosyandaki son günü (8 Aralık 2026) aldım. Kâr, dosyandaki kâr sütunundan; hangi '
            'giderlerin düşüldüğü dosyada yazmıyor. ' + DETAILS_HINT,
            'Şunu da sorabilirsin: “Çaydanlık ürününün aylık kârı nasıl gidiyor?”',
        ])
        self.assertNotIn('kayıtlı gün ortalaması 358 TL', result['text'])  # değişim küçük: yeni bir şey söylemez
        self.assertNotIn('summary', result)

    def test_single_day_lists_what_was_sold(self):
        result, _ = self.ask('7 gün önce ne sattım?', SEVEN_DAYS_AGO)
        lines = result['text'].split('\n')
        self.assertEqual(lines[0], '1 Aralık 2026 Salı: 4 sipariş, toplam 5.230 TL satış.')
        self.assertTrue(lines[2].startswith('• Satılan ürünler: Avize (1 adet, 2.200 TL)'))
        self.assertTrue(lines[3].startswith('• Önceki 4 haftanın kayıtlı gün ortalaması 2.579 TL'))
        self.assertEqual(lines[4], '⚠ Çaydanlık o gün 120 TL zarar ettirdi (3 adet satıldı).')
        self.assertEqual(sum(line.startswith('• ') for line in lines), 2)

    def test_year_to_date_states_the_covered_range_once(self):
        result, _ = self.ask('Yılbaşından beri ne kadar sattım?', YEAR_TO_DATE)
        text = result['text']
        self.assertTrue(text.startswith('1 Haziran 2026 – 8 Aralık 2026: toplam satış 377.440 TL.'))
        self.assertIn('⚠ Ağustos 2026 için dosyada hiç kayıt yok. O ayda satış olduysa bu rakam eksik', text)
        self.assertIn('Dosyan 1 Haziran 2026 tarihinde başlıyor; öncesi hesapta yok.', text)
        self.assertNotIn('1 Ocak', text)

    def test_template_moves_to_details(self):
        result, _ = self.ask('Son 3 ayda kârım ne kadar?', THREE_MONTHS)
        self.assertNotIn('Dayanak:', result['text'])
        self.assertNotIn('Analiz:', result['text'])
        self.assertIn('Dayanak:', result['details'])
        self.assertEqual(result['followup_details']['text'], result['details'])

    def test_comparisons_keep_the_old_template(self):
        call = {'metric': 'sales', 'period': {'type': 'month', 'month': 11}, 'compare_to': {'type': 'month', 'month': 10}}
        result, _ = self.ask('Kasım Ekim’e göre nasıl?', call)
        self.assertNotIn('details', result)
        self.assertIn('Analiz:', result['text'])

    def test_off_by_default(self):
        result, _ = self.ask('Son 3 ayda kârım ne kadar?', THREE_MONTHS, present=False)
        self.assertIn('Analiz:', result['text'])
        self.assertNotIn('details', result)


class ModelPresentationTests(_File):
    """B: model ana cümleyi yazar ve en fazla 2 madde seçer; geçmezse A."""

    def test_model_lead_and_picks(self):
        reply = text_reply(json.dumps({'giris': '1 Aralık Salı 4 siparişte 5.230 TL sattın.', 'secim': [2]},
                                      ensure_ascii=False))
        result, sent = self.ask('7 gün önce ne sattım?', SEVEN_DAYS_AGO, reply, summarize=True)
        self.assertEqual(result['summary']['status'], 'ok')
        lines = result['text'].split('\n')
        self.assertEqual(lines[0], '1 Aralık Salı 4 siparişte 5.230 TL sattın.')
        self.assertEqual([line for line in lines if line.startswith('• ')],
                         ['• Önceki 4 haftanın kayıtlı gün ortalaması 2.579 TL; bu gün (5.230 TL) ortalamadan %103 '
                          'fazla.'])
        self.assertIn('⚠ Çaydanlık o gün 120 TL zarar ettirdi', result['text'])  # model seçmese de uyarı kalır
        material = sent[1]['messages'][-1]['content']
        self.assertIn('Ana rakam: 1 Aralık 2026 Salı: 4 sipariş, toplam 5.230 TL satış.', material)
        self.assertIn('1. Satılan ürünler:', material)
        self.assertNotIn('Dayanak', material)

    def test_day_line_is_context_not_an_option(self):
        """Eval #13: "Dün 4 sipariş aldın" + aynı bilgiyi tekrarlayan gün satırı seçildi."""
        call = {'metric': 'orders', 'period': {'type': 'relative_day', 'days_ago': 1}}
        reply = text_reply('{"giris": "Dün 4 sipariş aldın.", "secim": [1]}')
        result, sent = self.ask('Dün kaç sipariş aldım?', call, reply, summarize=True)
        material = sent[1]['messages'][-1]['content']
        self.assertIn('O günün özeti (seçilemez, istersen girişte kullan): 7 Aralık 2026 Pazartesi: 4 sipariş, '
                      'toplam 1.410 TL satış.', material)
        options = material.split('Ek bilgiler:\n')[1]
        self.assertNotIn('7 Aralık 2026 Pazartesi:', options)
        self.assertEqual(result['text'].count('4 sipariş, toplam 1.410 TL'), 0)

    def test_clipped_period_must_be_stated(self):
        """Eval #8: "Yılbaşından beri 377.440 TL" — dosya 1 Haziran'da başlıyor."""
        hidden = text_reply('{"giris": "Yılbaşından beri toplam 377.440 TL sattın.", "secim": [1]}')
        result, sent = self.ask('Yılbaşından beri ne kadar sattım?', YEAR_TO_DATE, hidden, summarize=True)
        self.assertIn('hesap yalnızca 1 Haziran 2026 – 8 Aralık 2026 dönemine ait', sent[1]['messages'][-1]['content'])
        self.assertEqual(result['summary']['reason'], 'clipped_range')
        self.assertTrue(result['text'].startswith('1 Haziran 2026 – 8 Aralık 2026: toplam satış 377.440 TL.'))
        stated = text_reply('{"giris": "1 Haziran\'dan bu yana toplam 377.440 TL sattın.", "secim": [1]}')
        result, _ = self.ask('Yılbaşından beri ne kadar sattım?', YEAR_TO_DATE, stated, summarize=True)
        self.assertEqual(result['summary']['status'], 'ok')
        self.assertTrue(result['text'].startswith("1 Haziran'dan bu yana toplam 377.440 TL sattın."))

    def test_unknown_number_falls_back_to_python(self):
        reply = text_reply('{"giris": "Son 3 ayda 31.715 TL kâr ettin, ayda 10.572 TL.", "secim": [1]}')
        result, _ = self.ask('Son 3 ayda kârım ne kadar?', THREE_MONTHS, reply, summarize=True)
        self.assertEqual(result['summary']['status'], 'rejected')
        self.assertEqual(result['summary']['reason'], 'unknown_numbers: 10.572')
        self.assertTrue(result['text'].startswith('Eylül – Kasım 2026: toplam kâr 31.715 TL.'))

    def test_model_error_falls_back_to_python(self):
        result, _ = self.ask('Son 3 ayda kârım ne kadar?', THREE_MONTHS, {'error': {'message': 'down'}},
                             summarize=True)
        self.assertEqual(result['summary']['status'], 'rejected')
        self.assertTrue(result['text'].startswith('Eylül – Kasım 2026: toplam kâr 31.715 TL.'))


class ParseChoiceTests(unittest.TestCase):
    LEAD = 'Eylül – Kasım 2026: toplam kâr 31.715 TL.'
    MATERIAL = 'Ana rakam: ' + LEAD + '\n1. En çok kâr getirenler: Avize (5.700 TL).'

    def parse(self, content, options=2):
        return parse_choice(text_reply(content), lead=self.LEAD, material=self.MATERIAL, question='Kârım ne kadar?',
                            option_count=options)

    def test_valid(self):
        self.assertEqual(self.parse('{"giris": "Eylül-Kasım arasında 31.715 TL kâr ettin.", "secim": [2, 1]}'),
                         ('Eylül-Kasım arasında 31.715 TL kâr ettin.', [1, 0], None))

    def test_rejections(self):
        cases = {
            'not json': 'not_json',
            '{"giris": "Avize 5.700 TL getirdi.", "secim": []}': 'no_main_number',
            '{"giris": "31.715 TL kâr ettin.", "secim": [3]}': 'bad_picks',
            '{"giris": "31.715 TL kâr ettin.", "secim": [1, 1]}': 'bad_picks',
            '{"giris": "31.715 TL kâr ettin.", "secim": [1, 2, 3]}': 'bad_picks',
            '{"giris": "31.715 TL kâr ettin.", "secim": [true]}': 'bad_picks',
            '{"giris": "31 bin TL kâr ettin.", "secim": []}': 'scale_word',
            '{"giris": "31.715 TL, Avize\'nin iki katı.", "secim": []}': 'word_ratio: katı',
            json.dumps({'giris': '31.715 TL ' + 'x' * 220, 'secim': []}): 'too_long',
        }
        for content, reason in cases.items():
            with self.subTest(content=content):
                self.assertEqual(self.parse(content)[2], reason)


class ConversationTests(_File):
    def test_show_opens_details_without_asking_the_model(self):
        sent = []

        def transport(payload):
            sent.append(payload)
            return tool_reply(THREE_MONTHS)

        answer = tool_conversation(self.path, self.config, data.TODAY, transport=transport,
                                   returns_rule=data.RETURN_RULE, present=True, slots=False)
        first = answer('Son 3 ayda kârım ne kadar?', {})
        shown = answer('göster', first)
        self.assertEqual(len(sent), 1)
        self.assertEqual(shown['text'], first['details'])
        self.assertIn('Dayanak:', shown['text'])


if __name__ == '__main__':
    unittest.main()
