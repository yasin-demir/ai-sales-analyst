"""query aracının para ölçüleri: eline geçen para, toplam kesinti, komisyon, kargo, indirim, stopaj, mağaza geneli kesintiler.

Bu ölçüler satış dosyasından değil Trendyol ekstresinin para tablosundan (trendyol_money_table) hesaplanır. Tarih
esası İşlem Tarihi'dir (ekstre ve banka ödemeleriyle aynı ay); satış soruları sipariş gününe göre sayılır, bu yüzden
her cevap tarih esasını söyler.

Desteklenen biçimler: dönem toplamı, iki dönemin toplam kıyası, aylık seyir (group_by=month), ürün ve kategori
sıralaması (yalnızca ürüne bağlanabilen ölçüler). Desteklenmeyenler hesap yapmadan nedenini söyler: bölge (ekstrede
yok), aylık seyrin ürün kırılımı ve ürün bazında iki dönem kıyası (henüz yok).

Gider ölçüleri (komisyon, kargo, indirim, stopaj, mağaza kesintileri) artı yazılır: "kesilen komisyon 1.200 TL".
Eline geçen para işaretiyle yazılır.
"""
from dataclasses import dataclass

import pandas as pd

from .answer_v2 import months_between
from .date_text import MONTH_NAMES, period_words
from .sales_assistant import _aligned_table, _amount
from .trendyol_money import PRODUCT_ITEMS, STORE_ITEMS, STORE_ONLY_FEES
from .trendyol_money_table import PRODUCT, STORE, read_money_table


@dataclass(frozen=True)
class Spec:
    title: str            # tablo başlığı ve kıyas cümlesinin öznesi
    sentence: str         # "Kasım 2026 döneminde {sentence}: 1.200 TL."
    store: tuple          # mağaza satırlarının kalemleri
    product: tuple | None  # ürün satırlarının kalemleri; None = ürüne bağlanamaz
    cost: bool            # True: gider, artı yazılır
    gap_reason: str = ''  # mağaza toplamı ile ürün toplamı farkının nedeni
    estimate: str = ''    # ürün satırlarının tahmini kısmı neden tahmini

    @property
    def name(self):
        """Cümle içindeki ad: 'Kargo gideri' → 'kargo gideri'; özel ad ('Trendyol'dan ...') büyük harfle kalır."""
        return self.title if self.title.startswith('Trendyol') else self.title[0].lower() + self.title[1:]

    @property
    def column(self):
        """Tablo sütunu başlığı: uzun ad yerine kısa olanı."""
        return 'Hakediş' if self.title.startswith('Trendyol') else self.title


def _payout_note(spec, has_profit):
    """Hakediş cevaplarında (gider olmayan tek ölçü) kâr uyarısı."""
    return [_not_profit(has_profit), ''] if not spec.cost else []


def _not_profit(has_profit):
    """Kâr sorusuna yönlendirme yalnızca kâr hesaplanabiliyorsa: yoksa satıcı sorar ve "hesaplayamıyorum" görür."""
    return NOT_PROFIT + ASK_PROFIT if has_profit else NOT_PROFIT


_COMMISSION_ESTIMATE = 'sipariş dosyası olmayan aylarda ayın komisyonu ürünlere net satış payıyla bölündü'
_SHIPPING_ESTIMATE = ('sipariş dosyası olmayan ya da kargosu henüz faturalanmamış satırlarda kargo satış payıyla '
                      'bölündü; iade kargosu, paketin gidiş kargosu kadar sayıldı')
