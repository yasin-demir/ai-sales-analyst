"""Soru ekranını uydurma verili bir mağazayla aç: gerçek API, gerçek model, uydurma Trendyol dosyaları.

    .venv/Scripts/python.exe -m tools.question_screen        → http://127.0.0.1:8770/deneme

/deneme yalnızca bu araçta vardır: hazır mağazanın token'ını tarayıcıya verir ve soru ekranına geçer.
Dosyalar geçici klasörde üretilir, program kapanınca silinir. OpenRouter anahtarı .env'den okunur.
"""
from datetime import datetime, timedelta
import json
from pathlib import Path
import random
import tempfile

from fastapi.responses import HTMLResponse
from openpyxl import Workbook
import uvicorn

from src.api import create_app

PORT = 8770
MONTHS = 4  # içinde bulunulan ay ve önceki üç ay
STATEMENT_HEADER = ['İşlem Tarihi', 'Kalem No/Fatura No', 'Ülke', 'Barkod', 'Fiş Türü', 'Dekont NO', 'Açıklama', 'Borç',
                    'Alacak', 'Sipariş No', 'Ödeme Numarası', 'Vade Tarihi',
                    'Komisyon/Yurt Dışı Stok Destek Bedeli Faturası No', 'Sipariş Tarihi', 'Şirket']
PRODUCT_HEADER = ['Partner ID', 'Barkod', 'Komisyon Oranı', 'Model Kodu', 'Ürün Rengi', 'Beden', 'Boyut/Ebat', 'Cinsiyet',
                  'Marka', 'Kategori İsmi', 'Tedarikçi Stok Kodu', 'Ürün Adı', 'Ürün Açıklaması', 'KDV Oranı', 'Durum']
PRODUCTS = [('DNM-1', 'Deri Sandalet', 900), ('DNM-2', 'Spor Ayakkabı', 1400), ('DNM-3', 'Kışlık Bot', 1900),
            ('DNM-4', 'Ev Terliği', 350), ('DNM-5', 'Topuklu Ayakkabı', 1100)]


def _row(day, label, debit=0, credit=0, order='-', barcode=None, order_day=None):
    due = (day + timedelta(days=28)).strftime('%d.%m.%Y 00:00')
    return [day, '-', 'Türkiye', barcode, label, '-', 'uydurma satır', debit, credit, order, '-', due, '-', order_day,
            'Uydurma Mağaza']


def statement_rows(today, seed=11):
    """Dört ayın uydurma hareketleri: her gün 1-4 satış, yaklaşık yüzde 12 iade, her haftanın faturaları ve ödemesi."""
    rnd = random.Random(seed)
    year, month = divmod(today.year * 12 + today.month - 1 - (MONTHS - 1), 12)
    day, end = datetime(year, month + 1, 1, 10), datetime(today.year, today.month, today.day)
    rows, week, order = [], [], 10 ** 9
    while day < end:
        for _ in range(rnd.randint(1, 4)):
            code, _, price = rnd.choice(PRODUCTS)
            order += 1
            rows.append(_row(day, 'Satış', credit=price, order=str(order), barcode=code, order_day=day))
            week.append(price)
            back = day + timedelta(days=rnd.randint(4, 12))
            if rnd.random() < 0.12 and back < end:
                rows.append(_row(back, 'İade', debit=price, order=str(order), barcode=code, order_day=day))
        if day.weekday() == 6:
            sold = sum(week)
            rows += [_row(day, 'Komisyon Faturası', debit=round(sold * 0.2, 2)),
                     _row(day, 'Kargo Fatura', debit=len(week) * 85),
                     _row(day, 'Platform Hizmet Bedeli', debit=len(week) * 10),
                     _row(day, 'E-ticaret Stopajı', debit=round(sold * 0.01, 2)),
                     _row(day, 'Ödeme', debit=round(sold * 0.5, 2))]
            week = []
        day += timedelta(days=1)
    return sorted(rows, key=lambda values: values[0])


def product_rows():
    return [['1', code, '20', f'MODEL-{code}', 'Siyah', '38', None, 'Kadın', 'Uydurma', 'Ayakkabı', code, name,
             'uydurma ürün', '10', None] for code, name, _ in PRODUCTS]


def _workbook(path, header, rows):
    book = Workbook()
    for values in [header, *rows]:
        book.active.append(values)
    book.save(path)
    return path


def load_store(app, folder, today):
    """Uydurma dosyaları API'nin kendi yükleme yolundan geçir; mağazanın token'ını döndür."""
    service = app.state.datasets
    token = service.sessions.issue().access_token
    context = service.sessions.authenticate(token)
    for name, header, rows in (('ekstre', STATEMENT_HEADER, statement_rows(today)),
                               ('urunler', PRODUCT_HEADER, product_rows())):
        with _workbook(folder / f'{name}.xlsx', header, rows).open('rb') as stream:
            status = service.trendyol.add(context, stream)
    if status.status != 'ready':
        raise RuntimeError(f'Sample store is not ready: {status.status}')
    return token


def add_entry(app, token):
    @app.get('/deneme', include_in_schema=False)
    def entry():
        return HTMLResponse(f"<!DOCTYPE html><meta charset='utf-8'><script>localStorage.setItem('luma-token', "
                            f"{json.dumps(token)}); location.replace('/');</script>")


def main():
    with tempfile.TemporaryDirectory(prefix='luma_ekran_', ignore_cleanup_errors=True) as name:
        folder = Path(name)
        app = create_app(folder / 'store')
        add_entry(app, load_store(app, folder, datetime.now()))
        print(f'http://127.0.0.1:{PORT}/deneme', flush=True)
        uvicorn.run(app, host='127.0.0.1', port=PORT, workers=1, log_level='warning')


if __name__ == '__main__':
    main()
