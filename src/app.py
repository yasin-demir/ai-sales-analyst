"""Dosya seçme, ayarları gözden geçirme ve bilgisayarda rapor oluşturma ekranı."""
from pathlib import Path
from dataclasses import replace
import json
import queue
import threading
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from uuid import uuid4
import webbrowser
from .importing import (ImportConfig,FIELDS,EXPENSE_FIELDS,prepare,read_input,
                        read_desktop_input,suggest_desktop_config,suggest_mapping)
from .contribution import ALLOCATED, prepare_contribution
from .general_reports import write_report
from .questions import AnalysisFilters

# Ekrandaki tarih örneklerini Python’un kullandığı tarih okuma biçimlerine bağla.
DATE_CHOICES={'2026-04-03 (yıl-ay-gün)':'%Y-%m-%d','03/04/2026 (gün/ay/yıl)':'%d/%m/%Y','04/03/2026 (ay/gün/yıl)':'%m/%d/%Y','03.04.2026 (gün.ay.yıl)':'%d.%m.%Y'}
# İndirim sütununun oran veya yüzde olarak geldiğini belirtmek için kullanıcı seçenekleri.
DISCOUNT_CHOICES={'0–1 (örnek: 0.20)':'fraction','0–100 (örnek: %20)':'percent'}
# Sorunlu veri bulunduğunda kullanılacak davranışın ekrandaki adları.
POLICY_CHOICES={'Sorun varsa analizi durdur':'stop','Sorunlu kayıtları raporlayarak dışla':'exclude'}

LABELS={'sales':'Satış tutarı (gerekli)','profit':'Kâr / zarar','date':'İşlem tarihi','product':'Ürün adı',
        'product_id':'Ürün kodu','category':'Kategori','region':'Bölge','order_id':'Sipariş kimliği',
        'quantity':'Miktar','discount':'İndirim oranı','currency':'Para birimi sütunu',
        'product_cost':'Ürün maliyeti','commission':'Komisyon','shipping_cost':'Ödenen kargo',
        'list_price':'Birim liste fiyatı','discount_amount':'Satır indirim tutarı'}

FEE_CHOICES={'Ürün satırı tutarı':'line','Sipariş toplamı (her satırda)':'order_repeated',
             'Sipariş toplamı (tek satırda)':'order_single'}
COST_CHOICES={'Birim maliyet':'unit','Satır maliyeti':'line'}
# Her gider alanına uygun maliyet veya sipariş seçeneği listesini bağla.
EXPENSE_CHOICES={'product_cost':COST_CHOICES,'commission':FEE_CHOICES,'shipping_cost':FEE_CHOICES}

