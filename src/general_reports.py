"""Mevcut alanlara göre yerel satış raporu üretir. Hesaplarda verideki kâr ve para birimi kullanılır."""
from pathlib import Path
from dataclasses import asdict
from datetime import date
import base64
import hashlib
import html
import json
import numpy as np
import pandas as pd
from .importing import ImportConfig, read_input, prepare, capabilities
from .questions import AnalysisFilters, apply_filters, summary_metrics, segment_table, run_question, validate_comparison
from .contribution import compare_product_contribution, prepare_contribution
from .contribution_html import render_contribution

# Para birimi verilmediğinde hesap motorunun kullandığı birim adı.
UNSPECIFIED_UNIT='source units (currency unspecified)'

# Grafik ve bulgularda grup sütunlarının Türkçe adı.
GROUP_TITLES={'category':'kategori','region':'bölge','product':'ürün'}

# Veride İngilizce kalan kâr durumu değerlerinin ekranda gösterilen adı.
PROFIT_STATUS_LABELS={'Loss':'Zarar','Positive profit':'Kâr','Break-even':'Başabaş'}

# Rapor tablolarındaki sütun anahtarlarının Türkçe başlıkları. JSON çıktısı anahtarları aynen korur.
COLUMN_LABELS={
    'records':'Kayıt sayısı','sales':'Net satış','profit':'Net kâr','gross_loss':'Brüt zarar',
    'positive_profit':'Pozitif kâr','loss_records':'Zararlı kayıt','loss_record_rate_percent':'Zararlı kayıt oranı (%)',
    'margin_percent':'Kâr marjı (%)','unique_order_ids':'Sipariş sayısı','average_order_value':'Ortalama sipariş tutarı',
    'unit':'Para birimi','category':'Kategori','region':'Bölge','product':'Ürün','product_id':'Ürün kodu',
    'quantity':'Net adet','sales_share_percent':'Satış payı (%)','gross_loss_share_percent':'Brüt zarar payı (%)',
    'month':'Ay','calendar_month':'Takvim ayı','years_observed':'Kaydı olan yıl','mean_sales':'Ortalama satış',
    'min_sales':'En düşük satış','max_sales':'En yüksek satış','share_percent':'Pay (%)',
    'cumulative_share_percent':'Kümülatif pay (%)','profit_status':'Kâr durumu','mean_discount':'Ortalama indirim (%)',
    'median_discount':'Medyan indirim (%)','q1_discount':'1. çeyrek indirim (%)','q3_discount':'3. çeyrek indirim (%)',
    'discount_band':'İndirim aralığı','metric':'Ölçü','baseline':'Önceki dönem','current':'Sonraki dönem',
    'absolute_change':'Fark','relative_change_percent':'Değişim (%)','margin_change_pp':'Marj değişimi (puan)',
    'relative_change_note':'Not','analysis':'Analiz','available':'Kullanılabilir','missing_or_invalid':'Eksik veya geçersiz alan',
}

# Rapor tablolarının Türkçe başlıkları.
TABLE_TITLES={
    'category_sales':'Kategori bazında satış','region_sales':'Bölge bazında satış','product_sales':'Ürün bazında satış',
    'monthly_sales':'Aylık satış','calendar_month_sales':'Takvim ayına göre satış','product_losses':'Ürün zararları',
    'discount_comparison':'Kâr durumuna göre indirim','discount_profitability':'İndirim aralığına göre kârlılık',
    'category_profitability':'Kategori kârlılığı','region_profitability':'Bölge kârlılığı',
    'product_profitability':'Ürün kârlılığı','period_comparison':'Dönem karşılaştırması',
}

# Veri kalitesi tablosundaki analiz adlarının Türkçesi.
CAPABILITY_LABELS={
    'sales_summary':'Satış özeti','time_sales':'Zamana göre satış','product_sales':'Ürün bazında satış',
    'category_sales':'Kategori bazında satış','region_sales':'Bölge bazında satış','profitability':'Kârlılık',
    'product_losses':'Ürün zararları','discount_comparison':'İndirim karşılaştırması',
    'discount_profitability':'İndirim aralığına göre kârlılık',
}

STATUS_LABELS={'ready':'hazır','needs_attention':'kontrol gerekiyor','ok':'tamam','empty':'boş'}
SEVERITY_LABELS={'error':'Hata','warning':'Uyarı','info':'Bilgi'}

# Para birimi belirtilmemişse ekranda Türkçe bir ad göster.
def _unit_label(unit):
    return 'para birimi belirtilmemiş' if unit==UNSPECIFIED_UNIT else unit

# Satış ayrıştırma yönteminin Türkçe adı.
def _method_label(method):
    return 'simetrik' if method=='symmetric' else method

# Pandas tablosunu JSON’da saklanabilen kayıt listesine dönüştür.
def records(frame):
    return json.loads(frame.to_json(orient='records',date_format='iso'))

# Hesaplanamayan veya sonsuz değerleri JSON uyumlu boş değere çevir.
def _finite(value):
    return float(value) if pd.notna(value) and np.isfinite(value) else None