SPECS = {
    'payout': Spec("Trendyol'dan alacağınız (hakediş)",
                   "Trendyol'dan alacağınız (hakediş)",
                   (*STORE_ITEMS, 'tax'), PRODUCT_ITEMS, False,
                   'mağaza geneli kesintiler (platform hizmet, reklam, ceza, uluslararası), stopaj, diğer kalemler ve '
                   'siparişlere bağlanamayan kargo faturaları ürünlere dağıtılmadı',
                   f'komisyonda {_COMMISSION_ESTIMATE}; kargoda {_SHIPPING_ESTIMATE}'),
    'commission': Spec('Komisyon', "Trendyol'un kestiği komisyon", ('commission',), ('commission',), True,
                       'son siparişlerin komisyonu ekstreye henüz faturalanmamış ya da bir sonraki aya düşmüş olabilir',
                       _COMMISSION_ESTIMATE),
    'shipping': Spec('Kargo gideri', 'kargo gideriniz', ('shipping',), ('shipping', 'return_shipping'), True,
                     'bu kargo faturaları siparişlere bağlanamadı', _SHIPPING_ESTIMATE),
    'discounts': Spec('Kupon ve indirimler', 'kupon ve indirimleriniz', ('discounts',), ('discounts',), True,
                      'bu indirim satırlarında barkod yok'),
    'tax': Spec('Stopaj', 'kesilen e-ticaret stopajı', ('tax',), None, True),
    'store_fees': Spec('Mağaza geneli kesintiler',
                       'mağaza geneli kesintiler (platform hizmet bedeli, reklam, ceza, uluslararası hizmet)',
                       STORE_ONLY_FEES, None, True),
    # Satış ve iade dışındaki her kalem: satış − iade − toplam kesinti = hakediş.
    'deductions': Spec('Toplam kesinti', 'toplam kesintiniz',
                       (*(item for item in STORE_ITEMS if item not in ('sales', 'returns')), 'tax'), None, True),
}
MONEY_METRICS = tuple(SPECS)
ITEM_LABELS = {'sales': 'Satış', 'returns': 'İade', 'discounts': 'Kupon ve indirim', 'commission': 'Komisyon',
               'shipping': 'Kargo', 'return_shipping': 'İade kargosu (tahmini)',
               'service': 'Platform hizmet bedeli', 'advertising': 'Reklam', 'penalty': 'Ceza',
               'international': 'Uluslararası hizmet', 'other': 'Diğer kalemler', 'tax': 'Stopaj'}
# Filtre alanı (query_filters) → para tablosunda eşleşebileceği sütunlar.
FILTER_COLUMNS = {'product': ('product', 'product_id'), 'category': ('category',)}
BASIS = ('Dayanak: Trendyol ekstresi, işlem tarihine göre (ekstre ve banka ödemeleriyle aynı ay). Satış soruları '
         'sipariş tarihine göre sayıldığı için aynı ayın satış rakamı bundan farklı görünebilir.')
NO_STATEMENT = ("Komisyon, kargo, indirim, stopaj ve Trendyol'dan alacağınız (hakediş) Trendyol ekstresinden "
                'hesaplanıyor. Bu dosyada ekstre yok; bu soruyu cevaplamak için ekstreyi yükleyin.')
# Hakediş kârla karışmasın: "elime ne geçti", "bana ne kaldı" soruları buraya gelir (karar 16 Aralık).
NOT_PROFIT = ('Bu tutar kâr değildir: Trendyol\'un kesintilerinden sonra kalan paradır, ürün maliyetiniz ve kendi '
              'giderleriniz düşülmedi.')
ASK_PROFIT = ' Kârınızı görmek için "ne kadar kazandım" diye sorun.'
NO_STATEMENT_PAYOUT = NO_STATEMENT + ' Kârınızı soruyorsanız "ne kadar kazandım" diye sorabilirsiniz.'
NOT_DISTRIBUTED = ('Ürün bazında hesap: mağaza geneli kesintiler (platform hizmet, reklam, ceza, uluslararası) ve '
                   'stopaj ürünlere dağıtılmadı.')


def _tl(value):
    return _amount(round(float(value), 2) + 0.0, 'TL')


def _percent(value):
    return f'%{abs(value):.1f}'.replace('.', ',')


def _signed(value, spec):
    return -value if spec.cost else value


def _rows(frame, spec, by_product, filters=None):
    """Ölçünün satırları: ürün kapsamında ürün satırları (filtreli), değilse mağaza satırları.
    filters: {'product': [etiketler], 'category': [...]} — query_filters'ın eşleştirdiği etiketler."""
    if by_product:
        rows = frame[(frame['level'] == PRODUCT) & frame['item'].isin(spec.product)]
        for field, labels in (filters or {}).items():
            wanted = {str(label) for label in labels}
            match = pd.Series(False, index=rows.index)
            for column in FILTER_COLUMNS[field]:
                match |= rows[column].astype(str).isin(wanted)
            rows = rows[match]
        return rows
    return frame[(frame['level'] == STORE) & frame['item'].isin(spec.store)]


def _in(rows, start, end):
    return rows[(rows['date'] >= pd.Timestamp(start)) & (rows['date'] <= pd.Timestamp(end))]


