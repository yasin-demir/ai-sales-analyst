"""Altın cevapların yuva beklentileri: eval/ALTIN_CEVAPLAR.md'deki 5 vakanın Selection (src/contracts_v2.py) karşılığı.

Ölçüt metin değil seçimdir: "#20'de not yuvası = Çaydanlık zararı 720 TL" birebir doğru ya da yanlıştır. Altın metinler
uçtan uca son kontrol olarak kalır. Rakamlar eval/data.py dosyasından (bugün = 8 Aralık 2026) pandas ile ayrıca
hesaplanıp doğrulandı (13 Aralık 2026).

Tanımlar:
  #13 normal aralık  önceki 28 günün (9 Kasım – 6 Aralık) günlük sipariş sayısının çeyrekleri (2,75 → 3, 4).
  #13 gün            (17 Aralık) satış iadeler düşülmeden 1.530 TL / 9 adet; Kahve Fincanı 1 iade (120 TL) ayrı yuvada.
  #20 notlar         Kasım'da 100 TL üstü zarar eden iki ürün (Çaydanlık −720, Duvar Saati −300): 17 Aralık'tan beri
                     ikisi de ayrıntıda (soru satış); adette önde olan Kahve Fincanı (31) ayrı yuvada.
  #31 dönem          tam aylar: Aralık 8 günlük olduğu için seride yok (unfinished_month).
  #31, #84 notlar    not eksik ay (Ağustos); cevabın dönemindeki zararlar (Çaydanlık, Duvar Saati) ayrıntıda.
"""
from src.contracts_v2 import Selection

FILE = {'start': '2026-06-01', 'end': '2026-12-08'}
NOVEMBER = {'start': '2026-11-01', 'end': '2026-11-30'}


def _months(metric, values):
    return [{'metric': metric, 'value': value, 'label': month} for month, value in values]


NOVEMBER_TOP5 = [{'metric': 'sales', 'value': value, 'label': name} for name, value in [
    ('Nevresim Takımı', 19500), ('Masa Lambası', 13050), ('Döküm Tava', 12350), ('Çaydanlık', 11400),
    ('Avize', 6600)]]  # 17 Aralık: iadeler düşülmeden
AUGUST_MISSING = {'type': 'missing_months', 'months': ['2026-08']}
# 17 Aralık: kıyasta (#84) ve trendde (#31) satış iadeler düşülmeden.
MONTHLY_SALES_BEFORE_RETURNS = _months('sales', [('2026-06', 70790), ('2026-07', 71150), ('2026-08', None),
                                                 ('2026-09', 83550), ('2026-10', 65890), ('2026-11', 84570)])