# Seçilen sütunlara göre ortak hesap motorundan grup özetini al.
def _groups(frame,keys):
    # Takvim gruplaması sunum içindir. Segment metrikleri ortak soru motorundan gelir.
    if all(key in ('category','region','product_id','product') for key in keys):
        return segment_table(frame,keys).sort_values('sales',ascending=False,kind='stable')
    result=frame.groupby(keys,dropna=False,observed=True).agg(sales=('sales','sum'),records=('sales','size'))
    if 'profit' in frame:
        result['profit']=frame.groupby(keys,dropna=False,observed=True).profit.sum()
        result['margin_percent']=result.profit.div(result.sales.where(result.sales.gt(0))).mul(100)
    return result.reset_index().sort_values('sales',ascending=False,kind='stable')

# Mevcut veri alanlarına göre tek para biriminin tablolarını ve bulgularını çıkar.
def analyze_partition(frame,capabilities,blocked,unit):
    frame=frame.copy()
    usable=set(frame.columns)-set(blocked)
    product_keys=[c for c in ('product_id','product') if c in usable]
    metrics={**summary_metrics(frame,blocked),'unit':unit}
    tables={};notes=[]
    shown_unit=_unit_label(unit)
    notes.append(f'Bu bölümdeki bütün tutarlar {shown_unit} cinsindendir. Kur çevirisi yapılmadı, kâr satıştan türetilmedi.')
    if metrics['sales'] is not None and metrics['sales']<=0:
        notes.append('Net satış sıfır veya negatif. Kâr marjı hesaplanamaz ve yüzde olarak gösterilmez.')
    if 'order_id' not in usable:notes.append('Sipariş numarası yok. Satır sayısı sipariş sayısı olarak sunulmaz, ortalama sipariş tutarı hesaplanmaz.')
    if 'profit' not in usable:notes.append('Kâr sütunu yok. Kâr marjı ve zarar bilgisi yalnızca satıştan hesaplanamaz.')
    for name,column in [('category_sales','category'),('region_sales','region')]:
        if capabilities[name]['available']:tables[name]=records(_groups(frame,[column]))
    if capabilities['product_sales']['available']:
        products=_groups(frame,product_keys)
        if 'quantity' in usable:
            quantities=frame.groupby(product_keys,observed=True)['quantity'].sum().rename('quantity')
            products=products.join(quantities,on=product_keys)
        tables['product_sales']=records(products)
        notes.append('Ürün kodu ve ürün adı birlikte eşlendiyse ürünler bu ikiliyle ayrılır. Benzer adlar otomatik birleştirilmez.')
    if capabilities['time_sales']['available']:
        frame['month']=frame.date.dt.to_period('M').astype(str)
        monthly=_groups(frame,['month']).sort_values('month')
        tables['monthly_sales']=records(monthly)
        counts=monthly.assign(calendar_month=pd.to_datetime(monthly.month).dt.month).groupby('calendar_month').agg(
            years_observed=('sales','size'),mean_sales=('sales','mean'),min_sales=('sales','min'),max_sales=('sales','max')).reset_index()
        tables['calendar_month_sales']=records(counts)
        notes.append('Zaman özetleri, kaydı olan yıl-ay toplamlarını kullanır. Takvim ayı ortalamaları işlem başı ortalama değildir; kaydı olmayan aylar tabloda yer almaz.')
    if capabilities['product_losses']['available']:
        negative=frame.loc[frame.profit.lt(0)]
        loss=(-negative.groupby(product_keys,dropna=False,observed=True).profit.sum()).rename('gross_loss').reset_index()
        loss=loss.sort_values(product_keys).sort_values('gross_loss',ascending=False,kind='stable')
        total=loss.gross_loss.sum()
        loss['share_percent']=loss.gross_loss/total*100 if total else 0.0
        loss['cumulative_share_percent']=loss.share_percent.cumsum()
        tables['product_losses']=records(loss)
        notes.append('Brüt zarar yalnızca kârı negatif olan satırlardan hesaplanır. Kümülatif ürün payları iç içedir; toplanarak tasarruf fırsatı gibi okunmamalıdır.')
    if capabilities['discount_comparison']['available']:
        frame['profit_status']=np.select([frame.profit.lt(0),frame.profit.gt(0)],['Loss','Positive profit'],default='Break-even')
        grouped=frame.groupby('profit_status',observed=True).agg(records=('profit','size'),
            mean_discount=('discount','mean'),median_discount=('discount','median'),
            q1_discount=('discount',lambda s:s.quantile(.25)),q3_discount=('discount',lambda s:s.quantile(.75)))
        grouped.loc[:,['mean_discount','median_discount','q1_discount','q3_discount']]*=100
        tables['discount_comparison']=records(grouped.reset_index())
        notes.append('İndirim istatistikleri ağırlıksız kayıt yüzdeleridir. Gruplar arasındaki fark, indirimin sebep olduğunu veya indirimi değiştirmenin etkisini göstermez.')
    if capabilities['discount_profitability']['available']:
        answer=run_question(frame.drop(columns=list(blocked),errors='ignore'),'discount_profitability',unit=unit)
        question_results={'discount_profitability':answer}
        tables['discount_profitability']=answer['results'][0]['records']
        notes.append('İndirim aralıklarındaki marj, her aralığın toplam satışına göre ağırlıklıdır. Bu ilişki, kârdaki değişime indirimin sebep olduğunu göstermez; kayıt sayılarına da bakın.')
    else:
        question_results={}
    question_results['summary']=run_question(frame.drop(columns=list(blocked),errors='ignore'),'summary',unit=unit)
    for label,column in [('category','category'),('region','region')]:
        if column in usable:
            answer=run_question(frame.drop(columns=list(blocked),errors='ignore'),'segment_performance',by=column,
                                sort_by='gross_loss' if 'profit' in usable else 'sales',limit=max(1,frame[column].nunique()),unit=unit)
            question_results[label+'_performance']=answer
            if 'profit' in usable:tables[label+'_profitability']=answer['results'][0]['records']
    if product_keys and 'profit' in usable:
        answer=run_question(frame.drop(columns=list(blocked),errors='ignore'),'segment_performance',by=product_keys,sort_by='gross_loss',limit=max(1,frame[product_keys].drop_duplicates().shape[0]),unit=unit)
        question_results['product_performance']=answer
        tables['product_profitability']=answer['results'][0]['records']
    findings=[]
    for name,label,title in [('category_sales','category','kategori'),('region_sales','region','bölge')]:
        if name in tables:
            top=tables[name][0]
            findings.append(f'Net satışı en yüksek {title}: {top[label]} ({_local_number(top["sales"])} {shown_unit}). Sıralama ciro büyüklüğünü gösterir, kârlılığı değil.')
    if 'monthly_sales' in tables:
        peak=max(tables['monthly_sales'],key=lambda r:r['sales'])
        findings.append(f'Satışı en yüksek yıl-ay: {peak["month"]} ({_local_number(peak["sales"])} {shown_unit}). Geçmişteki zirve bir tahmin değildir.')
    if tables.get('product_losses'):
        losses=tables['product_losses'];n=min(10,len(losses));share=sum(row['share_percent'] for row in losses[:n])
        findings.append(f'En çok zarar eden ilk {n} ürün grubu, bu bölümdeki brüt zararın %{_local_number(share)}’ini oluşturuyor. Aynı ürünün kârlı satırları bu zararı kısmen dengeleyebilir.')
    return {'unit':unit,'metrics':metrics,'tables':tables,'findings':findings,'notes':notes,'question_results':question_results,'_frame':frame}

