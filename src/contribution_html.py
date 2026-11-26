"""Türkçe ürün kârlılığı ve senaryo bölümlerini HTML olarak hazırlar."""

from html import escape

import pandas as pd


# Ölçü adlarını kullanıcıya gösterilecek Türkçe rapor etiketlerine bağlar.
LABELS = {
    'sales': 'Net satış', 'product_cost': 'Ürün maliyeti', 'commission': 'Komisyon ücreti',
    'shipping_cost': 'Kargo ücreti', 'margin_percent': 'Kâr marjı (%)', 'quantity': 'Satış adedi',
    'volume': 'Satış adedi değişimi', 'net_unit_price': 'Gerçekleşen birim satış tutarı',
    'list_price': 'Birim liste fiyatı', 'discount': 'İndirim', 'sales_adjustment': 'Satış uzlaştırma farkı',
    'unit_result': 'Adet başına kâr', 'new': 'Önceki dönemde satış kaydı yok',
    'absent': 'Güncel dönemde satış kaydı yok',
    'unseparated': 'Adet veya iade nedeniyle ayrıştırılamayan fark',
    'period': 'Dönem', 'date': 'Tarih', 'order_id': 'Sipariş', 'profit': 'Dosyadaki kâr',
    'contribution': 'Hesaplanan katkı',
    'allocated_product_cost': 'Ürün maliyeti', 'allocated_commission': 'Komisyon ücreti',
    'allocated_shipping_cost': 'Kargo ücreti',
    'reported_profit': 'Dosyadaki kâr', 'profit_difference': 'Hesaplanan katkı − dosyadaki kâr',
}

# Katkı hesaplarında kullanılan kontrol kimliklerinin HTML raporundaki açıklamaları.
CHECKS = {
    'product_cost': 'İki dönemin SKU alış maliyetlerini ve maliyet birimini karşılaştırın.',
    'commission': 'Gerçekleşen kesinti oranını ve sipariş hakedişlerini kontrol edin.',
    'shipping_cost': 'Taşıyıcı bedellerini ve ortak kargonun ürünlere dağıtımını kontrol edin.',
    'net_unit_price': 'Siparişlerin gerçekleşen fiyatlarını ve varsa kampanya kayıtlarını karşılaştırın.',
    'list_price': 'İki dönemde uygulanan liste fiyatlarını kontrol edin.',
    'discount': 'Siparişlere uygulanan kampanya ve kupon tutarlarını kontrol edin.',
    'volume': 'Satış adedi ve varsa iade kayıtlarını karşılaştırın.',
}


# Ürün karşılaştırma satırlarını HTML tablo öğelerine çevir.
def _table(rows):
    return pd.DataFrame(rows).round(4).to_html(index=False, escape=True, na_rep='—')


