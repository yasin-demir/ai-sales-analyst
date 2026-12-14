"""Tek dönemde dosyadaki kârı veya doğrulanmış giderlerden sonra kalan tutarı açıkla."""
from dataclasses import replace
from math import isfinite
from pathlib import Path

from .answer_details import offer_details
from .contribution import ALLOCATED, REQUIRED_FIELDS, prepare_contribution
from .date_text import period_words
from .importing import prepare, read_input
from .questions import apply_filters, segment_table, summary_metrics
from .returns import _returned_rows, _validate_rule
from .sales_assistant import _aligned_table, _amount


EXPENSE_LABELS = {'product_cost': 'Ürün maliyeti', 'commission': 'Komisyon', 'shipping_cost': 'Kargo'}


def _select_profit(raw, config, period, basis, returns_rule, sales_total_per_order):
    fields = {'date', 'sales', 'currency', 'product_id', 'product'}
    if basis == 'reported_profit':
        fields.add('profit')
    else:
        fields.update(REQUIRED_FIELDS)
    if sales_total_per_order:
        fields.add('order_id')
    scoped_config = replace(config, mapping={field: column for field, column in config.mapping.items() if field in fields})
    missing = set(scoped_config.mapping.values()) - set(raw)
    if missing:
        return 'Eşlenen sütunlar dosyada bulunamadı: ' + ', '.join(sorted(missing))
    quality = prepare(raw, scoped_config)
    if quality['status'] != 'ready':
        return 'Dosyadaki tarih, satış, kâr veya para birimi bilgileri doğrulanamadı. Eşlemeyi ve dosyayı kontrol et.'
    frame = quality['frame']
    selection = apply_filters(frame, period)
    notes = []
    if returns_rule is not None:
        rule = _validate_rule(returns_rule)
        if rule.get('event') == 'cancellation':
            if rule['method'] != 'status' or rule['column'] not in raw:
                return 'Kâr hesabında iptalleri ayırmak için dosyadaki durum sütununu iptal kuralında belirt.'
            cancelled = _returned_rows(raw, frame, quality, rule)
            excluded = selection.index.isin(cancelled.index)
            if excluded.any():
                if basis == 'calculated_expenses' and 'order_id' in frame and any(
                        config.contribution[field].startswith('order_') for field in EXPENSE_LABELS):
                    cancelled_ids = cancelled.order_id.dropna()
                    if selection.loc[~excluded, 'order_id'].isin(cancelled_ids).any():
                        return 'Kısmen iptal edilen siparişlerde kalan kalemlerin geçerli gider tutarları gerekli.'
                notes.append(f'{int(excluded.sum())} iptal kaydı hesaptan çıkarıldı.')
                selection = selection.loc[~excluded]
    if selection.empty:
        start, end = period['start'], period['end']
        return f'{period_words(start, end)} döneminde kâr hesabına girebilecek satış kaydı yok.'
    if sales_total_per_order and ('order_id' not in selection or selection.order_id.isna().any()
                                  or selection.order_id.duplicated().any()):
        return 'Sipariş toplamı birden fazla satırdaysa kâr için kalem tutarlarını veya sipariş başına tek satırlık dosyayı yükle.'

    if basis == 'calculated_expenses':
        frame, issue = prepare_contribution(frame, scoped_config, quality, for_period_total=True)
        if issue:
            return 'Giderlerden sonra kalan tutarı doğrulayamadım. ' + issue
        selection = frame.loc[selection.index].copy()
        if selection.contribution.isna().any():
            missing_expenses = [label for name, label in EXPENSE_LABELS.items()
                                if selection[ALLOCATED[name]].isna().any()]
            fields_text = ', '.join(missing_expenses) or 'gider toplamı'
            return f'Bu dönem için doğrulanamayan giderler var ({fields_text}). Eksik giderlerle kalan tutarı hesaplayamıyorum.'
        selection['profit'] = selection.contribution
    if quality['excluded_records']:
        notes.append(f'Dosya ayarına göre okunamayan {len(quality["excluded_records"])} kayıt dışarıda bırakıldı.')
    if quality['duplicate_records_retained']:
        notes.append('Dosyada birebir tekrar eden kayıtlar var. Satırlar dosyada yer aldığı gibi toplandı.')
    return selection, notes