# Grafiği HTML içine yerleştirilebilen görüntü verisine çevir.
def _chart(fig):
    from .plotting import png
    return base64.b64encode(png(fig)).decode('ascii')

# Bir veri bölümü için grafik üretimini ortak çizim ayarlarıyla çalıştır.
def make_charts(partition):
    from .plotting import render_session
    with render_session():
        return _make_charts(partition)


# Veri bölümünde bulunan tablolara uygun grafikleri çiz.
def _make_charts(partition):
    from .plotting import plt, subplots
    from matplotlib.ticker import FuncFormatter
    # Eksenlerde Türkçe sayı biçimi: binlik nokta, ondalık virgül, yüzde işareti önde.
    amount_axis=FuncFormatter(lambda value,_:_local_number(value,0))
    percent_axis=FuncFormatter(lambda value,_:'%'+_local_number(value,0 if float(value).is_integer() else 1))
    charts=[];tables=partition['tables'];unit=_unit_label(partition['unit']);frame=partition['_frame']
    with plt.rc_context({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'text.parse_math':False}):
        for key,label in [('category_sales','category'),('region_sales','region'),('product_sales','product')]:
            title=GROUP_TITLES[label]
            if not tables.get(key):continue
            table=pd.DataFrame(tables[key]).head(10).iloc[::-1]
            if label=='product':
                keys=[c for c in ('product_id','product') if c in table]
                names=table[keys].astype(str).agg(' | '.join,axis=1)
            else:names=table[label].astype(str)
            fig,ax=subplots(figsize=(9,max(3,len(table)*.4+1.3)))
            bars=ax.barh(np.arange(len(table)),table.sales,color=np.where(table.sales.lt(0),'#D97706','#167D9A'))
            ax.bar_label(bars,labels=[_local_number(value) for value in table.sales],padding=5,fontsize=9)
            ax.margins(x=.22)
            ax.set_yticks(np.arange(len(table)),labels=[name[:70] for name in names])
            ax.axvline(0,color='#475569',linewidth=.8);ax.set(xlabel=f'Net satış ({unit})',title=f'Satışı en yüksek {title} grupları | en çok 10')
            ax.xaxis.set_major_formatter(amount_axis);ax.set_axisbelow(True);ax.grid(axis='x',alpha=.2)
            fig.tight_layout();charts.append({'title':f'{title.capitalize()} bazında satış','image':_chart(fig),
                'explanation':'Çubuklar işaretli satış toplamlarını karşılaştırır. Yalnızca ilk 10 grup gösterilir; tam tablo aşağıda. Negatif çubuklar ayarlanmış iadeleri gösterebilir. Kârlılık ayrı bir ölçüdür.'})
        for key,label in [('category_profitability','category'),('region_profitability','region')]:
            if not tables.get(key):continue
            title=GROUP_TITLES[label]
            table=pd.DataFrame(tables[key]).sort_values('gross_loss',ascending=False,kind='stable').head(10).iloc[::-1]
            y=np.arange(len(table));fig,axes=subplots(1,2,figsize=(12,max(3.5,len(table)*.4+1.5)),sharey=True)
            bars=axes[0].barh(y,table.gross_loss,color='#D97706')
            axes[0].bar_label(bars,labels=[_local_number(v) for v in table.gross_loss],padding=4,fontsize=9)
            axes[0].set(title='Brüt zarar',xlabel=f'Brüt zarar ({unit})');axes[0].margins(x=.25);axes[0].xaxis.set_major_formatter(amount_axis)
            valid=table.margin_percent.notna()
            axes[1].barh(y[valid],table.loc[valid,'margin_percent'],color=np.where(table.loc[valid,'margin_percent'].lt(0),'#D97706','#167D9A'))
            for position,row in enumerate(table.itertuples()):
                if pd.isna(row.margin_percent):axes[1].text(0,position,'Hesaplanamadı (net satış ≤ 0)',va='center',fontsize=8)
            axes[1].axvline(0,color='#475569',linewidth=.8);axes[1].set(title='Ağırlıklı kâr marjı',xlabel='Net kâr / net satış (%)')
            axes[1].xaxis.set_major_formatter(percent_axis);axes[0].set_yticks(y,labels=table[label].astype(str))
            for ax in axes:ax.set_axisbelow(True);ax.grid(axis='x',alpha=.2)
            fig.suptitle(f'{title.capitalize()} kârlılığı | brüt zararı en yüksek en çok 10 grup');fig.tight_layout()
            charts.append({'title':f'{title.capitalize()} bazında kârlılık','image':_chart(fig),'explanation':'Yan yana paneller zarar tutarını net marjdan ayırır. Bir grup net kârlı kalırken yine de büyük brüt zarar üretebilir. Net satışı sıfır veya negatif olan grupta marj hesaplanamaz. Tam tablo net kârı, kayıt sayılarını ve brüt zarar paylarını da içerir.'})
        if tables.get('monthly_sales'):
            monthly=pd.DataFrame(tables['monthly_sales']).set_index('month')
            # Eksik ayları grafikte NaN bırak. Böylece çizgi verisiz ayların üzerinden geçmez.
            monthly.index=pd.PeriodIndex(monthly.index,freq='M')
            full=monthly.reindex(pd.period_range(monthly.index.min(),monthly.index.max(),freq='M'))
            x=full.index.to_timestamp();fig,ax=subplots(figsize=(10,4.4))
            ax.plot(x,full.sales,marker='o',color='#167D9A',label='Satış')
            if 'profit' in full:ax.plot(x,full.profit,marker='o',color='#D97706',label='Kâr')
            step=max(1,int(np.ceil(len(full)/12)))
            ax.set_xticks(x[::step],labels=full.index.astype(str)[::step])
            ax.axhline(0,color='#475569',linewidth=.8);ax.set(ylabel=f'Tutar ({unit})',xlabel='Kaydı olan sipariş dönemi',title='Aylık satış ve (varsa) kâr')
            ax.yaxis.set_major_formatter(amount_axis);ax.legend(frameon=False);ax.grid(axis='y',alpha=.2);fig.autofmt_xdate();fig.tight_layout()
            charts.append({'title':'Aylık performans','image':_chart(fig),'explanation':'Noktalar kaydı olan ayların toplamlarıdır. Kaydı olmayan aylar sıfır yazılmaz, çizgide boşluk olarak kalır. Tek bir ay trend göstermez; satış ve kâr aynı tutar eksenini kullanır.'})
        if tables.get('product_losses'):
            loss=pd.DataFrame(tables['product_losses']);rank=np.arange(1,len(loss)+1)
            fig,ax=subplots(figsize=(9,4.3));ax.plot(np.r_[0,rank],np.r_[0,loss.cumulative_share_percent],color='#167D9A',linewidth=2)
            ax.set(xlabel='Dahil edilen en çok zarar eden ürün grubu sayısı',ylabel='Brüt zarardaki pay (%)',ylim=(0,105),xlim=(0,max(1,len(loss))),title='Ürün brüt zararının yoğunlaşması | bütün ürünler')
            ax.yaxis.set_major_formatter(percent_axis);ax.grid(alpha=.2);fig.tight_layout()
            charts.append({'title':'Zarar yoğunlaşması','image':_chart(fig),'explanation':'Eğri, kârı negatif satırı olan bütün ürün gruplarını kapsar ve %100’de biter. Kârlı satırlar brüt zarara katılmaz. Eğrinin başta dik olması zararın birkaç üründe toplandığını gösterir; kesin bir tasarruf anlamına gelmez.'})
        if tables.get('discount_comparison'):
            names=[];groups=[]
            for name in ['Loss','Positive profit','Break-even']:
                values=frame.loc[frame.profit_status.eq(name),'discount'].mul(100)
                if len(values):names.append(f'{PROFIT_STATUS_LABELS[name]} (n={len(values):,})');groups.append(values)
            fig,ax=subplots(figsize=(9,4.5));ax.boxplot(groups,showmeans=True,positions=np.arange(1,len(groups)+1))
            ax.set_xticks(np.arange(1,len(groups)+1),labels=names);ax.set(ylabel='İndirim (%)',title='Kâr durumuna göre indirim dağılımı')
            ax.set_ylim(0,max(5,min(105,float(frame.discount.max()*100)*1.15)))
            ax.yaxis.set_major_formatter(percent_axis);ax.grid(axis='y',alpha=.2);fig.tight_layout()
            charts.append({'title':'İndirim dağılımı','image':_chart(fig),'explanation':'Kutular ortadaki %50’yi, çizgiler medyanı, üçgenler ortalamayı gösterir. Bıyıklar 1,5 çeyrekler arası aralığa kadar uzanır; dışarıdaki noktalar aykırı değerlerdir. Değeri sabit gruplar tek çizgiye dönüşebilir. n, gruptaki kayıt sayısıdır. Bu karşılaştırma bir sebep-sonuç etkisi ölçmez.'})
        if tables.get('discount_profitability'):
            table=pd.DataFrame(tables['discount_profitability'])
            fig,ax=subplots(figsize=(10,4.5))
            valid=table.margin_percent.notna()
            x=np.arange(len(table))
            ax.bar(x[valid],table.loc[valid,'margin_percent'],color=np.where(table.loc[valid,'margin_percent'].lt(0),'#D97706','#167D9A'))
            ax.set_xticks(x,labels=[f"{row.discount_band} (n={row.records:,})" for row in table.itertuples()],rotation=35,ha='right')
            ax.axhline(0,color='#475569',linewidth=.8)
            for position,row in enumerate(table.itertuples()):
                if pd.isna(row.margin_percent):ax.text(position,0,'Hesaplanamadı',ha='center',va='bottom',fontsize=8)
            ax.set(ylabel='Ağırlıklı kâr marjı (%)',xlabel='İndirim aralığı',title='İndirim aralığına göre kâr marjı')
            ax.yaxis.set_major_formatter(percent_axis);ax.grid(axis='y',alpha=.2);fig.tight_layout()
            charts.append({'title':'İndirim aralığına göre kârlılık','image':_chart(fig),
                'explanation':'Marj, her aralıktaki toplam kârın toplam satışa bölümüdür. Küçük gruplarda marj oynak olabileceği için kayıt sayıları da gösterilir. Grafik bir ilişkiyi anlatır; kârdaki değişime indirimin sebep olduğunu göstermez.'})
    return charts

