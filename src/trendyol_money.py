"""Eline geçen para: ekstre hareketlerinden (ve varsa sipariş dosyasından) mağaza ve ürün hesabı.

Eline geçen para = satış − iade − indirim − kesintiler − stopaj (+ diğer kalemler). Tarih esası İşlem Tarihi: para
sorusu ekstre ve banka ödemeleriyle aynı aya düşer (karar 14 Aralık). Trendyol'un banka ödemeleri ('payout') bu
hesaba girmez: ekstrede önceki yıldan devir yok, ödemelerden bakiye çıkarılamaz.

İki hesap:
  store_money(movements)                     mağaza toplamı, ay ay ve kalem kalem; hepsi ekstreden, kesin.
  product_money(movements, order_lines=None) ürün başına satış, iade, indirim, komisyon, gidiş ve iade kargosu.

Ürün hesabının kararları (14 Aralık):
  - Komisyon: sipariş dosyasında satırı olan satış için gerçek komisyon (tutar × oran); iade edilince geri alınır
    (iadenin ayında). Sipariş dosyası olmayan aylarda o ayın ekstre komisyonu ürünlere net satış (satış − iade) payıyla
    bölünür: "tahmini".
  - Gidiş kargosu: sipariş dosyasındaki paket kargosu (satırlara payıyla bölünmüş). İade kargosu: aynı paketin gidiş
    kargosu kadar, iadenin ayında, her zaman "tahmini". Sipariş dosyası olmayan (ya da kargosu henüz faturalanmamış)
    satırlarda o ayın kalan ekstre kargosu satış ve iade tutarı payıyla bölünür: "tahmini".
  - Aynı ayda kesin ve tahmini satır birlikteyse (ör. Haziran'da Mayıs siparişinin iadesi, faturalanmamış paket)
    tahmini satıra o ayın kesin oranı (TL başına komisyon / kargo) uygulanır; ayın farkı birkaç satıra yüklenmez.
  - Kesin satırların ayında kargo faturalarının siparişlere bağlanamayan kısmı ürünlere dağıtılmaz; mağaza
    toplamında ayrı satırdır (`ProductMoney.unassigned_shipping`).
  - Mağaza geneli kesintiler (platform hizmet, reklam, ceza, uluslararası), stopaj ve diğer kalemler ürünlere
    dağıtılmaz (`ProductMoney.store_only`).
  - Ürünlerin kesin komisyon toplamı ekstreden biraz farklı olabilir: sipariş dosyasındaki son siparişlerin komisyonu
    ekstreye henüz faturalanmamış ya da bir sonraki aya düşmüş olabilir. Mağaza toplamı her zaman ekstreden.
"""
from dataclasses import dataclass, field

import pandas as pd


# Mağaza tablosunun kalemleri, gösterim sırasıyla. Anahtar: (kind, fee_type).
STORE_ITEMS = {
    'sales': ('sale', None),
    'returns': ('return', None),
    'discounts': ('discount', None),
    'commission': ('fee', 'commission'),
    'shipping': ('fee', 'shipping'),
    'service': ('fee', 'service'),
    'advertising': ('fee', 'advertising'),
    'penalty': ('fee', 'penalty'),
    'international': ('fee', 'international'),
    'other': ('other', None),
}
# Ürün tablosunun kalemleri, gösterim sırasıyla.
PRODUCT_ITEMS = ('sales', 'returns', 'discounts', 'commission', 'shipping', 'return_shipping')
STORE_ONLY_FEES = ('service', 'advertising', 'penalty', 'international')


@dataclass
class StoreMoney:
    # Satır = ay (Period 'M'); sütunlar = STORE_ITEMS, 'before_tax', 'tax', 'net'. Tutarlar TL, eksi = çıkan.
    months: pd.DataFrame
    # Aynı sütunlar, bütün dönem.
    total: dict
    # 'Diğer' satırının açılımı: Fiş Türü → tutar. Toplamı 0 olan türler (Virman) gizli.
    other_items: dict = field(default_factory=dict)
    # Hesaba girmeyen Trendyol banka ödemeleri (bilgi için).
    payouts: float = 0.0


@dataclass
class ProductMoney:
    # Satır = ürün (barkod ya da model); sütunlar = PRODUCT_ITEMS, 'net', 'estimated' (net'in tahmini kısmı).
    products: pd.DataFrame
    # Hareket düzeyi: group, date, item, amount, estimated, source. Cevapta ay ay açılım için. source: satış ve iade
    # satırında hareketin indeksi (adedi ve satış günü oradan bulunur), öbür kalemlerde boş.
    lines: pd.DataFrame
    # Kesin aylarda siparişlere bağlanamayan kargo faturası (eksi = siparişlere bağlanmamış gider).
    unassigned_shipping: float = 0.0
    # Ürünlere dağıtılmayan mağaza kalemleri: service, advertising, penalty, international, other, tax, ve
    # barkodsuz indirimler ('discounts').
    store_only: dict = field(default_factory=dict)