def period_profit_answer(path, config, period, *, expenses_only=False, losses_only=False,
                         returns_rule=None, sales_total_per_order=False):
    answer = {'status': 'unavailable', 'period': period, 'profit_totals': []}
    if not config.mapping_reviewed or not {'date', 'sales'}.issubset(config.mapping):
        return {**answer, 'text': 'Kâr hesabı için tarih ve satış tutarı sütunlarını eşleyip onayla.'}
    basis = 'reported_profit' if 'profit' in config.mapping and not expenses_only else 'calculated_expenses'
    if basis == 'calculated_expenses' and config.contribution is None:
        return {**answer, 'text': ('Kalan tutar için dosyadaki kâr sütununu eşle veya ürün maliyeti, komisyon '
                                   've kargoyu onaylı gider ayarlarıyla yükle.' if not expenses_only else
                                   'Giderlerden sonra kalan tutar için ürün maliyeti, komisyon ve kargo ayarlarını onayla.')}

    raw = read_input(path, config)
    selected = _select_profit(raw, config, period, basis, returns_rule, sales_total_per_order)
    if isinstance(selected, str) and basis == 'reported_profit' and config.contribution is not None:
        alternative = _select_profit(raw, config, period, 'calculated_expenses', returns_rule, sales_total_per_order)
        if not isinstance(alternative, str):
            selected, basis = alternative, 'calculated_expenses'
    if isinstance(selected, str):
        return {**answer, 'text': selected}

    frame, notes = selected
    start, end = period['start'], period['end']
    bounds = period_words(start, end)
    source = Path(path).name
    if basis == 'reported_profit':
        evidence = (f'{source} dosyasındaki “{config.mapping["profit"]}” sütununu '
                    f'“{config.mapping["date"]}” tarihine göre süzüp topladım. '
                    'Dosya bu tutara hangi giderlerin dahil olduğunu belirtmiyor.')
    else:
        evidence = (f'{source} dosyasındaki satıştan doğrulanan ürün maliyeti, komisyon ve kargoyu çıkardım. '
                    'Hesap bu üç gideri kapsıyor.')

    parts = list(frame.groupby('currency', sort=True)) if 'currency' in frame else [(config.currency, frame)]
    totals, sections, loss_sections = [], [], []
    product_key = next((key for key in ('product_id', 'product') if key in frame and frame[key].notna().all()), None)
    for currency, part in parts:
        unit = 'TL' if currency == 'TRY' else currency or 'dosya birimi'
        metrics = summary_metrics(part)
        sales, profit = metrics['sales'], metrics['profit']
        if sales is None or profit is None:
            return {**answer, 'text': 'Dönemin satış veya kâr toplamı hesaplanamadı.'}
        expenses = ({field: float(part[column].sum()) for field, column in ALLOCATED.items()}
                    if basis == 'calculated_expenses' else None)
        if expenses is not None and not all(map(isfinite, expenses.values())):
            return {**answer, 'text': 'Dönemin gider toplamları hesaplanamadı.'}
        totals.append({'currency': currency, 'sales': sales, 'profit': profit, 'expenses': expenses})
        if profit > 0:
            label = 'dosyadaki kârın' if basis == 'reported_profit' else 'giderlerden sonra kalan tutarın'
            finding = f'{label.capitalize()} {_amount(profit, unit)}.'
        elif profit < 0:
            label = 'dosyadaki zararın' if basis == 'reported_profit' else 'hesaplanan giderlerden sonra açığın'
            finding = f'{label.capitalize()} {_amount(-profit, unit)}.'
        else:
            finding = f'Bu hesapta başa baş kaldın ({_amount(0, unit)}).'

        table = [('Kalem', 'Tutar'), ('Satış', _amount(sales, unit))]
        if expenses is not None:
            table.extend((label, _amount(expenses[name], unit)) for name, label in EXPENSE_LABELS.items())
        table.append(('Dosyadaki kâr / zarar' if expenses is None else 'Kalan / açık', _amount(profit, unit)))
        section = [finding, '', f'Dayanak: {evidence} {len(part)} kayıt kullanıldı.', *_aligned_table(table)]
        margin = metrics['margin_percent']
        if margin is not None and profit != 0:
            sales_base, margin_amount = _amount(100, unit), _amount(abs(margin), unit)
            observation = (f'Her {sales_base} satıştan {margin_amount} kaldı.' if profit > 0 else
                           f'Her {sales_base} satışta {margin_amount} zarar oluştu.')
            section.append('Yorum: ' + observation)
        sections.append('\n'.join(section))
        if product_key:
            loss_sections.append(_product_losses(part, product_key, unit))

    text = '\n\n'.join([bounds, *sections, *notes])
    answer = {**answer, 'status': 'ok', 'basis': basis, 'profit_totals': totals, 'text': text}
    if not product_key:
        if losses_only:
            return {**answer, 'status': 'unavailable', 'text': 'Ürün zararını hesaplamak için ürün adı veya ürün kodu gerekli.'}
        return answer
    detail = '\n\n'.join([f'{bounds} döneminde ürün zararı.', f'Dayanak: {evidence}',
                          'Net sonuç ürünün dönemdeki tüm kâr ve zararlarını içerir. '
                          'Zarar yazan satırlar ayrıca toplanır.', *loss_sections, *notes])
    if losses_only:
        return {**answer, 'text': detail}
    return offer_details(answer, 'Bu dönemde hangi ürünlerde zarar ettin, göstereyim mi?', detail,
                         'Hangi ürünlerde zarar ettim', 'Zarar hangi ürünlerde birikti', 'Ürün zararlarını göster',
                         kind='product_losses')


def _product_losses(part, product_key, unit):
    groups = segment_table(part, product_key)
    rows = groups.loc[groups.gross_loss.gt(0)].sort_values(['profit', 'gross_loss'], ascending=[True, False])
    if rows.empty:
        return f'{unit} cinsinden zarar yazan satış satırı bulunmadı.'
    losing = rows.loc[rows.profit.lt(-.005)]
    count = len(losing)
    if count:
        lead = losing.iloc[0]
        finding = (f'{count} ürün dönem toplamında zarar etti. En yüksek net zarar '
                   f'{lead[product_key]} ürününde ({_amount(-lead.profit, unit)}).')
    else:
        finding = 'Dönem toplamı eksiye düşen ürün yok. Tabloda zarar yazan satırları olan ürünler var.'
    table = [('Ürün', 'Dönem net sonucu', 'Zarar yazan satırların tutarı')]
    table.extend((str(row[product_key]), _amount(row['profit'], unit), _amount(row['gross_loss'], unit))
                 for _, row in rows.head(10).iterrows())
    if len(rows) > 10:
        finding += f' {len(rows)} üründen ilk 10’u gösteriliyor.'
    return '\n'.join([finding, *_aligned_table(table)])