# Kaynağı hazırla, filtreleri uygula ve para birimi başına analiz sonuçlarını birleştir.
def build_analysis(path,config,filters=None,comparison=None):
    filters=AnalysisFilters.from_dict(filters)
    if comparison is not None:comparison=validate_comparison(comparison)
    if comparison is not None and (filters.start or filters.end):raise ValueError('Karşılaştırma kendi tarih aralıklarını kullanır; rapora ayrıca tarih sınırı verilemez.')
    path=Path(path);raw=read_input(path,config);quality=prepare(raw,config)
    # Hesapta kullanılacak tabloyu rapora yazılacak veri kalitesi bilgilerinden ayır.
    frame=quality.pop('frame');blocked=quality['blocked_fields']
    result={'format_version':1,'source':{'file':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()},
            'config':config.payload(),'quality':quality,'partitions':[],
            'limitations':['Sonuçlar, kullanıcının onayladığı sütun eşleştirmesine, birimlere, satır yapısına ve tanımlara bağlıdır.',
              'Kâr hiçbir zaman satıştan türetilmez; kâr sütununun hangi giderleri kapsadığı ayrıca doğrulanmaz.',
              'Kaynak dosya değiştirilmez. Veri hiçbir dış servise gönderilmez.',
              'Betimleyici örüntüler sebep, tahmin veya kesin tasarruf göstermez.']}
    if quality['status']!='ready':return result
    frame, contribution_issue = prepare_contribution(frame,config,quality)
    original_frame=frame.copy()
    # Bütün alt raporların aynı satır seçimini kullanması için kapsamı önce uygula.
    frame=apply_filters(frame,filters)
    blocked=[name for name in blocked if name in frame and frame[name].isna().any()]
    selected_capabilities=capabilities(frame,blocked)
    result['selection']={'status':'empty' if frame.empty else 'ok','validated_input_records':len(original_frame),'selected_records':len(frame),'filters':asdict(filters),'capabilities':selected_capabilities}
    if frame.empty:return result
    if 'currency' in frame:
        iterator=frame.groupby('currency',sort=True,dropna=False)
    else:iterator=[(config.currency or UNSPECIFIED_UNIT,frame)]
    for unit,subset in iterator:
        part=analyze_partition(subset,selected_capabilities,blocked,str(unit))
        clean_original=original_frame.drop(columns=blocked,errors='ignore')
        if 'currency' in clean_original:clean_original=clean_original.loc[clean_original.currency.eq(unit)]
        part['question_results']['summary']=run_question(clean_original,'summary',filters=filters,unit=str(unit))
        for name,answer in list(part['question_results'].items()):
            if name.endswith('_performance'):
                keys=['product_id','product'] if name=='product_performance' else [name.removesuffix('_performance')]
                keys=[key for key in keys if key in clean_original]
                part['question_results'][name]=run_question(clean_original,'segment_performance',filters=filters,by=keys,sort_by='gross_loss' if 'profit' in clean_original else 'sales',limit=max(1,len(subset)),unit=str(unit))
            elif name=='discount_profitability':
                part['question_results'][name]=run_question(clean_original,'discount_profitability',filters=filters,unit=str(unit))
        if comparison is not None:
            answer=run_question(clean_original,'period_comparison',filters=filters,comparison=comparison,unit=str(unit))
            part['question_results']['period_comparison']=answer
            part['tables']['period_comparison']=answer['results'][0]['records']
            part['notes'].extend(answer['results'][0]['warnings'])
            drivers=answer['results'][0].get('sales_decomposition')
            if drivers:
                shown_unit=_unit_label(unit)
                part['findings'].append(
                    f"Satış değişiminin ayrıştırması ({_method_label(drivers['method'])}): sipariş sayısı etkisi "
                    f"{_local_number(drivers['order_count_effect'])} {shown_unit}; "
                    f"ortalama sipariş tutarı etkisi {_local_number(drivers['average_order_value_effect'])} {shown_unit}; "
                    f"toplam {_local_number(drivers['total_sales_change'])} {shown_unit}."
                )
            bridge=compare_product_contribution(
                subset.drop(columns=blocked,errors='ignore'),comparison,config,contribution_issue
            )
            if bridge is not None:
                for row in bridge.get('products',[]):
                    row['orders']=records(row['orders'])
                part['product_contribution']=bridge
        elif config.contribution is not None:
            part['product_contribution']={'status':'unavailable','basis':'calculated_contribution',
                                          'message':contribution_issue or 'Giderli analiz için iki dönem seçin.'}
        part['charts']=make_charts(part);part.pop('_frame')
        result['partitions'].append(part)
    return result