# Ürün katkısı bulgularını, tabloları ve varsa senaryo bölümünü göster.
def render_contribution(report, unit, partition):
    heading = '<div lang="tr" data-product-contribution><h3>Ürün kârlılığı ve aylık fark</h3>'
    if report['status'] != 'ok':
        return heading + f'<p class="warning">{escape(report["message"])}</p></div>'
    calculated = report['basis'] == 'calculated_contribution'
    amount = 'hesaplanan katkı' if calculated else 'dosyadaki kâr'
    total_label = 'Toplam katkı' if calculated else 'Toplam kâr'
    product_metric = 'katkı' if calculated else 'kâr'
    margin_numerator = 'toplam katkı' if calculated else 'toplam kâr'
    a, b = report['baseline'], report['current']
    periods = report['periods']
    chunks = [heading, f'<p>Hesaplama temeli {amount}. Para birimi {escape(unit)}.</p>',
              f'<p>Önceki dönem {periods["baseline_start"]} – {periods["baseline_end"]}. '
              f'Güncel dönem {periods["current_start"]} – {periods["current_end"]}.</p>',
              f'<p><strong>Aylık fark {report["change"]:+,.2f} {escape(unit)}</strong></p>',
              _table([{'Ölçü': total_label if key == 'result' else LABELS[key],
                       'Önceki': a[key], 'Güncel': b[key]} for key in a]),
              f'<p>Kâr marjı (%) = {margin_numerator} ÷ net satış × 100.</p>']
    if 'net_unit_price' in a:
        chunks.append('<p>Gerçekleşen birim satış tutarı = toplam net satış ÷ toplam net adet.</p>')
    for warning in report['warnings']:
        chunks.append(f'<p class="warning">{escape(warning)}</p>')
    if calculated:
        chunks.append('<p>Toplam katkı = net satış − ürün maliyeti − komisyon ücreti − kargo ücreti. '
                      'Sipariş gideri dağıtımı mutlak satış tutarıyla orantılıdır. Tüm satış tutarları sıfırsa eşit dağıtılır. '
                      'Kalemlerin etkisi hesap farkını açıklar. Ticari nedenleri sipariş ve tarife kayıtlarıyla doğrulayın.</p>')
    chunks.append('<div class="scroll" style="max-height:24rem" tabindex="0" aria-label="Ürün farkları">'
                  f'<table><thead><tr><th>Ürün</th><th>Önceki {product_metric}</th>'
                  f'<th>Güncel {product_metric}</th><th>{product_metric.capitalize()} farkı</th>'
                  '</tr></thead><tbody>')
    for index, row in enumerate(report['products']):
        target = f'product-contribution-{partition}-{index}'
        chunks.append(f'<tr><td><a data-product-detail href="#{target}">{escape(row["product"])}</a></td>'
                      f'<td>{row["baseline"]["result"]:,.2f}</td><td>{row["current"]["result"]:,.2f}</td>'
                      f'<td>{row["change"]:+,.2f}</td></tr>')
    chunks.append('</tbody></table></div>')
    has_scenario = False
    for index, row in enumerate(report['products']):
        target = f'product-contribution-{partition}-{index}'
        chunks.append(f'<details id="{target}"><summary>{escape(row["product"])} · '
                      f'{row["change"]:+,.2f} {escape(unit)}</summary>')
        chunks.append('<h4>Satış adedi ve birim tutar etkileri</h4>')
        chunks.append(_table([{'Kalem': LABELS[key], 'Farka etkisi': value} for key, value in row['effects'].items()]))
        driver = min(row['effects'], key=row['effects'].get)
        if row['effects'][driver] < 0 and driver in CHECKS:
            chunks.append(f'<p>En büyük olumsuz etki {LABELS[driver]} '
                          f'({row["effects"][driver]:+,.2f} {escape(unit)}). {CHECKS[driver]}</p>')
        if 'components' in row:
            chunks.append('<h4>Gelir ve gider toplamlarının farka etkisi</h4>')
            chunks.append(_table([{'Kalem': LABELS[key], 'Farka etkisi': value} for key, value in row['components'].items()]))
        if calculated and row['status'] == 'comparable':
            a, b = row['baseline'], row['current']
            unit_rows = [{'Kalem': LABELS['net_unit_price'], 'Önceki': a['net_unit_price'],
                          'Güncel': b['net_unit_price']}]
            unit_rows.extend({'Kalem': LABELS[key], 'Önceki': a[key] / a['quantity'],
                              'Güncel': b[key] / b['quantity']}
                             for key in ('product_cost', 'commission', 'shipping_cost'))
            unit_rows.append({'Kalem': 'Gerçekleşen komisyon / satış (%)',
                              'Önceki': 100 * a['commission'] / a['sales'] if a['sales'] > 0 else None,
                              'Güncel': 100 * b['commission'] / b['sales'] if b['sales'] > 0 else None})
            chunks.append('<h4>Birim tutarlar ve gerçekleşen komisyon oranı</h4>')
            chunks.append(_table(unit_rows))
        orders = pd.DataFrame(row['orders']).rename(columns=LABELS)
        if 'Tarih' in orders:
            orders['Tarih'] = orders['Tarih'].str.slice(0, 10)
        chunks.append('<h4>Sipariş kalemleri</h4><div class="scroll">')
        chunks.append(orders.round(4).to_html(index=False, escape=True, na_rep='—'))
        chunks.append('</div>')
        if 'scenario' in row:
            chunks.append(_scenario_form(row['scenario'], unit))
            has_scenario = True
        chunks.append('</details>')
    if has_scenario:
        chunks.append(f'<script>{SCENARIO_SCRIPT}</script>')
    chunks.append("""<script>
    document.querySelectorAll('[data-product-detail]').forEach(link => {
        link.onclick = () => {
            document.getElementById(link.hash.slice(1)).open = true;
        };
    });
    </script>""")
    chunks.append('</div>')
    return ''.join(chunks)