def _item_keys(movements):
    """Her hareketin mağaza kalemi (STORE_ITEMS anahtarı), 'tax', 'payout' ya da tanınmayan fee_type için 'other'."""
    lookup = {value: key for key, value in STORE_ITEMS.items()}
    keys = [lookup.get((kind, None if pd.isna(fee) else fee)) for kind, fee in zip(movements['kind'],
                                                                                 movements['fee_type'])]
    keys = pd.Series(keys, index=movements.index, dtype=object)
    keys[movements['kind'] == 'tax'] = 'tax'
    keys[movements['kind'] == 'payout'] = 'payout'
    return keys.fillna('other')


def _period(movements, start=None, end=None):
    """İşlem Tarihi'ne göre [start, end] (gün dahil) aralığı."""
    mask = pd.Series(True, index=movements.index)
    if start is not None:
        mask &= movements['date'] >= pd.Timestamp(start)
    if end is not None:
        mask &= movements['date'] <= pd.Timestamp(end)
    return movements[mask]


def store_money(movements, start=None, end=None):
    """Mağazanın eline geçen parası, ay ay ve kalem kalem (İşlem Tarihi esası)."""
    movements = _period(movements, start, end)
    keys = _item_keys(movements)
    months = movements['date'].dt.to_period('M')
    payouts = round(float(movements.loc[keys == 'payout', 'amount'].sum()), 2)
    counted = keys != 'payout'
    table = (movements[counted].groupby([months[counted], keys[counted]])['amount'].sum()
             .unstack(fill_value=0.0)
             .reindex(columns=[*STORE_ITEMS, 'tax'], fill_value=0.0))
    table.index.name = 'month'
    table.columns.name = None
    table['before_tax'] = table[list(STORE_ITEMS)].sum(axis=1)
    table['net'] = table['before_tax'] + table['tax']
    table = table[[*STORE_ITEMS, 'before_tax', 'tax', 'net']].round(2)
    total = {column: round(float(table[column].sum()), 2) for column in table.columns}

    other = movements[keys == 'other'].groupby('source_label')['amount'].sum().round(2)
    other_items = {label: float(amount) for label, amount in other.sort_values().items() if amount != 0}
    return StoreMoney(months=table, total=total, other_items=other_items, payouts=payouts)


def _line_costs(movements, order_lines):
    """Satış ve iade hareketlerine sipariş dosyasından kesin komisyon ve kargo ekle (eksi = gider).

    Anahtar (sipariş no, barkod). Aynı anahtarlı birden çok satış hareketi varsa tutar payıyla bölünür. İade hareketi
    Faturalanacak Tutar'a oranı kadar (en fazla tamamı) komisyonu geri alır ve o kadar iade kargosu doğurur.
    """
    rows = movements[movements['kind'].isin(['sale', 'return'])].copy()
    rows['commission'] = float('nan')
    rows['shipping'] = float('nan')
    if order_lines is None or rows.empty:
        return rows
    key = ['order_id', 'product_code']
    per_key = order_lines.groupby(key)[['commission', 'shipping', 'billed_amount']].sum(min_count=1)
    joined = rows.join(per_key.add_suffix('_order'), on=key)
    sale = rows['kind'] == 'sale'
    sold = rows['amount'].where(sale, 0.0).groupby([rows[name] for name in key], dropna=False).transform('sum')
    base = joined['billed_amount_order'].where(joined['billed_amount_order'] > 0, sold)
    share = (rows['amount'] / sold).where(sale, rows['amount'].abs() / base).clip(upper=1.0)
    sign = sale.map({True: -1.0, False: 1.0})   # satış komisyonu öder, iade geri alır
    rows['commission'] = (sign * joined['commission_order'] * share).round(2)
    rows['shipping'] = (-joined['shipping_order'] * share).round(2)    # gidiş de iade de gider
    return rows


def _spread(pool, weights):
    """`pool` tutarını pozitif ağırlıklar payıyla böl; ağırlık yoksa sıfır."""
    weights = weights.clip(lower=0)
    total = weights.sum()
    if total <= 0 or pool == 0:
        return weights * 0.0
    return (pool * weights / total).round(2)


def _rate(costs, amounts):
    """Kesin satırlardan TL başına oran: |toplam gider| / |toplam tutar| (0 tutarda 0)."""
    base = amounts.abs().sum()
    return float(costs.abs().sum() / base) if base else 0.0