# Sayısal değerleri Türkçe rapor biçiminde göster.
def _local_number(value,places=2):
    if value is None:
        return 'Hesaplanamadı'
    return f'{value:,.{places}f}'.translate(str.maketrans(',.','.,'))


# Keşif tablolarını ve açıklamaları HTML bölümlerine dönüştür.
def _render_exploration(part):
    e=html.escape
    tables=part['tables'];metrics=part['metrics']
    unit='Para birimi belirtilmemiş' if part['unit']==UNSPECIFIED_UNIT else part['unit']
    chunks=[f'<section aria-label="{e(unit)}"><p class="muted">{e(unit)} · {_local_number(metrics["records"],0)} kayıt</p>',
            '<h2>Ne sattık?</h2>']
    products=tables.get('product_sales',[])
    if products:
        labels={'product':'Ürün','product_id':'Ürün kodu','sales':'Net satış',
                'quantity':'Net adet','records':'Kayıt sayısı'}
        columns=[key for key in ('product','product_id','sales','quantity','records') if key in products[0]]
        chunks.append(f'<p><strong>{_local_number(len(products),0)}</strong> farklı ürün grubu. '
                      f'Net satışa göre ilk {min(10,len(products))} ürün grubu.</p>')
        chunks.append('<div class="scroll"><table><thead><tr>'+''.join(
            f'<th scope="col">{labels[key]}</th>' for key in columns
        )+'</tr></thead><tbody>')
        for row in products[:10]:
            cells=[]
            for key in columns:
                value=row[key]
                shown=e(str(value)) if key in ('product','product_id') else _local_number(value,2 if key=='sales' else 0)
                cells.append(f'<td>{shown}</td>')
            chunks.append('<tr>'+''.join(cells)+'</tr>')
        chunks.append('</tbody></table></div>')
    else:
        chunks.append('<p>Ürün listesini çıkarmak için kullanılabilir bir ürün adı veya ürün kodu sütunu gerekiyor.</p>')

    chunks.append('<h2>Ne kadar sattık?</h2><dl class="overview-metrics">')
    chunks.append(f'<div><dt>Toplam net satış</dt><dd>{_local_number(metrics["sales"])}</dd></div>')
    if 'profit' in metrics:
        margin=metrics['margin_percent']
        margin_text=f'%{_local_number(margin)}' if margin is not None else 'Hesaplanamadı'
        chunks.append(f'<div><dt>Toplam kâr</dt><dd>{_local_number(metrics["profit"])}</dd></div>'
                      f'<div><dt>Kâr marjı</dt><dd>{margin_text}</dd></div>')
    chunks.append('</dl>')
    if 'profit' not in metrics:
        chunks.append('<p class="muted">Kârı incelemek için dosyada kullanılabilir bir kâr sütunu gerekiyor.</p>')

    observed=part['question_results']['summary']['results'][0]['scope']['selected_observed_dates']
    chunks.append('<h2>Hangi dönemde?</h2>')
    if observed['start']:
        start,end=(date.fromisoformat(observed[key]).strftime('%d.%m.%Y') for key in ('start','end'))
        chunks.append(f'<p>Dosyada bu bölüm için {start}–{end} arasında satış kaydı var.</p>')
    else:
        chunks.append('<p>Dönemi görmek için kullanılabilir bir işlem tarihi sütunu gerekiyor.</p>')

    highlights=[]
    for table,label,title in [('category_sales','category','En yüksek satışlı kategori'),
                             ('region_sales','region','En yüksek satışlı bölge')]:
        if tables.get(table):
            top=tables[table][0]
            highlights.append(f'<li>{title} <strong>{e(str(top[label]))}</strong> '
                              f'({_local_number(top["sales"])})</li>')
    if tables.get('monthly_sales') and len(tables['monthly_sales'])>1:
        peak=max(tables['monthly_sales'],key=lambda row:row['sales'])
        highlights.append(f'<li>En yüksek satışlı ay <strong>{e(peak["month"])}</strong> '
                          f'({_local_number(peak["sales"])})</li>')
    if highlights:
        chunks.extend(['<h2>Neler öne çıktı?</h2><ul>',*highlights,'</ul>'])
    return ''.join(chunks)+'</section>'