def _value(rows, spec):
    return round(_signed(float(rows['amount'].sum()), spec), 2)


def unknown_rows(frame, *spans):
    """Dönemlerde ekstrenin tanımadığımız satırları → {'rows', 'amount'} (mutlak toplam) ya da None. 0 TL'lik satır
    rakamı değiştirmez, sayılmaz."""
    rows = frame[(frame['level'] == STORE) & frame['unknown'] & (frame['amount'] != 0)]
    picked = [_in(rows, span['start'], span['end']) for span in spans if span]
    found = pd.concat(picked) if picked else rows.iloc[:0]
    found = found[~found.index.duplicated()]
    if found.empty:
        return None
    return {'rows': len(found), 'amount': round(float(found['amount'].abs().sum()), 2)}


def _unknown_note(frame, *spans):
    found = unknown_rows(frame, *spans)
    return '' if found is None else (f"\n\nDikkat: ekstrenizde bu dönemde tanımadığımız {found['rows']} satır var, "
                                     f"toplam {_tl(found['amount'])}; bu rakam kesin olmayabilir.")


def _estimated_note(rows, spec):
    estimated = _value(rows[rows['estimated']], spec)
    if abs(estimated) < 0.5:
        return []
    return [f'Bunun {_tl(estimated)} kadarı tahmini: {spec.estimate}.']


def _unavailable(text, reason):
    return {'answer': {'status': 'unavailable', 'text': text}, 'unsupported': reason}


def money_result(path, metric, period, *, group_by=None, breakdown=None, order='desc', limit=10, only=None,
                 previous=None, filters=None, whole_file=False, has_profit=False):
    """run_tool_calls'un bir para ölçüsü için ürettiği alanlar: answer ve gerekirse previous_answer, comparison,
    unsupported. `period` ve `previous` {'start', 'end'} sözlükleridir. has_profit: bu dosyada kâr hesaplanabiliyor."""
    spec = SPECS[metric]
    if path is None:
        return _unavailable(NO_STATEMENT_PAYOUT if metric == 'payout' and has_profit else NO_STATEMENT, 'missing_field')
    if group_by == 'region' or breakdown == 'region' or 'region' in (filters or {}):
        return _unavailable('Ekstrede bölge (şehir) bilgisi yok; para ölçülerini bölgeye göre ayıramıyorum. Dönem '
                            'toplamını, aylık seyrini ya da ürün bazında dökümünü sorabilirsiniz.', 'missing_field')
    by_product = group_by in ('product', 'category') or bool(filters) or breakdown is not None
    if by_product and metric == 'deductions':
        return _unavailable('Bazı kesintiler (hizmet bedeli, reklam, ceza, stopaj) ürüne bağlı değil; toplam kesintiyi '
                            'ürünlere ayıramıyorum. Komisyonu ya da kargoyu ürün ürün sorabilirsiniz.', 'missing_field')
    if by_product and spec.product is None:
        return _unavailable(f'{spec.title} mağazanın geneline kesiliyor; bir ürüne ya da kategoriye bağlı değil. '
                            f'Dönem toplamını ya da aylık seyrini sorabilirsiniz.', 'missing_field')
    if breakdown is not None:
        return _unavailable(f'{spec.title} için ürün ya da kategori bazında aylık seyri henüz hesaplayamıyorum. '
                            f'Aylık toplam seyri ya da bir dönemin ürün dökümünü sorabilirsiniz.', 'not_implemented')
    if previous is not None and group_by in ('product', 'category'):
        return _unavailable(f'{spec.title} için ürün bazında iki dönem karşılaştırmasını henüz yapamıyorum. İki dönemin '
                            f'toplamını karşılaştırabilir ya da her dönemin ürün dökümünü ayrı sorabilirsiniz.',
                            'not_implemented')

    frame = read_money_table(path)
    rows = _rows(frame, spec, by_product, filters)
    note = _unknown_note(frame, period, previous)
    if group_by == 'month':
        answer = _trend(frame, rows, spec, period, whole_file, has_profit)
        return {'answer': {**answer, 'text': answer['text'] + note}}
    if group_by in ('product', 'category'):
        store = _rows(frame, spec, False)
        answer = _ranking(rows, store, spec, metric, period, group_by, order, limit, only, has_profit)
        return {'answer': {**answer, 'text': answer['text'] + note}}
    result = {'answer': _total(rows, spec, metric, period, by_product, has_profit)}
    result['answer']['text'] += note
    if previous is not None:
        result['previous_answer'] = _total(rows, spec, metric, previous, by_product, has_profit)
        result['comparison'] = _compare(spec, result['answer'], result['previous_answer'])
    return result