EXPECTED = {
    13: {  # Dün kaç sipariş aldım?
        'kind': 'count', 'state': 'ok', 'period': {'start': '2026-12-07', 'end': '2026-12-07'}, 'file': FILE,
        'answer': [{'metric': 'orders', 'value': 4}, {'metric': 'sales', 'value': 1530}],
        'comparison': {'type': 'typical_range', 'metric': 'orders', 'low': 3, 'high': 4,
                       'basis': {'start': '2026-11-09', 'end': '2026-12-06'}},
        'table': {'type': 'products', 'rows': [
            {'label': 'Vazo', 'units': 3, 'sales': 780},
            {'label': 'Kahve Fincanı', 'units': 5, 'sales': 600, 'returned_units': 1, 'returned_sales': 120},
            {'label': 'Çerçeve', 'units': 1, 'sales': 150}]},
        'returned': {'units': 1, 'sales': 120, 'label': 'Kahve Fincanı'},
        'buttons': [{'action': 'show_orders'}],
    },
    20: {  # Geçen ay en çok satan 5 ürün hangisi?
        'kind': 'ranking', 'state': 'ok', 'period': NOVEMBER, 'file': FILE,
        'answer': NOVEMBER_TOP5,
        'hidden_notes': [{'type': 'loss', 'label': 'Çaydanlık', 'value': -720},
                         {'type': 'loss', 'label': 'Duvar Saati', 'value': -300}],
        'chart': {'type': 'hbar', 'figures': NOVEMBER_TOP5},
        'table': {'type': 'ranking', 'rows': [
            {'label': 'Nevresim Takımı', 'units': 15, 'sales': 19500},
            {'label': 'Masa Lambası', 'units': 29, 'sales': 13050, 'returned_units': 1, 'returned_sales': 450},
            {'label': 'Döküm Tava', 'units': 13, 'sales': 12350, 'returned_units': 2, 'returned_sales': 1900},
            {'label': 'Çaydanlık', 'units': 19, 'sales': 11400, 'returned_units': 1, 'returned_sales': 600},
            {'label': 'Avize', 'units': 3, 'sales': 6600}]},
        'other_leader': {'metric': 'units', 'value': 31, 'label': 'Kahve Fincanı'},
        'buttons': [{'action': 'show_products'}, {'action': 'show_loss_products'}],
    },
    31: {  # Aylık satış trendimi göster
        'kind': 'trend', 'state': 'ok', 'period': {'start': '2026-06-01', 'end': '2026-11-30'}, 'file': FILE,
        'answer': MONTHLY_SALES_BEFORE_RETURNS,
        'comparison': {'type': 'extremes', 'highest': '2026-11', 'lowest': '2026-10', 'last_direction': 'up'},
        'note': AUGUST_MISSING,
        'hidden_notes': [{'type': 'loss', 'label': 'Çaydanlık', 'value': -3080},
                         {'type': 'loss', 'label': 'Duvar Saati', 'value': -1850}],
        'chart': {'type': 'line', 'figures': MONTHLY_SALES_BEFORE_RETURNS},
        'table': {'type': 'months', 'rows': [
            {'label': month, 'units': units, 'sales': sales, 'returned_units': back, 'returned_sales': back_sales}
            for month, units, sales, back, back_sales in [  # 22 Aralık: her ayın iadesi de
                ('2026-06', 177, 70790, 12, 2800), ('2026-07', 165, 71150, 4, 950), ('2026-08', None, None, 0, 0),
                ('2026-09', 184, 83550, 6, 2090), ('2026-10', 162, 65890, 7, 4860), ('2026-11', 188, 84570, 11, 4500)]]},
        'unfinished_month': '2026-12',
        'buttons': [{'action': 'pick_month'}, {'action': 'upload_file'}],
    },
    3: {  # Ocak ayında ne sattım?
        'kind': 'total', 'state': 'outside_file', 'period': {'start': '2026-01-01', 'end': '2026-01-31'},
        'file': FILE, 'answer': [],
        'note': {'type': 'missing_months', 'months': ['2026-08'], 'outside_file': []},  # kartın ay şeridi (18 Aralık)
        'buttons': [{'action': 'upload_file'}, {'action': 'show_period', 'period': NOVEMBER}],
    },
    84: {  # Eylül-Kasım satışımı Haziran-Ağustos ile karşılaştır
        'kind': 'comparison', 'state': 'insufficient_data', 'period': {'start': '2026-09-01', 'end': '2026-11-30'},
        'file': FILE,
        'answer': [{'metric': 'sales', 'value': 234010}],
        'returned': {'units': 24, 'sales': 11450},
        'note': AUGUST_MISSING,
        'hidden_notes': [{'type': 'loss', 'label': 'Çaydanlık', 'value': -1960},
                         {'type': 'loss', 'label': 'Duvar Saati', 'value': -1275}],
        'chart': {'type': 'bars', 'figures': MONTHLY_SALES_BEFORE_RETURNS},
        'buttons': [{'action': 'upload_file'},
                    {'action': 'compare', 'period': {'start': '2026-09-01', 'end': '2026-10-31'},
                     'compare_to': {'start': '2026-06-01', 'end': '2026-07-31'}}],
    },
}


def expected_selection(case_id):
    return Selection.model_validate(EXPECTED[case_id])