# Analiz sözlüğünden kullanıcının açabileceği HTML raporunu oluştur.
def render_html(result):
    e=lambda text:html.escape(str(text))
    q=result['quality'];partitions=result['partitions']
    chunks=['<!doctype html><html lang="tr"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">',
      '<title>Satış keşfi</title><style>body{font:16px/1.6 system-ui,sans-serif;color:#172033;background:#f3f6fa;margin:0}main{max-width:1100px;margin:auto;padding:clamp(12px,4vw,30px)}section{background:white;padding:clamp(12px,4vw,24px);margin:20px 0;border-radius:12px}h1,h2,h3{line-height:1.25}img{max-width:100%;height:auto}table{border-collapse:collapse;font-size:14px;width:100%}td,th{border-bottom:1px solid #dde5ef;padding:8px;text-align:left}.scroll{overflow:auto}.warning{background:#fff5dc;padding:12px}code{overflow-wrap:anywhere}.muted{color:#526176}.overview-metrics{display:flex;flex-wrap:wrap;gap:12px}.overview-metrics div{padding:12px 16px;background:#eef4fb;border-radius:8px}.overview-metrics dd{margin:0;font-size:1.3rem;font-weight:650}.report-details>summary{background:white;padding:16px;border-radius:8px;font-weight:650}summary{cursor:pointer}pre{overflow:auto}</style><main>',
      '<h1>Satış keşfi</h1>',f'<p><strong>{e(result["source"]["file"])}</strong> · {_local_number(q["input_rows"],0)} kaynak kaydı</p>']
    mapped=result['config']['mapping'].values()
    if mapped:
        chunks.append('<details><summary>Kullanılan sütunlar</summary><p>'+e(', '.join(mapped))+'</p></details>')
    if q['excluded_records']:
        chunks.append(f'<p class="warning">{_local_number(len(q["excluded_records"]),0)} sorunlu kayıt analiz dışında bırakıldı.</p>')
    if q['status']!='ready':
        chunks.append('<p class="warning">Satış keşfi için dosyadaki veri hatalarını kontrol edin.</p>')
    elif not partitions:
        chunks.append('<p>Seçilen kapsamda satış kaydı bulunamadı.</p>')
    if len(partitions)>1:
        chunks.append('<p class="warning">Para birimleri ayrı ayrı gösteriliyor.</p>')
    chunks.extend(_render_exploration(part) for part in partitions)
    detail_state='' if partitions else ' open'
    chunks.append(f'<details class="report-details"{detail_state}><summary>Ayrıntılı analiz, grafikler ve veri kalitesi</summary><div>')
    status=STATUS_LABELS.get(q['status'],q['status'])
    chunks.append(f'<section><h2>Veri hazırlığı: {e(status)}</h2><p>Kaynak kaydı: {_local_number(q["input_rows"],0)}; '
                  f'analiz edilen: {_local_number(q["analyzed_rows"],0)}; dışarıda bırakılan: {_local_number(len(q["excluded_records"]),0)}.</p>')
    chunks.append(f'<p class="muted">Kaynak dosyanın parmak izi (SHA-256): <code>{e(result["source"]["sha256"])}</code></p>')
    for issue in q['issues']:
        severity=SEVERITY_LABELS.get(issue['severity'],issue['severity'])
        chunks.append(f'<p class="warning">{e(severity)} · {e(issue["field"])}'+(f' · {issue["data_record"]}. veri kaydı' if issue['data_record'] else '')+f': {e(issue["message"])}</p>')
    if q['excluded_records']:chunks.append(f'<p>Dışarıda bırakılan veri kaydı numaraları (başlık satırı sayılmaz): {e(q["excluded_records"])}</p>')
    rows=[{'analysis':CAPABILITY_LABELS.get(name,name),'available':'Evet' if item['available'] else 'Hayır',
           'missing_or_invalid':', '.join(item['missing_or_invalid_fields'])} for name,item in q['capabilities'].items()]
    chunks.append(_table_html(rows));chunks.append('</section>')
    if 'selection' in result:
        selection=result['selection']
        chunks.append(f'<section><h2>Analiz kapsamı</h2><p>Doğrulanan kaynak kaydı: {_local_number(selection["validated_input_records"],0)}; '
                      f'seçilen: {_local_number(selection["selected_records"],0)}; durum: {e(STATUS_LABELS.get(selection["status"],selection["status"]))}.</p><pre>'
                      +e(json.dumps(selection['filters'],ensure_ascii=False,indent=2))+'</pre></section>')
    if len(result['partitions'])>1:chunks.append('<p class="warning">Birden fazla para birimi ayrı ayrı raporlanır. Para birimleri birleştirilmez ve kur çevirisi yapılmaz.</p>')
    for partition,part in enumerate(result['partitions']):
        unit=e(_unit_label(part['unit']))
        chunks.append(f'<section><h2>Sonuçlar — {unit}</h2>')
        chunks.append(_table_html([{**part['metrics'],'unit':_unit_label(part['metrics']['unit'])}]))
        for note in part['notes']:chunks.append(f'<p class="muted">{e(note)}</p>')
        for item in part['findings']:chunks.append(f'<p><strong>Bulgu:</strong> {e(item)}</p>')
        if 'product_contribution' in part:
            chunks.append(render_contribution(part['product_contribution'],part['unit'],partition))
        for chart in part['charts']:
            chunks.append(f'<h3>{e(chart["title"])}</h3><img alt="{e(chart["title"])}" src="data:image/png;base64,{chart["image"]}"><p>{e(chart["explanation"])}</p>')
        for name,table in part['tables'].items():
            if name=='period_comparison':
                comparison_result=part['question_results']['period_comparison']['results'][0]
                periods=comparison_result.get('periods')
                if periods:
                    a,b=periods['baseline'],periods['current']
                    chunks.append(f'<p><strong>Karşılaştırılan dönemler:</strong> önceki {e(a["start"])} – {e(a["end"])} ({_local_number(a["records"],0)} kayıt); '
                                  f'sonraki {e(b["start"])} – {e(b["end"])} ({_local_number(b["records"],0)} kayıt). Marj değişimi puan olarak verilir.</p>')
                drivers=comparison_result.get('sales_decomposition')
                if drivers:
                    chunks.append(f'<p><strong>Satış değişiminin kaynakları ({e(_method_label(drivers["method"]))} ayrıştırma):</strong> '
                        f"sipariş sayısı {_local_number(drivers['baseline_orders'],0)} → {_local_number(drivers['current_orders'],0)}; "
                        f"ortalama sipariş tutarı {_local_number(drivers['baseline_average_order_value'])} → {_local_number(drivers['current_average_order_value'])} {unit}; "
                        f"sipariş sayısının katkısı {_local_number(drivers['order_count_effect'])} {unit}; "
                        f"ortalama sipariş tutarının katkısı {_local_number(drivers['average_order_value_effect'])} {unit}; "
                        f"toplam satış değişimi {_local_number(drivers['total_sales_change'])} {unit}.</p>")
            chunks.append(f'<h3>{e(TABLE_TITLES.get(name,name.replace("_"," ")))}</h3><div class="scroll">'+_table_html(table)+'</div>')
        chunks.append('<details><summary>Yapılandırılmış analiz kapsamı, filtreler, birimler ve uyarılar (JSON)</summary><pre>'+e(json.dumps(part.get('question_results',{}),ensure_ascii=False,indent=2,allow_nan=False))+'</pre></details>')
        chunks.append('</section>')
    chunks.append('<section><h2>Tanımlar ve kısıtlar</h2><p>Satış, kaynaktaki işaretli tutarların toplamıdır. Kâr, dosyadaki kâr sütunudur. '
                  'Marj, toplam kâr / toplam satış × 100’dür; net satış sıfır veya negatifse hesaplanamaz. '
                  'Brüt zarar, kârlı satırlar mahsup edilmeden önce satır düzeyindeki negatif kârların toplam büyüklüğüdür. '
                  'Satırlar ancak kaynak dosya bu yapıdaysa sipariş satırıdır; her satır otomatik olarak ayrı bir sipariş sayılmaz.</p>')
    for text in result['limitations']:chunks.append(f'<p>{e(text)}</p>')
    chunks.append('<details><summary>Onaylanan içe aktarma ayarları</summary><pre>'+e(json.dumps(result['config'],ensure_ascii=False,indent=2))+'</pre></details></section></div></details></main></html>')
    return ''.join(chunks)

