"""Tek bir satılan ürünün kârını bulur: hakediş + stopaj − satış gününde geçerli alış fiyatı."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class Sale:
    """Bir satır = bir adet ürün; ekstre de her adedi ayrı satırda yazar."""
    barcode: str
    day: date
    # Komisyon, kargo ve stopaj düştükten sonra satıcıya kalan. İadede eksi olabilir (satıcıda kalan kargo gibi).
    payout: Decimal
    # Hakedişten kesilen stopaj, artı sayı olarak. Yıl sonunda vergiden düşüldüğü için kârda gider sayılmaz.
    withholding: Decimal = Decimal(0)
    returned: bool = False


@dataclass(frozen=True)
class SaleProfit:
    # Alış fiyatı girilmemişse ikisi de None: eksik fiyat 0 sayılmaz, satıcıya sorulur.
    cost: Decimal | None
    profit: Decimal | None
    # True ise satış ilk fiyattan önce yapılmış; ilk fiyat varsayım olarak kullanıldı.
    price_assumed: bool = False
    # True ise ürünün sağlam döndüğü varsayıldı ve alış fiyatı düşülmedi.
    return_assumed_intact: bool = False


# Kuruş hatası olmasın diye ondalıklı (float) tutarı reddet, geçerli tutarı Decimal yap.
def _money(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)) or not Decimal(value).is_finite():
        raise ValueError(f'{name} must be a finite Decimal or an integer.')
    return Decimal(value)


# Satışın kârını hesapla. `prices`, o günün alış fiyatını veren PurchasePriceStore'dur.
def sale_profit(prices, seller_id, sale):
    withholding = _money(sale.withholding, 'Withholding')
    if withholding < 0:
        raise ValueError('Withholding must not be negative.')
    income = _money(sale.payout, 'Payout') + withholding

    # İade edilen ürün rafa döndü: alış fiyatı gider değildir, bu yüzden fiyatı aramaya da gerek yok.
    if sale.returned:
        return SaleProfit(cost=Decimal(0), profit=income, return_assumed_intact=True)

    price = prices.price_on(seller_id, sale.barcode, sale.day)
    if price is None:
        return SaleProfit(cost=None, profit=None)
    return SaleProfit(cost=price.amount, profit=income - price.amount, price_assumed=price.assumed)