def _total(rows, spec, metric, period, by_product, has_profit):
    selected = _in(rows, period['start'], period['end'])
    value = _value(selected, spec)
    words = period_words(period['start'], period['end'])
    if selected.empty:
        lines = [f'{words} döneminde ekstrede {spec.name} hareketi yok (0 TL).']
    else:
        lines = [f'{words} döneminde {spec.sentence}: {_tl(value)}.']
    if metric == 'payout':
        lines.append(_not_profit(has_profit))   # ilk rakamın hemen altında: kâr sanılmasın
    if not selected.empty and (metric in ('payout', 'store_fees', 'deductions') or (metric == 'shipping' and by_product)):
        items = selected.groupby('item')['amount'].sum()
        order = [item for item in ITEM_LABELS if item in items.index and round(items[item], 2) != 0]
        table = [('Kalem', 'Tutar')] + [(ITEM_LABELS[item], _tl(_signed(items[item], spec))) for item in order]
        if len(order) > 1:
            table.append(('Toplam', _tl(value)))
            lines += ['', *_aligned_table(table)]
    if by_product:
        lines += ['', *_estimated_note(selected, spec), NOT_DISTRIBUTED]
    if metric == 'payout' and not by_product:
        lines += ['', 'Bu tutar dönemdeki hareketlerin toplamıdır; Trendyol\'un bankanıza ödeme yaptığı gün farklı '
                      'olabilir.']
    if metric == 'tax':
        lines += ['', 'Stopaj yıl sonunda vergiden düşülür; kârınızdan gider olarak düşülmez.']
    lines += ['', BASIS]
    return {'status': 'ok', 'period': dict(period), 'money': {'value': value}, 'text': '\n'.join(lines).strip()}


def _compare(spec, current, previous):
    new, old = current['money']['value'], previous['money']['value']
    new_words = period_words(current['period']['start'], current['period']['end'])
    old_words = period_words(previous['period']['start'], previous['period']['end'])
    difference = round(new - old, 2)
    if difference == 0:
        change = 'değişmedi'
    else:
        verb = 'arttı' if difference > 0 else 'azaldı'
        share = f' ({_percent(difference / abs(old) * 100)})' if old else ''
        change = f'{_tl(abs(difference))}{share} {verb}'
    text = f'{spec.title}: {old_words} {_tl(old)} → {new_words} {_tl(new)}; {change}.'
    new_days, old_days = _days(current['period']), _days(previous['period'])
    if new_days != old_days and not (_whole_month(current['period']) and _whole_month(previous['period'])):
        # 8 günlük ay 30 günlük ayla kıyaslanınca gider "düşmüş" görünür (satış kıyasıyla aynı uyarı).
        text += (f'\nNot: Dönemlerin gün sayısı farklı ({new_days} gün / {old_days} gün); fark bu yüzden yanıltıcı '
                 f'olabilir. İsterseniz eşit uzunlukta dönemleri karşılaştırayım (örneğin bu ayın bugüne kadarki '
                 f'günlerini geçen ayın aynı günleriyle).')
    return {'status': 'ok', 'text': text, 'current': new, 'previous': old, 'difference': difference}


def _days(period):
    return (pd.Timestamp(period['end']) - pd.Timestamp(period['start'])).days + 1


def _whole_month(period):
    start, end = pd.Timestamp(period['start']), pd.Timestamp(period['end'])
    return start.day == 1 and end == start + pd.offsets.MonthEnd(0)