def product_money(movements, order_lines=None, start=None, end=None, by='product_code'):
    """Ürün başına eline geçen para (mağaza geneli kalemler hariç).

    `by='model_code'` için hareketlerde model_code sütunu olmalı (`attach_products` ekler); ürün listesinde olmayan
    barkod kendi barkoduyla ayrı satır olur. Tahmin havuzları bütün aylar üzerinden kurulur, dönem filtresi en sonda
    uygulanır.
    """
    if by not in movements.columns:
        raise ValueError(f"Hareketlerde '{by}' sütunu yok (ürün listesini eşleştirin).")
    keys = _item_keys(movements)
    month = movements['date'].dt.to_period('M')
    group = movements[by].fillna(movements['product_code'])
    rows = _line_costs(movements, order_lines)
    rows['month'] = month[rows.index]
    rows['group'] = group[rows.index]
    rows = rows[rows['group'].notna()]
    lines = []

    def add(frame, item, amounts, estimated, source=None):
        part = pd.DataFrame({'group': frame['group'], 'date': frame['date'], 'item': item,
                             'amount': amounts, 'estimated': estimated, 'source': source})
        lines.append(part[part['amount'] != 0])

    sale, refund = rows[rows['kind'] == 'sale'], rows[rows['kind'] == 'return']
    add(sale, 'sales', sale['amount'], False, sale.index)
    add(refund, 'returns', refund['amount'], False, refund.index)
    discounts = movements[(keys == 'discounts') & group.notna()]
    add(discounts.assign(group=group[discounts.index]), 'discounts', discounts['amount'], False)

    # Kesin komisyon ve gidiş kargosu (sipariş dosyasından). İade kargosu her zaman tahmini.
    exact = rows[rows['commission'].notna()]
    add(exact, 'commission', exact['commission'], False)
    exact = rows[rows['shipping'].notna()]
    add(exact[exact['kind'] == 'sale'], 'shipping', exact.loc[exact['kind'] == 'sale', 'shipping'], False)
    add(exact[exact['kind'] == 'return'], 'return_shipping', exact.loc[exact['kind'] == 'return', 'shipping'],
        True)

    # Tahmini kısım, ay ay. Ayda kesin satır yoksa (sipariş dosyası öncesi) ayın ekstre toplamı ürünlere bölünür:
    # komisyon net satış payıyla, kargo satış ve iade tutarı payıyla. Kesin satır varsa tahmini satırlara aynı ayın
    # kesin oranı (TL başına komisyon / kargo) uygulanır; kalan kargo farkı siparişlere bağlanamayan kargodur.
    ledger_commission = movements[keys == 'commission'].groupby(month)['amount'].sum()
    ledger_shipping = movements[keys == 'shipping'].groupby(month)['amount'].sum()
    unassigned = {}
    for period in sorted(set(rows['month']) | set(ledger_shipping.index)):
        in_month = rows[rows['month'] == period]
        is_sale = in_month['kind'] == 'sale'

        guess = in_month[in_month['commission'].isna()]
        known = in_month[in_month['commission'].notna()]
        if not guess.empty:
            if known.empty:
                net = guess.groupby('group')['amount'].sum()        # net satış = satış + (eksi) iade
                shares = _spread(min(ledger_commission.get(period, 0.0), 0.0), net)
                last_day = guess.groupby('group')['date'].max()
                add(pd.DataFrame({'group': shares.index, 'date': last_day[shares.index].values}), 'commission',
                    shares.values, True)
            else:
                rate = _rate(known['commission'], known['amount'])  # satışta eksi, iadede artı
                add(guess, 'commission', (-rate * guess['amount']).round(2), True)

        guess = in_month[in_month['shipping'].isna()]
        known = in_month[in_month['shipping'].notna()]
        pool = ledger_shipping.get(period, 0.0) - known['shipping'].sum()
        if guess.empty:
            unassigned[period] = pool
            continue
        if known.empty:
            shares = _spread(min(pool, 0.0), guess['amount'].abs())
        else:
            shares = (-_rate(known['shipping'], known['amount'].abs()) * guess['amount'].abs()).round(2)
            unassigned[period] = pool - shares.sum()
        add(guess, 'shipping', shares.where(guess['kind'] == 'sale', 0.0), True)
        add(guess, 'return_shipping', shares.where(guess['kind'] == 'return', 0.0), True)

    columns = ['group', 'date', 'item', 'amount', 'estimated', 'source']
    lines = pd.concat(lines, ignore_index=True)[columns] if lines else pd.DataFrame(columns=columns)
    lines = _period(lines, start, end).reset_index(drop=True)
    lines['amount'] = lines['amount'].astype(float)
    lines['estimated'] = lines['estimated'].astype(bool)

    table = (lines.groupby(['group', 'item'])['amount'].sum().unstack(fill_value=0.0)
             .reindex(columns=list(PRODUCT_ITEMS), fill_value=0.0))
    table['net'] = table.sum(axis=1)
    table['estimated'] = (lines[lines['estimated']].groupby('group')['amount'].sum()
                          .reindex(table.index, fill_value=0.0))
    table = table.round(2).sort_values('net', ascending=False)
    table.index.name = by
    table.columns.name = None

    first = pd.Timestamp(start).to_period('M') if start is not None else None
    last = pd.Timestamp(end).to_period('M') if end is not None else None
    unassigned_total = sum(amount for period, amount in unassigned.items()
                           if (first is None or period >= first) and (last is None or period <= last))
    in_period = _period(movements.assign(_key=keys, _group=group), start, end)
    store_only = {name: round(float(in_period.loc[in_period['_key'] == name, 'amount'].sum()), 2)
                  for name in (*STORE_ONLY_FEES, 'other', 'tax')}
    loose = in_period[(in_period['_key'] == 'discounts') & in_period['_group'].isna()]
    store_only['discounts'] = round(float(loose['amount'].sum()), 2)
    return ProductMoney(products=table, lines=lines, unassigned_shipping=round(unassigned_total, 2),
                        store_only=store_only)