# Kayıt listesini Türkçe sütun başlıkları ve Türkçe sayı biçimiyle HTML tabloya çevir.
def _table_html(rows):
    frame=pd.DataFrame(rows)
    if 'profit_status' in frame:frame['profit_status']=frame.profit_status.map(lambda v:PROFIT_STATUS_LABELS.get(v,v))
    if 'metric' in frame:frame['metric']=frame.metric.map(lambda v:COLUMN_LABELS.get(v,v))
    frame=frame.rename(columns=lambda c:COLUMN_LABELS.get(c,c))
    return frame.to_html(index=False,escape=True,na_rep='Hesaplanamadı',float_format=_local_number)

# Analizi çalıştırıp HTML raporunu ve istenirse sayısal JSON çıktısını yaz.
def write_report(source,config,html_path,json_path=None,*,filters=None,comparison=None):
    source=Path(source);html_path=Path(html_path)
    targets=[html_path]+([Path(json_path)] if json_path else [])
    if len({t.resolve() for t in targets})!=len(targets) or any(t.resolve()==source.resolve() for t in targets):
        raise ValueError('Report outputs must be distinct and may not overwrite the input file.')
    # Sayısal sonucu bir kez üret. HTML ve JSON aynı hesap sonucundan hazırlanır.
    result=build_analysis(source,config,filters=filters,comparison=comparison)
    content=render_html(result)
    for target in targets:target.parent.mkdir(parents=True,exist_ok=True)
    html_path.write_text(content,encoding='utf-8')
    if json_path:
        light={**result,'partitions':[{**part,'charts':[{k:v for k,v in c.items() if k!='image'} for c in part['charts']]} for part in result['partitions']]}
        Path(json_path).write_text(json.dumps(light,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    return result