def _trend(frame, rows, spec, period, whole_file, has_profit):
    start, end = pd.Timestamp(period['start']), pd.Timestamp(period['end'])
    first, last = frame['date'].min(), frame['date'].max()
    words = period_words(period['start'], period['end'])
    if pd.isna(first) or start > last or end < first:
        return {'status': 'ok', 'period': dict(period), 'money': {'months': []},
                'text': f'{words} dönemi için ekstrede hareket yok.'}
    months = months_between(max(start, first).date(), min(end, last).date())
    selected = _in(rows, period['start'], period['end'])
    by_month = selected.groupby(selected['date'].dt.strftime('%Y-%m'))['amount'].sum()
    values = {month: round(_signed(float(by_month.get(month, 0.0)), spec), 2) for month in months}

    def name(month):
        return f'{MONTH_NAMES[int(month[5:]) - 1]} {month[:4]}'

    heading = 'Ekstredeki bütün aylar' if whole_file else words
    lines = [f'{heading}: {spec.name}, ay ay.', '',
             *_aligned_table([('Ay', spec.column)] + [(name(m), _tl(v)) for m, v in values.items()])]
    if len(values) > 1:
        high = max(values, key=values.get)
        low = min(values, key=values.get)
        lines += ['', f'En yüksek ay {name(high)} ({_tl(values[high])}), en düşük ay {name(low)} '
                      f'({_tl(values[low])}). Toplam: {_tl(sum(values.values()))}.']
    lines += ['', *_payout_note(spec, has_profit), BASIS]
    # 'series' satış motorunun aylık seyriyle aynı biçimde: eval ve ileride grafik aynı alanı okur.
    series = [{'metric': spec.title, 'unit': 'TL', 'total': round(sum(values.values()), 2),
               'rows': [{'month': month, 'label': name(month), 'value': value} for month, value in values.items()]}]
    return {'status': 'ok', 'period': dict(period), 'money': {'months': values}, 'series': series,
            'text': '\n'.join(lines)}


def _ranking(rows, store, spec, metric, period, group_by, order, limit, only, has_profit):
    selected = _in(rows, period['start'], period['end'])
    column = 'product' if group_by == 'product' else 'category'
    values = selected.groupby(column)['amount'].sum().map(lambda amount: _signed(amount, spec)).round(2)
    estimated = (selected[selected['estimated']].groupby(column)['amount'].sum()
                 .map(lambda amount: _signed(amount, spec)).reindex(values.index, fill_value=0.0))
    if only == 'negative':
        values = values[values < 0]
    elif only == 'positive':
        values = values[values > 0]
    values = values.sort_values(ascending=order == 'asc', kind='stable')
    shown = values.head(limit)
    words = period_words(period['start'], period['end'])
    noun = 'ürün' if group_by == 'product' else 'kategori'
    if shown.empty and only and not selected.empty:
        side = 'eksiye düşen' if only == 'negative' else 'artıda kalan'
        return {'status': 'ok', 'period': dict(period), 'money': {'rows': []},
                'text': f'{words} döneminde {side} {noun} yok.\n\n{BASIS}'}
    if shown.empty:
        return {'status': 'ok', 'period': dict(period), 'money': {'rows': []},
                'text': f'{words} döneminde {noun} bazında {spec.name} hareketi yok.\n\n{BASIS}'}

    extreme = 'en yüksek' if order == 'desc' else 'en düşük'
    lines = [f'{words} döneminde {noun} bazında {spec.name} ({extreme} {len(shown)}):', '']
    with_estimate = bool((estimated[shown.index].abs() >= 0.5).any())
    header = (noun.capitalize(), spec.column) + (('Tahmini kısmı',) if with_estimate else ())
    table = [header]
    for rank, (label, value) in enumerate(shown.items(), 1):
        row = (f'{rank}. {label}', _tl(value))
        table.append(row + ((_tl(estimated[label]),) if with_estimate else ()))
    lines += _aligned_table(table)
    if len(values) > len(shown):
        lines += ['', f'Toplam {len(values)} {noun} var; ilk {len(shown)} gösterildi.']

    product_total = _value(selected, spec)
    store_total = _value(_in(store, period['start'], period['end']), spec)
    lines.append('')
    if with_estimate:
        lines.append(f'Tahmini kısım: {spec.estimate}.')
    if abs(store_total - product_total) >= 1:
        lines.append(f'Mağaza toplamı (ekstre) {_tl(store_total)}, ürünlere dağıtılan {_tl(product_total)}. '
                     f'Aradaki {_tl(store_total - product_total)}: {spec.gap_reason}.')
    lines += ['', *_payout_note(spec, has_profit), BASIS]
    rows_out = [{'label': str(label), 'value': float(value)} for label, value in shown.items()]
    return {'status': 'ok', 'period': dict(period), 'money': {'rows': rows_out}, 'rankings': [{'rows': rows_out}],
            'text': '\n'.join(lines)}
