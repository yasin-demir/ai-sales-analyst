"""Windows-only UI construction/settings checks; dialogs and browser are not opened."""
import sys
import tempfile
import time
from pathlib import Path
import unittest
from unittest.mock import patch

@unittest.skipUnless(sys.platform=='win32','Desktop smoke checks require Windows with Tk')
class DesktopTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from src.app import SalesApp
        self.root=tk.Tk();self.root.withdraw();self.app=SalesApp(self.root)
    def tearDown(self):self.root.destroy()
    def test_human_readable_defaults_and_review_reset(self):
        settings=self.app.gather()
        self.assertEqual(settings.date_format,'%Y-%m-%d');self.assertEqual(settings.discount_unit,'fraction')
        self.assertEqual(settings.invalid_rows,'stop')
        self.app.reviewed.set(True);self.app.settings['decimal'].set(',')
        self.assertFalse(self.app.reviewed.get())
    def test_mapping_change_invalidates_review(self):
        self.app.reviewed.set(True);self.app.mapping['sales'][0].set('Revenue')
        self.assertFalse(self.app.reviewed.get())
    def test_loading_mapping_does_not_add_unreviewed_suggestions(self):
        from src.importing import ImportConfig
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'data.csv';source.write_text('Sales,Profit\n10,2\n',encoding='utf-8')
            mapping=root/'mapping.json';ImportConfig(mapping={'sales':'Sales'},mapping_reviewed=True).save(mapping)
            self.app.source=source
            with patch('src.app.filedialog.askopenfilename',return_value=str(mapping)):
                self.app.load_config()
            self.assertEqual(self.app.gather().mapping,{'sales':'Sales'})
            self.assertTrue(self.app.reviewed.get());self.assertEqual(self.app.mapping['profit'][0].get(),'')

    def wait_for_file(self):
        deadline=time.monotonic()+15
        while self.app.busy and time.monotonic()<deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertFalse(self.app.busy)

    def test_file_selection_opens_report_with_turkish_headers_and_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            source=root/'sales.csv'
            source.write_text('Tarih;Net Satış;Kâr;Ürün;Adet\n31/01/2026;1.200,50;200,25;Masa;3\n',encoding='utf-8')
            with patch('src.app.filedialog.askopenfilename',return_value=str(source)), \
                 patch('src.app.filedialog.asksaveasfilename') as save_dialog, \
                 patch('src.app.Path.home',return_value=root), \
                 patch('src.app.webbrowser.open') as browser:
                self.app.choose_file()
                self.wait_for_file()
                save_dialog.assert_not_called()
                report,=root.glob('AI Sales Analyst/Raporlar/*.html')
                browser.assert_called_once_with(report.resolve().as_uri())
            html=report.read_text(encoding='utf-8')
            self.assertLess(html.index('<h2>Ne sattık?</h2>'),html.index('Data readiness'))
            self.assertIn('<td>Masa</td><td>1.200,50</td><td>3</td>',html)
            self.assertIn('31.01.2026–31.01.2026',html)
            self.assertEqual(self.app.mapping['sales'][0].get(),'Net Satış')
            self.assertFalse(self.app.advanced.winfo_manager())

    def test_ambiguous_sales_header_opens_settings_instead_of_report(self):
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'sales.csv'
            source.write_text('Net Satış,Ciro,Kâr\n1200,1400,200\n',encoding='utf-8')
            with patch('src.app.filedialog.askopenfilename',return_value=str(source)), \
                 patch('src.app.webbrowser.open') as browser:
                self.app.choose_file()
                self.wait_for_file()
                browser.assert_not_called()
            self.assertEqual(self.app.mapping['sales'][0].get(),'')
            self.assertEqual(self.app.mapping['profit'][0].get(),'Kâr')
            self.assertIn('Satış tutarı sütununu seçin',self.app.status.cget('text'))
            self.assertEqual(self.app.advanced.winfo_manager(),'pack')

    def test_numeric_excel_cells_keep_native_values(self):
        from datetime import date
        from openpyxl import Workbook
        from src.app import DATE_CHOICES
        from src.importing import prepare,read_desktop_input,suggest_desktop_config

        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'sales.xlsx'
            book=Workbook()
            book.active.append(['Net Satış','Tarih'])
            book.active.append([1234.5,date(2026,4,3)])
            book.save(source)
            raw,config=read_desktop_input(source)
            config,question=suggest_desktop_config(raw,config,DATE_CHOICES.values())
        self.assertEqual(question,'')
        prepared=prepare(raw,config)
        self.assertEqual(prepared['status'],'ready')
        self.assertEqual(prepared['frame']['sales'].tolist(),[1234.5])
        self.assertEqual(prepared['frame']['date'].dt.date.tolist(),[date(2026,4,3)])

    def test_windows_csv_encoding_that_both_code_pages_decode_identically(self):
        from src.importing import read_desktop_input

        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'sales.csv'
            source.write_text('Sales,Product Name\n100,Café\n',encoding='cp1252')
            raw,config=read_desktop_input(source)
        self.assertEqual(config.encoding,'cp1252')
        self.assertEqual(raw['Product Name'].tolist(),['Café'])

    def test_expense_profile_and_order_preview(self):
        from src.app import FEE_CHOICES
        examples=Path(__file__).resolve().parents[1]/'examples'
        self.app.source=examples/'pilot_profitability.csv'
        with patch('src.app.filedialog.askopenfilename',
                   return_value=str(examples/'pilot_profitability_mapping.json')):
            self.app.load_config()
        self.assertTrue(self.app.reviewed.get())
        self.assertEqual(self.app.checked_config().contribution['shipping_cost'],'order_repeated')
        with patch('src.app.messagebox.showerror') as error:
            self.app.preview_expenses()
        error.assert_not_called()
        preview=self.app.preview_text.get('1.0','end')
        self.assertIn('SYN-100',preview)
        self.assertIn('hesaba alınan 3000.00',preview)
        self.assertIn('hesaba alınan 4500.00',preview)
        self.app.expense_modes['shipping_cost'].set(next(label for label,mode in FEE_CHOICES.items() if mode=='line'))
        self.assertFalse(self.app.reviewed.get())

if __name__=='__main__':unittest.main()