# Tkinter ekranının değerlerini, dosya seçimini ve rapor işlerini bir arada yönetir.
class SalesApp:
    # Ana pencereyi, dosya seçiciyi, eşleme alanlarını ve işlem düğmelerini kur.
    def __init__(self,root):
        self.root=root;root.title('AI Sales Analyst — Yerel veri analizi');root.geometry('1100x850')
        self.report_filters=AnalysisFilters();self.report_comparison=None
        self.source=None;self.config=ImportConfig();self.mapping={};self.events=queue.Queue();self.busy=False
        outer=ttk.Frame(root,padding=15);outer.pack(fill='both',expand=True)
        ttk.Label(outer,text='Dosyanızdan açıklamalı satış raporu',font=('Segoe UI',18,'bold')).pack(anchor='w')
        ttk.Label(outer,text='Bir CSV veya Excel dosyası seçin. Rapor bu bilgisayarda oluşturulur.').pack(anchor='w',pady=(4,12))
        bar=ttk.Frame(outer);bar.pack(fill='x')
        ttk.Button(bar,text='Dosya seç ve raporu aç',command=self.choose_file).pack(side='left')
        self.settings_button=ttk.Button(bar,text='Gelişmiş ayarlar',command=self.toggle_settings)
        self.settings_button.pack(side='left',padx=8)
        self.path_label=ttk.Label(bar,text='Henüz dosya seçilmedi');self.path_label.pack(side='left',padx=10)
        self.status=ttk.Label(outer,wraplength=980);self.status.pack(anchor='w',pady=6)
        self.advanced=ttk.Frame(outer)
        outer=self.advanced
        profile_bar=ttk.Frame(outer);profile_bar.pack(fill='x')
        ttk.Button(profile_bar,text='Ayar yükle',command=self.load_config).pack(side='left')
        ttk.Button(profile_bar,text='Dosyayı mevcut ayarlarla aç',
                   command=lambda:self.choose_file(automatic=False)).pack(side='left',padx=8)
        options=ttk.LabelFrame(outer,text='2. Dosya biçimi',padding=10);options.pack(fill='x',pady=10)
        self.settings={}
        choices={'delimiter':(',', ';', '\t'),'encoding':('utf-8-sig','cp1254','cp1252','latin1'),
                 'decimal':('.',','),'thousands':('Yok',',','.',' '),
                 'date_format':tuple(DATE_CHOICES),
                 'discount_unit':tuple(DISCOUNT_CHOICES),'invalid_rows':tuple(POLICY_CHOICES)}
        titles={'delimiter':'CSV ayırıcı','encoding':'Kodlama','decimal':'Ondalık','thousands':'Binlik ayırıcı',
                'date_format':'Tarih gösterimi','discount_unit':'İndirim gösterimi','invalid_rows':'Sorunlu kayıtlar',
                'currency':'Tek para birimi (isteğe bağlı)','sheet':'Excel sayfa adı / 0 tabanlı sıra'}
        for i,key in enumerate(titles):
            row,col=divmod(i,3);cell=ttk.Frame(options);cell.grid(row=row,column=col,sticky='ew',padx=8,pady=4)
            ttk.Label(cell,text=titles[key]).pack(anchor='w')
            value=getattr(self.config,key)
            if key in ('date_format','discount_unit','invalid_rows'):
                options_map={'date_format':DATE_CHOICES,'discount_unit':DISCOUNT_CHOICES,'invalid_rows':POLICY_CHOICES}[key]
                value=next((label for label,internal in options_map.items() if internal==value),value)
            value='Yok' if key=='thousands' and value is None else ('' if value is None else str(value))
            var=tk.StringVar(value=value);self.settings[key]=var
            widget=ttk.Combobox(cell,textvariable=var,values=choices[key],width=27) if key in choices else ttk.Entry(cell,textvariable=var,width=29)
            widget.pack(fill='x')
        self.returns=tk.BooleanVar(value=False)
        ttk.Checkbutton(options,text='Negatif satışlar iade olarak dahil edilsin (iş tanımı doğrulanmış olmalı)',variable=self.returns).grid(row=3,column=0,columnspan=3,sticky='w',padx=8)
        ttk.Button(outer,text='Biçimi uygula ve önizlemeyi yenile',command=self.preview).pack(anchor='w')
        self.maps=ttk.LabelFrame(outer,text='3. Sütun eşleştirme — boş seçim bu analizi kapsam dışı bırakır',padding=8);self.maps.pack(fill='x',pady=8)
        for i,key in enumerate(FIELDS):
            row,col=divmod(i,3);cell=ttk.Frame(self.maps);cell.grid(row=row,column=col,sticky='ew',padx=8,pady=3)
            ttk.Label(cell,text=LABELS[key]).pack(anchor='w')
            var=tk.StringVar();box=ttk.Combobox(cell,textvariable=var,values=[''],state='readonly',width=29);box.pack()
            self.mapping[key]=(var,box)
        self.expense_modes={}
        for col,(key,options) in enumerate(EXPENSE_CHOICES.items()):
            cell=ttk.Frame(self.maps);cell.grid(row=6,column=col,sticky='ew',padx=8,pady=3)
            ttk.Label(cell,text=LABELS[key]+' kayıt biçimi').pack(anchor='w')
            variable=tk.StringVar()
            ttk.Combobox(cell,textvariable=variable,values=['',*options],state='readonly',width=29).pack()
            self.expense_modes[key]=variable
        ttk.Button(outer,text='Giderleri sipariş bazında önizle',command=self.preview_expenses).pack(anchor='w')
        self.compare_reported_profit=tk.BooleanVar(value=False)
        ttk.Checkbutton(outer,text='Dosyadaki kâr aynı giderleri içeriyor. Hesaplanan katkıyla karşılaştır.',
                        variable=self.compare_reported_profit).pack(anchor='w')
        self.reviewed=tk.BooleanVar(value=False)
        ttk.Checkbutton(outer,text='Sütunları ve biçimleri inceledim. Giderler seçildiyse sipariş toplamlarını ve dağıtımı onayladım.',
                        variable=self.reviewed).pack(anchor='w')
        preview_box=ttk.Frame(outer);preview_box.pack(fill='both',expand=True,pady=8)
        self.preview_text=tk.Text(preview_box,height=5,wrap='none',font=('Consolas',9))
        scrollbar=ttk.Scrollbar(preview_box,orient='horizontal',command=self.preview_text.xview)
        self.preview_text.config(xscrollcommand=scrollbar.set)
        scrollbar.pack(side='bottom',fill='x')
        self.preview_text.pack(fill='both',expand=True)
        actions=ttk.Frame(outer);actions.pack(fill='x')
        ttk.Button(actions,text='Ayarları kaydet',command=self.save_config).pack(side='left')
        ttk.Button(actions,text='Analiz kapsamı / dönem karşılaştırması',command=self.scope_dialog).pack(side='left',padx=8)
        self.run_button=ttk.Button(actions,text='4. HTML raporu oluştur',command=self.generate);self.run_button.pack(side='right')
        for var in list(self.settings.values())+[item[0] for item in self.mapping.values()]+list(self.expense_modes.values())+[self.returns,self.compare_reported_profit]:
            var.trace_add('write',lambda *_:self.reviewed.set(False))

    # Ayar panelini henüz görünür değilse aç.
    def show_settings(self):
        self.advanced.pack(fill='both',expand=True)
        self.settings_button.config(text='Ayarları gizle')

    # Ayrıntılı ayar panelini aç veya kapat.
    def toggle_settings(self):
        if self.advanced.winfo_manager():
            self.advanced.pack_forget()
            self.settings_button.config(text='Gelişmiş ayarlar')
        else:
            self.show_settings()

    # Ekrandaki seçimlerden içe aktarma ayarlarını oluştur.
    def gather(self):
        # Tkinter alanlarının değerlerini okuyup yeniden kullanılabilir ayar sözlüğüne aktar.
        settings={key:var.get() for key,var in self.settings.items()}
        for key,labels in [('date_format',DATE_CHOICES),('discount_unit',DISCOUNT_CHOICES),('invalid_rows',POLICY_CHOICES)]:
            settings[key]=labels.get(settings[key],settings[key])
        settings['thousands']=None if settings['thousands']=='Yok' else settings['thousands']
        settings['currency']=settings['currency'].strip() or None
        if settings['sheet'].isdigit():settings['sheet']=int(settings['sheet'])
        # Ekrandaki gider etiketlerini hesap motorunun kullandığı ayar kodlarına dönüştür.
        modes={key:EXPENSE_CHOICES[key][var.get()] for key,var in self.expense_modes.items() if var.get()}
        # Gider hesabı ancak gerekli gider seçimlerinin hepsi yapıldığında açılır.
        contribution=modes if len(modes)==len(EXPENSE_CHOICES) else None
        if contribution is not None and self.compare_reported_profit.get():
            contribution['compare_reported_profit']=True
        return ImportConfig(mapping={key:var.get() for key,(var,_) in self.mapping.items() if var.get()},
                            contribution=contribution,
                            mapping_reviewed=self.reviewed.get(),allow_returns=self.returns.get(),**settings)

    # Ekran ayarlarının rapor üretmek için hazır olup olmadığını denetle.
    def checked_config(self):
        config=self.gather()
        selected_modes=any(var.get() for var in self.expense_modes.values())
        selected_expenses=set(EXPENSE_FIELDS).intersection(config.mapping)
        if selected_modes or selected_expenses:
            if config.contribution is None or selected_expenses!=set(EXPENSE_FIELDS):
                raise ValueError('Gider analizi için üç gider sütununu ve her giderin kayıt biçimini seçin.')
        if self.compare_reported_profit.get() and (config.contribution is None or 'profit' not in config.mapping):
            raise ValueError('Kâr karşılaştırması için gider ayarlarını ve kâr sütununu seçin.')
        return config

    # Gider eşlemelerini uygulayıp önizleme göster. Böylece kullanıcı dağılımı gözden geçirebilir.
    def preview_expenses(self):
        if self.busy:
            return
        try:
            if not self.source:
                raise ValueError('Bir veri dosyası seçilmeli.')
            config=replace(self.checked_config(),mapping_reviewed=True)
            if config.contribution is None:
                raise ValueError('Gider sütunlarını ve kayıt biçimlerini seçin.')
            prepared=prepare(read_input(self.source,config),config)
            if prepared['status']!='ready':
                raise ValueError('Önce kaynak verideki hataları düzeltin.')
            frame,issue=prepare_contribution(prepared['frame'],config,prepared)
            if issue:
                raise ValueError(issue)
            orders=sorted(
                frame.groupby('order_id',sort=False).size().items(),key=lambda item:-item[1]
            )[:5]
            lines=['Bu toplamları paneldeki kesintilerle karşılaştırın.',
                   'Sipariş gideri satış tutarının mutlak payıyla, sıfır satışta eşit dağıtılır.']
            samples=frame.loc[frame.order_id.isin([order_id for order_id,_ in orders])]
            for order_id,order in samples.groupby('order_id',sort=False):
                lines.append(f'Sipariş {order_id} ({len(order)} satır)')
                for field in ('commission','shipping_cost'):
                    source=', '.join('boş' if value!=value else str(value) for value in order[field])
                    total=order[ALLOCATED[field]].sum(min_count=len(order))
                    result='doğrulanamadı' if total!=total else f'{total:.2f}'
                    lines.append(f'  {LABELS[field]} kaynak [{source}] → hesaba alınan {result}')
            self.preview_text.delete('1.0','end');self.preview_text.insert('end','\n'.join(lines))
            self.preview_text.see('1.0')
        except (ValueError,OSError,LookupError,ImportError) as exc:
            messagebox.showerror('Gider önizlemesi hazırlanamadı',str(exc))

    # Kaynak dosyayı seç ve gerektiğinde biçim önerilerini arka planda oluştur.
    def choose_file(self,automatic=True):
        if self.busy:return
        # Kullanıcıdan analiz edilecek kaynak dosyayı seçmesini iste.
        selected=filedialog.askopenfilename(filetypes=[('Satış verisi','*.csv *.xlsx')])
        if not selected:return
        self.report_filters=AnalysisFilters();self.report_comparison=None
        self.source=Path(selected);self.path_label.config(text=self.source.name);self.reviewed.set(False)
        if not automatic:
            self.preview()
            return
        if self.advanced.winfo_manager():self.toggle_settings()
        self.apply_config(ImportConfig())
        self.preview_text.delete('1.0','end')
        source=self.source

        # Seçilen dosyayı oku ve kullanıcıya sunulacak ayarları öner.
        def inspect():
            try:
                raw,config=read_desktop_input(source)
            except UnicodeError as exc:
                raise ValueError('CSV kodlamasını Dosya biçimi bölümünde seçin.') from exc
            config,question=suggest_desktop_config(raw,config,DATE_CHOICES.values())
            return raw,config,question

        self.start_task('inspected',inspect,'Dosya inceleniyor…')

    # Kaynak sütunlardan birkaç örnek satırı ekrana yükle.
    def preview(self,use_saved=False,raw=None):
        if not self.source:return
        try:
            if raw is None:raw=read_input(self.source,self.gather())
            suggest=suggest_mapping(raw.columns)
            for key,(var,box) in self.mapping.items():
                previous=var.get();box.config(values=['']+list(raw.columns))
                var.set((self.config.mapping.get(key,'') if self.config.mapping.get(key,'') in raw.columns else '') if use_saved else (previous if previous in raw.columns else suggest['suggestions'].get(key,'')))
            self.reviewed.set(False)
            text=f'{len(raw):,} veri kaydı; {len(raw.columns)} sütun. Eşleştirmeler öneridir.\n'
            if suggest['ambiguous']:text+='Birden fazla aday: '+json.dumps(suggest['ambiguous'],ensure_ascii=False)+'\n'
            text+=raw.head(5).to_string(index=False)
            self.preview_text.delete('1.0','end');self.preview_text.insert('end',text)
        except (ValueError,OSError,LookupError,ImportError) as exc:messagebox.showerror('Dosya okunamadı',str(exc))

    # Kaydedilmiş veya önerilmiş ayarları ekran alanlarına aktar.
    def apply_config(self,config):
        self.config=config
        choice_labels={'date_format':DATE_CHOICES,'discount_unit':DISCOUNT_CHOICES,'invalid_rows':POLICY_CHOICES}
        for key,var in self.settings.items():
            value=getattr(config,key)
            value=next((label for label,internal in choice_labels.get(key,{}).items() if internal==value),value)
            var.set('Yok' if key=='thousands' and value is None else ('' if value is None else str(value)))
        for key,(var,_) in self.mapping.items():var.set(config.mapping.get(key,''))
        for key,var in self.expense_modes.items():
            mode=(config.contribution or {}).get(key)
            var.set(next((label for label,value in EXPENSE_CHOICES[key].items() if value==mode),''))
        self.compare_reported_profit.set((config.contribution or {}).get('compare_reported_profit',False))
        self.returns.set(config.allow_returns)
        self.reviewed.set(False)

    # Kullanıcının seçtiği dosyadan içe aktarma ayarlarını yükle.
    def load_config(self):
        if self.busy:return
        name=filedialog.askopenfilename(filetypes=[('Eşleştirme ayarı','*.json')])
        if not name:return
        try:
            self.apply_config(ImportConfig.load(name))
            if self.source:self.preview(use_saved=True)
            matches={key:var.get() for key,(var,_) in self.mapping.items() if var.get()}==self.config.mapping
            self.reviewed.set(self.config.mapping_reviewed and matches)
        except (ValueError,OSError) as exc:messagebox.showerror('Ayar okunamadı',str(exc))

    # Ekrandaki ayarları daha sonra yeniden kullanılmak üzere kaydet.
    def save_config(self):
        try:
            config=self.checked_config()
            if not config.mapping_reviewed:raise ValueError('Önce alan anlamları ve biçimler için gözden geçirme kutusu işaretlenmeli.')
            name=filedialog.asksaveasfilename(defaultextension='.json',filetypes=[('Eşleştirme ayarı','*.json')])
            if name:
                if self.source and Path(name).resolve()==self.source.resolve():raise ValueError('Kaynak dosyanın üzerine ayar yazılamaz.')
                config.save(name);self.status.config(text='Eşleştirme ayarları kaydedildi.')
        except (ValueError,OSError) as exc:messagebox.showerror('Ayar kaydedilemedi',str(exc))

    # Raporun tarih, segment ve karşılaştırma seçimleri için pencere aç.
    def scope_dialog(self):
        if self.busy:return
        window=tk.Toplevel(self.root);window.title('Analiz kapsamı');window.geometry('650x580')
        body=ttk.Frame(window,padding=16);body.pack(fill='both',expand=True)
        ttk.Label(body,text='Tarih örneği: 2026-03-31. Boş alan tüm mevcut kapsamı korur.').pack(anchor='w')
        ttk.Label(body,text='İki dönem karşılaştırmasında genel başlangıç/bitiş alanları boş kalır.').pack(anchor='w')
        values={}
        labels={'start':'Genel başlangıç tarihi','end':'Genel bitiş tarihi','category':'Kategori (tam eşleşme)',
                'region':'Bölge (tam eşleşme)','product':'Ürün adı (tam eşleşme)',
                'baseline_start':'Önceki dönem başlangıcı','baseline_end':'Önceki dönem bitişi',
                'current_start':'Güncel dönem başlangıcı','current_end':'Güncel dönem bitişi'}
        grid=ttk.Frame(body);grid.pack(fill='x',pady=12)
        for i,(key,label) in enumerate(labels.items()):
            initial=(self.report_filters.start or '') if key=='start' else (self.report_filters.end or '') if key=='end' else '|'.join(self.report_filters.segments.get(key,[])) if key in ('category','region','product') else (self.report_comparison or {}).get(key,'')
            values[key]=tk.StringVar(value=initial)
            ttk.Label(grid,text=label).grid(row=i,column=0,sticky='w',padx=5,pady=5)
            ttk.Entry(grid,textvariable=values[key],width=35).grid(row=i,column=1,sticky='ew',padx=5,pady=5)
        ttk.Label(body,text='Birden fazla segment değeri | ile ayrılabilir.\nDönemler çakışamaz. Veri olmayan dönem sıfır satış kabul edilmez.').pack(anchor='w')
        # Penceredeki kapsam seçimlerini doğrula ve rapora uygulanacak biçimde sakla.
        def save():
            try:
                from .questions import validate_comparison
                fields={key:var.get().strip() for key,var in values.items()}
                filters=AnalysisFilters(start=fields['start'] or None,end=fields['end'] or None,
                    segments={key:fields[key].split('|') for key in ('category','region','product') if fields[key]})
                comp={key:fields[key] for key in ('baseline_start','baseline_end','current_start','current_end')}
                comp=comp if any(comp.values()) else None
                if comp:
                    validate_comparison(comp)
                    if filters.start or filters.end:raise ValueError('Dönem karşılaştırması için genel tarih alanları boş olmalı.')
                self.report_filters=filters;self.report_comparison=comp
                self.status.config(text='Analiz kapsamı kaydedildi; raporda filtreler ve dönem sınırları gösterilecek.');window.destroy()
            except ValueError as exc:messagebox.showerror('Kapsam geçersiz',str(exc),parent=window)
        ttk.Button(body,text='Kapsamı uygula',command=save).pack(anchor='e',pady=12)

    # Kaynak, ayarlar ve çıktı yolu hazır olduğunda rapor işini başlat.
    def generate(self):
        if self.busy:return
        try:
            if not self.source:raise ValueError('Bir veri dosyası seçilmeli.')
            config=self.checked_config()
            if not config.mapping_reviewed:raise ValueError('Alan anlamları ve biçimler gözden geçirilmeli.')
            output=filedialog.asksaveasfilename(defaultextension='.html',filetypes=[('HTML raporu','*.html')])
            if output:self.start_report(config,output)
        except ValueError as exc:messagebox.showerror('Rapor hazırlanamadı',str(exc))

    # Raporun hesaplanmasını arka plan işine devret.
    def start_report(self,config,output):
        source=self.source
        filters=self.report_filters;comparison=self.report_comparison

        # Seçilen dosya ve kapsam için HTML raporu yaz.
        def report():
            # Arka plan işinde analizi ve rapor yazımını tamamla. Arayüz bu sonucu kuyruktan alır.
            result=write_report(source,config,output,filters=filters,comparison=comparison)
            return result,output

        self.start_task('done',report,'Rapor hazırlanıyor…')

    # Uzun işlemi ayrı iş parçacığına aktar. Böylece pencere yanıt vermeye devam eder.
    def start_task(self,kind,action,message):
        self.busy=True
        self.run_button.config(state='disabled')
        self.status.config(text=message)

        # İş sonucunu veya hatasını arayüzün okuyacağı kuyruğa koy.
        def worker():
            try:self.events.put((kind,action()))
            except Exception as exc:self.events.put(('error',str(exc)))

        threading.Thread(target=worker,daemon=True).start()
        self.root.after(100,self.poll)

    # Arka plan kuyruğunu kontrol et ve sonucu ana arayüzde göster.
    def poll(self):
        try:kind,payload=self.events.get_nowait()
        except queue.Empty:self.root.after(100,self.poll);return
        self.busy=False;self.run_button.config(state='normal')
        if kind=='error':
            self.show_settings()
            self.status.config(text=payload)
        elif kind=='inspected':
            raw,config,question=payload
            self.apply_config(config)
            self.preview(use_saved=True,raw=raw)
            if question:
                self.show_settings()
                self.status.config(text=question)
            else:
                reports=Path.home()/'AI Sales Analyst'/'Raporlar'
                output=reports/f'{self.source.stem[:80]}-{uuid4().hex[:12]}.html'
                self.start_report(config,output)
        else:
            result,output=payload
            status=result['quality']['status']
            if status=='ready':
                sales=result['config']['mapping']['sales']
                self.status.config(text=f'Rapor hazır. Satış sütunu: {sales}. Dosya: {output}')
            else:
                self.show_settings()
                self.status.config(text='Veri kontrolü gerekiyor. Ayrıntılar açılan raporda.')
            webbrowser.open(Path(output).resolve().as_uri())

# Tkinter ana penceresini oluştur ve olay döngüsünü başlat.
def main():
    import sys
    root=tk.Tk()
    if '--smoke-test' in sys.argv:root.withdraw()
    app=SalesApp(root)
    if '--smoke-test' in sys.argv:
        root.update_idletasks();assert len(app.mapping)==len(FIELDS);app.gather();root.destroy();print('Desktop UI construction: PASS');return
    root.mainloop()

if __name__=='__main__':main()