# HTML raporuna kullanıcı girdisiyle hesaplanan senaryo formunu ekle.
def _scenario_form(values, unit):
    fields = {'price': 'İndirim öncesi senaryo fiyatı / adet', 'discount_percent': 'İndirim (%)',
              'quantity': 'Beklenen satış adedi', 'product_cost': 'Ürün maliyeti / adet',
              'commission': 'Komisyon ücreti veya oranı', 'shipping_cost': 'Kargo ücreti / adet',
              'target': 'Hedef toplam katkı'}
    chunks = ['<form data-contribution-scenario><fieldset><legend>Müdahale senaryosu</legend>',
              f'<p>Parasal alanlar {escape(unit)}. Ayrı liste fiyatı doğrulanmadığında fiyat alanı '
              'güncel net birim satışla başlar ve yeni indirim bu tutara uygulanır. Komisyon biçimini '
              'değiştirirken değerini de seçtiğiniz birime göre girin.</p>']
    for name, label in fields.items():
        constraints = ' min="0"' if name in ('quantity', 'price', 'discount_percent') else ''
        step = '1' if name == 'quantity' else 'any'
        chunks.append(f'<label>{label} <input type="number" name="{name}" required step="{step}"'
                      f'{constraints} value="{values[name]:.15g}"></label> ')
    chunks.append('<label>Komisyon biçimi <select name="commission_mode"><option value="amount">Birim tutar</option>'
                  '<option value="rate">Net satış yüzdesi</option></select></label> '
                  '<button type="submit">Hesapla</button><p><output aria-live="polite"></output></p>'
                  '</fieldset></form>')
    return ''.join(chunks)


# Rapor tarayıcıda açıldığında senaryo formundaki değişiklikleri işleyen JavaScript.
SCENARIO_SCRIPT = """
document.querySelectorAll('[data-contribution-scenario]').forEach(form => {
    if (form.dataset.initialized) return;
    form.dataset.initialized = 'true';
    const output = form.querySelector('output');
    const number = name => form.elements[name].valueAsNumber;
    const money = value => new Intl.NumberFormat('tr-TR', {
        minimumFractionDigits: 2, maximumFractionDigits: 2
    }).format(value);
    function calculate(event) {
        if (event) event.preventDefault();
        const price = number('price');
        const discount = number('discount_percent');
        const quantity = number('quantity');
        const cost = number('product_cost');
        const commission = number('commission');
        const shipping = number('shipping_cost');
        const target = number('target');
        const rate = form.elements.commission_mode.value === 'rate';
        if (![price, discount, quantity, cost, commission, shipping, target].every(Number.isFinite) ||
            price < 0 || discount < 0 || discount > 100 || quantity < 0 || !Number.isSafeInteger(quantity) ||
            (rate && (commission < 0 || commission > 100))) {
            output.textContent = 'Geçerli bir adet ve tutar girin. Yüzdeler 0–100 aralığında olmalı.';
            return;
        }
        const net = price * (1 - discount / 100);
        const unit = net - cost - (rate ? net * commission / 100 : commission) - shipping;
        const total = unit * quantity;
        if (![unit, total].every(Number.isFinite)) {
            output.textContent = 'Girilen tutarlar hesaplama aralığını aşıyor.';
            return;
        }
        let threshold = 'Hedef pozitif bir adet artışıyla karşılanamıyor.';
        if (target <= 0) {
            threshold = 'Sıfır adet bu hedefi karşılar.';
        } else if (unit > 0) {
            const ratio = target / unit;
            const nearest = Math.round(ratio);
            const tolerance = Number.EPSILON * Math.abs(ratio) * 8;
            const needed = Math.max(1, Math.abs(ratio - nearest) <= tolerance ? nearest : Math.ceil(ratio));
            threshold = Number.isSafeInteger(needed)
                ? 'Hedef için en az ' + needed.toLocaleString('tr-TR') + ' adet gerekir.'
                : 'Hedef için gerekli adet hesaplama aralığını aşıyor.';
        }
        output.textContent = 'Adet başına katkı ' + money(unit) + '. Beklenen toplam ' + money(total) + '. ' + threshold;
    }
    form.addEventListener('submit', calculate);
    calculate();
});
"""
