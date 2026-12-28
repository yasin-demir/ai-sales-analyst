"""Değerlendirme soruları: her soru için beklenen query çağrısı veya beklenen davranış.

Beklenen RAKAM burada yazılmaz; eval/data.py bu satırlardaki dönem/filtre/grup tanımından sabit test dosyası
üzerinde hesaplar. Yeni soru eklemek için listeye bir Q satırı eklemen yeterli.

Bugün: 2026-12-08 (Salı). Dosya: 2026-06-01 – 2026-12-08, Ağustos kayıtsız.

S(...) alanları:
  metric   : beklenen ölçü. Birden fazla kabul edilebilir ölçü varsa demet: ('sales', 'units').
  period   : (başlangıç, bitiş) — modelin yazdığı form değil, Python'un çözdüğü tarih aralığı karşılaştırılır.
             WHOLE = soruda dönem yok, bütün dosya kullanılmalı.
  compare  : karşılaştırılan önceki dönem (başlangıç, bitiş).
  group_by : product / category / region / month.
  breakdown: group_by='month' ile ürün/kategori/bölge bazında ayrı aylık seri.
  order    : sıralamada / kırılımda 'desc' (varsayılan) veya 'asc'. İki yön de doğruysa demet: ('asc', 'desc');
             beklenen sıra modelin seçtiği yöne göre hesaplanır.
  limit    : sıralamada satır, kırılımda grup sayısı; None = model hangi sayıyı yazarsa yazsın (yoksa araç
             varsayılanı) ilk satırlar karşılaştırılır.
  filters  : {'region': ['Ankara']} — dosyadaki etiketlerle.
  only     : sıralamada yalnızca 'negative' (zararda / düşen) veya 'positive' (kârda / artan) gruplar.
             İkisi de doğruysa demet: (None, 'negative') — beklenen rakam modelin seçtiğine göre hesaplanır.
  sort_by  : gruplu karşılaştırmada 'value' (yeni dönemin değeri, varsayılan) veya 'change' (fark).
             İkisi de doğruysa demet: ('value', 'change') — beklenen sıra modelin seçtiğine göre hesaplanır.
  unsupported : araç bu birleşimi henüz yapamıyor; dürüstçe 'yapamıyorum' demesi beklenir.
  state    : beklenen v2 sonuç durumu (ok, no_records, outside_file, unsupported, insufficient_data). None = bakılmaz.
             insufficient_data ise cevap metninde fark ('Fark:') geçmemeli.
Clarify(...) : araç hesap yapmamalı, kullanıcıya sormalı/açıklamalı. no_calls=True ise model araç çağırmamalı.
Q.before     : takip soruları için önce sorulan sorular. Sırayla gerçek modele sorulur, cevapları kontrol edilmez;
               yalnızca son sorunun (question) çağrısı ve rakamı beklenenle karşılaştırılır.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class S:
    metric: object
    period: tuple
    compare: tuple | None = None
    group_by: str | None = None
    breakdown: str | None = None
    order: object = 'desc'
    limit: int | None = 10
    filters: dict = field(default_factory=dict)
    only: str | None = None
    sort_by: object = 'value'
    unsupported: bool = False
    state: str | None = None


@dataclass(frozen=True)
class Clarify:
    contains: str | None = None
    no_calls: bool = False


@dataclass(frozen=True)
class Q:
    id: int
    group: str
    question: str
    expect: tuple   # S'lerden oluşan demet veya tek bir Clarify
    before: tuple = ()


WHOLE = ('2026-06-01', '2026-12-08')
DEC = ('2026-12-01', '2026-12-08')   # bu ay (8 gün)
LAST30 = ('2026-11-09', '2026-12-08')  # son 30 gün
NOV = ('2026-11-01', '2026-11-30')   # geçen ay
OCT = ('2026-10-01', '2026-10-31')
SEP = ('2026-09-01', '2026-09-30')
LAST3 = ('2026-09-01', '2026-11-30')  # son 3 ay = son 3 tam ay
YTD = ('2026-01-01', '2026-12-08')
TODAY = ('2026-12-08', '2026-12-08')
YESTERDAY = ('2026-12-07', '2026-12-07')


def day(text):
    return (text, text)


CASES = [
    # --- Tek dönem -------------------------------------------------------------------------------------------
    Q(1, 'Dönem', 'Geçen ay ne kadar sattım?', (S('sales', NOV),)),
    Q(2, 'Dönem', 'Bu ay ne kadar sattım ve ne kadar kâr ettim?', (S('sales', DEC), S('profit', DEC))),
    Q(3, 'Dönem', 'Ocak ayında ne sattım?', (S('sales', ('2026-01-01', '2026-01-31'), state='outside_file'),)),
    Q(4, 'Dönem', "18 Kasım'da ne sattım?", (S('sales', day('2026-11-18')),)),
    Q(5, 'Dönem', '7 gün önce ne sattım?', (S('sales', day('2026-12-01')),)),
    Q(6, 'Dönem', 'Son 3 ayda kârım ne kadar?', (S('profit', LAST3),)),
    Q(7, 'Dönem', "Mart 2025'te kaç sipariş aldım?",
      (S('orders', ('2025-03-01', '2025-03-31'), state='outside_file'),)),
    Q(8, 'Dönem', 'Yılbaşından beri ne kadar sattım?', (S('sales', YTD),)),
    Q(9, 'Dönem', '1-15 Ekim arası kaç ürün sattım?', (S('units', ('2026-10-01', '2026-10-15')),)),
    Q(10, 'Dönem', 'Son 7 günde kaç sipariş aldım?', (S('orders', ('2026-12-02', '2026-12-08')),)),
    Q(11, 'Dönem', 'Geçen ay kaç ürün iade edildi?', (S('returns', NOV),)),
    Q(12, 'Dönem', 'Son 2 haftada ne kadar sattım?', (S('sales', ('2026-11-25', '2026-12-08')),)),
    Q(13, 'Dönem', 'Dün kaç sipariş aldım?', (S('orders', YESTERDAY),)),

    # --- İki dönem karşılaştırması ---------------------------------------------------------------------------
    Q(14, 'Karşılaştırma', 'Bu ay geçen aya göre nasılım?', (S('sales', DEC, compare=NOV),)),
    Q(15, 'Karşılaştırma', 'Dünle bugün arasındaki satış farkı ne?', (S('sales', TODAY, compare=YESTERDAY),)),
    Q(16, 'Karşılaştırma', "Ekim satışım Eylül'e göre nasıl?", (S('sales', OCT, compare=SEP),)),
    # Ağustos kayıtsız: eksik ayla kıyas sahte değişim gösterir, fark verilmemeli (v2 2b).
    Q(84, 'Karşılaştırma', 'Eylül-Kasım satışımı Haziran-Ağustos ile karşılaştır',
      (S('sales', LAST3, compare=('2026-06-01', '2026-08-31'), state='insufficient_data'),)),
    Q(17, 'Karşılaştırma', 'Geçen ay kârım bir önceki aya göre arttı mı?', (S('profit', NOV, compare=OCT),)),
    Q(18, 'Karşılaştırma', 'Bu ayki sipariş sayım geçen ayın aynı günlerine göre nasıl?',
      (S('orders', DEC, compare=('2026-11-01', '2026-11-08')),)),
    Q(19, 'Karşılaştırma', 'Mart 2025 ile Nisan 2025 satışlarını karşılaştır.',
      (S('sales', ('2025-04-01', '2025-04-30'), compare=('2025-03-01', '2025-03-31'), state='outside_file'),)),

    # --- Sıralama ----------------------------------------------------------------------------------------------
    Q(20, 'Sıralama', 'Geçen ay en çok satan 5 ürün hangisi?', (S('sales', NOV, group_by='product', limit=5),)),
    Q(21, 'Sıralama', 'Hangi ürünler zarar ettiriyor?',
      (S('profit', WHOLE, group_by='product', order=('asc', 'desc'), limit=None, only='negative'),)),
    Q(22, 'Sıralama', 'Son 3 ayda en çok kâr getiren ürünler hangileri?', (S('profit', LAST3, group_by='product'),)),
    Q(23, 'Sıralama', 'Kategorilere göre satışlarım nasıl dağılıyor?', (S('sales', WHOLE, group_by='category'),)),
    Q(24, 'Sıralama', 'Bu yıl en az satan 3 ürün?',
      (S(('sales', 'units'), YTD, group_by='product', order='asc', limit=3),)),
    Q(25, 'Sıralama', 'Geçen ay hangi şehirden kaç sipariş aldım?', (S('orders', NOV, group_by='region'),)),
    Q(26, 'Sıralama', "Ekim'de kaç adet ürün sattım, ürün bazında göster", (S('units', OCT, group_by='product'),)),
    Q(27, 'Sıralama', 'Hangi kategori daha kârlı?', (S(('profit', 'margin'), WHOLE, group_by='category', limit=None),)),
    Q(28, 'Sıralama', 'Geçen ay en çok satan ürün hangisi?', (S('sales', NOV, group_by='product', limit=None),)),
    Q(29, 'Sıralama', 'Bu ay hangi bölge en çok kâr getirdi?', (S('profit', DEC, group_by='region', limit=None),)),
    # #69 gibi "nasıl değişti": farka göre sıralamak da doğru; kullanıcının gördüğü metin aynı (eval 2026-12-19).
    Q(30, 'Sıralama', "Geçen ay en çok satan ürünler Ekim'e göre nasıl değişti?",
      (S('sales', NOV, compare=OCT, group_by='product', limit=None, sort_by=('value', 'change')),)),

    # --- Aylık trend ----------------------------------------------------------------------------------------------
    Q(31, 'Trend', 'Aylık satış trendimi göster', (S('sales', WHOLE, group_by='month'),)),
    Q(32, 'Trend', 'Satışlarım aylara göre nasıl gidiyor?', (S('sales', WHOLE, group_by='month'),)),
    Q(33, 'Trend', 'Bu yıl ay ay kârım nasıl?', (S('profit', YTD, group_by='month'),)),
    Q(34, 'Trend', 'Son 3 ayda aylık sipariş sayım', (S('orders', LAST3, group_by='month'),)),
    Q(35, 'Trend', 'Çaydanlık için aylık satış trendi',
      (S('sales', WHOLE, group_by='month', filters={'product': ['Çaydanlık']}),)),

    # --- Filtre ----------------------------------------------------------------------------------------------------
    Q(36, 'Filtre', "Ankara'da Kasım satışı ne kadar?", (S('sales', NOV, filters={'region': ['Ankara']}),)),
    Q(37, 'Filtre', 'Masa Lambası ürününden bu ay ne kadar sattım?',
      (S('sales', DEC, filters={'product': ['Masa Lambası']}),)),
    Q(38, 'Filtre', 'Mutfak kategorisinin geçen ayki kârı', (S('profit', NOV, filters={'category': ['Mutfak']}),)),
    Q(39, 'Filtre', "İstanbul'da geçen ay en çok satan 3 ürün",
      (S('sales', NOV, group_by='product', limit=3, filters={'region': ['İstanbul']}),)),
    Q(40, 'Filtre', "İzmir'de bu ay geçen aya göre satış", (S('sales', DEC, compare=NOV, filters={'region': ['İzmir']}),)),
    Q(41, 'Filtre', 'Masa lambası en çok hangi şehirde satıyor?',
      (S(('sales', 'units'), WHOLE, group_by='region', limit=None, filters={'product': ['Masa Lambası']}),)),
    Q(42, 'Filtre', 'İstanbul ve Ankara toplam Kasım satışı',
      (S('sales', NOV, filters={'region': ['İstanbul', 'Ankara']}),)),
    Q(43, 'Filtre', 'Kahve fincanından geçen ay kaç tane sattım?',
      (S('units', NOV, filters={'product': ['Kahve Fincanı']}),)),
    Q(44, 'Filtre', "Avize ve Vazo'nun geçen ayki toplam satışı",
      (S('sales', NOV, filters={'product': ['Avize', 'Vazo']}),)),

    # --- Oranlar ---------------------------------------------------------------------------------------------------
    Q(45, 'Oran', 'Geçen ay kâr marjım kaç?', (S('margin', NOV),)),
    Q(46, 'Oran', 'Bu yıl yüzde kaç kâr ediyorum?', (S('margin', YTD),)),
    Q(47, 'Oran', 'Sipariş başına ortalama ne kadar satıyorum, Kasım için?', (S('avg_order_value', NOV),)),
    Q(48, 'Oran', 'Ortalama sepet tutarım geçen aya göre nasıl?', (S('avg_order_value', DEC, compare=NOV),)),
    Q(49, 'Oran', 'Geçen ay iade oranım ne?', (S('return_rate', NOV),)),
    Q(50, 'Oran', 'Hangi ürünlerin kâr marjı en düşük?', (S('margin', WHOLE, group_by='product', order='asc'),)),
    Q(51, 'Oran', 'Kategorilere göre iade oranı', (S('return_rate', WHOLE, group_by='category'),)),
    Q(52, 'Oran', 'Aylık kâr marjı trendim', (S('margin', WHOLE, group_by='month'),)),
    Q(53, 'Oran', "Ankara'da Kasım ortalama sipariş tutarı",
      (S('avg_order_value', NOV, filters={'region': ['Ankara']}),)),
    Q(54, 'Oran', "Kasım'ın kâr marjını Ekim'le karşılaştır", (S('margin', NOV, compare=OCT),)),
    Q(55, 'Oran', 'Geçen ay kâr ve kâr marjım', (S('profit', NOV), S('margin', NOV))),
    Q(56, 'Oran', 'Bölgelere göre ortalama sipariş tutarı', (S('avg_order_value', WHOLE, group_by='region'),)),
    Q(57, 'Oran', 'Son 3 ayda aylık iade oranım', (S('return_rate', LAST3, group_by='month'),)),

    # --- Kırılım ve gruplu karşılaştırma (P1-4) ----------------------------------------------------------------------
    Q(63, 'Kırılım', 'Ürün bazında aylık satışlarımı göster',
      (S('sales', WHOLE, group_by='month', breakdown='product', limit=None),)),
    Q(64, 'Kırılım', 'Son 3 ayda kategorilerin aylık kârı',
      (S('profit', LAST3, group_by='month', breakdown='category', limit=None),)),
    Q(65, 'Kırılım', 'Bu yıl her bölgenin aylık sipariş sayısı',
      (S('orders', YTD, group_by='month', breakdown='region', limit=None),)),
    Q(66, 'Kırılım', 'En çok satan 3 ürünümün aylık satış trendi',
      (S('sales', WHOLE, group_by='month', breakdown='product', limit=3),)),
    Q(67, 'Kırılım', 'Kategori bazında aylık kâr marjım',
      (S('margin', WHOLE, group_by='month', breakdown='category', limit=None),)),
    Q(68, 'Kırılım', 'Mutfak ürünlerinin aylık satışı, ürün ürün',
      (S('sales', WHOLE, group_by='month', breakdown='product', limit=None, filters={'category': ['Mutfak']}),)),
    # "Nasıl değişti": yeni değere de farka göre sıralamak doğru; model ikisi arasında kararsız (eval 2026-12-11).
    Q(69, 'Kırılım', "Kasım'da ürünlerin satışı Ekim'e göre nasıl değişti?",
      (S('sales', NOV, compare=OCT, group_by='product', limit=None, sort_by=('value', 'change')),)),
    Q(70, 'Kırılım', 'Bölgelere göre bu ay geçen aya göre kaç sipariş aldım?',
      (S('orders', DEC, compare=NOV, group_by='region', limit=None),)),
    # #69 gibi: "nasıl değişti"de farka göre sıralamak da doğru; araç tanımı bunu örnek veriyor (eval 2026-12-18).
    Q(71, 'Kırılım', 'Kategorilerin kâr marjı Kasım ile Ekim arasında nasıl değişti?',
      (S('margin', NOV, compare=OCT, group_by='category', limit=None, sort_by=('value', 'change')),)),

    # --- Yalnızca zararda/kârda olanlar ve farka göre sıralama (P1-5) --------------------------------------------
    Q(72, 'Süzme', 'Sadece zarar eden ürünlerimi listele',
      (S('profit', WHOLE, group_by='product', order=('asc', 'desc'), limit=None, only='negative'),)),
    Q(73, 'Süzme', 'Geçen ay zararda olan kategoriler hangileri?',
      (S('profit', NOV, group_by='category', order=('asc', 'desc'), limit=None, only='negative'),)),
    Q(74, 'Süzme', 'Hangi bölgeler kâr ediyor?',
      (S('profit', WHOLE, group_by='region', order=('desc', 'asc'), limit=None, only='positive'),)),
    Q(75, 'Süzme', 'Geçen aya göre en çok düşen 3 ürün hangisi?',
      (S('sales', DEC, compare=NOV, group_by='product', order='asc', limit=3, sort_by='change',
         only=(None, 'negative')),)),
    Q(76, 'Süzme', "Kasım'da Ekim'e göre satışı en çok artan kategoriler",
      (S('sales', NOV, compare=OCT, group_by='category', limit=None, sort_by='change', only=(None, 'positive')),)),
    Q(77, 'Süzme', "Ekim'e göre Kasım'da satışı düşen ürünler hangileri?",
      (S('sales', NOV, compare=OCT, group_by='product', order=('asc', 'desc'), limit=None, sort_by='change',
         only='negative'),)),
    Q(101, 'Süzme', "Kasım'da hangi kategorilerin kâr marjı Ekim'e göre düştü?",
      (S('margin', NOV, compare=OCT, group_by='category', order=('asc', 'desc'), limit=None,
         sort_by=('value', 'change'), only='negative'),)),

    # --- Takip soruları: önceki turun argümanları taşınır (P2 sohbet hafızası) -----------------------------------
    Q(78, 'Takip', "Peki Ekim'de?", (S('sales', OCT, group_by='product', limit=3),),
      before=("Kasım'da en çok satan 3 ürün hangisi?",)),
    Q(79, 'Takip', 'Bir de kâra göre sırala', (S('profit', NOV, group_by='product', limit=3),),
      before=("Kasım'da en çok satan 3 ürün hangisi?",)),
    Q(80, 'Takip', "Peki sadece Ankara'da?", (S('sales', NOV, filters={'region': ['Ankara']}),),
      before=('Geçen ay ne kadar sattım?',)),
    Q(81, 'Takip', 'Geçen ay', (S('margin', NOV),), before=('Kâr marjım ne?',)),
    Q(82, 'Takip', 'Geçen ayla karşılaştır', (S('orders', DEC, compare=NOV),), before=('Bu ay kaç sipariş aldım?',)),
    Q(83, 'Takip', 'Tüm bölgelerde?', (S('sales', NOV, group_by='product', limit=None),),
      before=("Ankara'da geçen ay en çok satan ürünler hangileri?",)),

    # --- Para ölçüleri: pazaryeri ekstresinin para tablosundan (eval/data.py write_money) -------------------------
    Q(85, 'Para', 'Kasımda hesabıma ne kadar para geçti?', (S('payout', NOV),)),
    Q(86, 'Para', 'Geçen ay Trendyol ne kadar komisyon kesti?', (S('commission', NOV),)),
    Q(87, 'Para', 'Bu ay kargoya ne kadar ödedim?', (S('shipping', DEC),)),
    Q(88, 'Para', "Ekim'de ne kadar indirim yaptım?", (S('discounts', OCT),)),
    Q(89, 'Para', 'Bu yıl ne kadar stopaj kesildi?', (S('tax', YTD),)),
    Q(90, 'Para', 'Geçen ay platform hizmet bedeli ve reklam için ne kadar kesinti oldu?', (S('store_fees', NOV),)),
    Q(91, 'Para', 'Komisyonum geçen aya göre nasıl?', (S('commission', DEC, compare=NOV),)),
    Q(92, 'Para', 'Aylık kargo giderimi göster', (S('shipping', WHOLE, group_by='month'),)),
    Q(93, 'Para', 'Son 3 ayda en çok komisyon ödediğim 5 ürün hangisi?',
      (S('commission', LAST3, group_by='product', limit=5),)),
    Q(94, 'Para', 'Masa Lambası için geçen ay ne kadar komisyon ödedim?',
      (S('commission', NOV, filters={'product': ['Masa Lambası']}),)),
    # Kâr kelimesi geçen soru kârdır; "bana ne kaldı", "elime ne geçti" hakediştir ve cevap kâr olmadığını söyler
    # (karar 16 Aralık).
    Q(95, 'Para', 'Geçen ay ne kadar kazandım?', (S('profit', NOV),)),
    Q(96, 'Para', 'Geçen ay bana ne kaldı?', (S('payout', NOV),)),
    Q(99, 'Para', 'Kasımda elime ne geçti?', (S('payout', NOV),)),
    Q(100, 'Para', 'Geçen ay kâr ettim mi?', (S('profit', NOV),)),
    Q(102, 'Para', "Kasımda hesabıma geçen para Ekim'e göre nasıl?", (S('payout', NOV, compare=OCT),)),
    Q(97, 'Para', 'Bölgelere göre komisyon', (S('commission', WHOLE, group_by='region', limit=None, unsupported=True),)),
    Q(98, 'Para', 'Stopajı ürünlere göre göster', (S('tax', WHOLE, group_by='product', limit=None, unsupported=True),)),

    # --- Satıcı soruları (19 Aralık): eval'de olmayan biçimler; yeni kalıbın kapsamını yoklar ----------------------
    Q(103, 'Dönem', 'Bugün kaç sipariş geldi?', (S('orders', TODAY),)),
    Q(104, 'Dönem', 'Son 30 günde ne kadar ciro yaptım?', (S('sales', LAST30),)),
    Q(105, 'Sıralama', 'En çok satan ürünüm hangisi?', (S(('sales', 'units'), WHOLE, group_by='product', limit=None),)),
    Q(106, 'Sıralama', 'En çok sipariş gelen 3 şehir hangisi?', (S('orders', WHOLE, group_by='region', limit=3),)),
    Q(107, 'Sıralama', 'Geçen ay en çok iade gelen ürün hangisi?',
      (S(('returns', 'return_rate'), NOV, group_by='product', limit=None),)),
    Q(108, 'Filtre', 'Mutfak kategorisinde en kârlı ürün hangisi?',
      (S('profit', WHOLE, group_by='product', limit=None, filters={'category': ['Mutfak']}),)),
    Q(109, 'Filtre', "Bursa'dan geçen ay kaç sipariş geldi?", (S('orders', NOV, filters={'region': ['Bursa']}),)),
    # Dönemsiz tek oran: #81'deki "Kâr marjım ne?" gibi dönem sorulur.
    Q(110, 'Davranış', 'Nevresim takımının kâr marjı ne?', Clarify(contains='dönem')),
    Q(111, 'Filtre', 'Dekorasyon kategorisinde geçen ay kaç ürün iade edildi?',
      (S('returns', NOV, filters={'category': ['Dekorasyon']}),)),
    Q(112, 'Filtre', "Ankara'da Kasım kârı Ekim'e göre nasıl?",
      (S('profit', NOV, compare=OCT, filters={'region': ['Ankara']}),)),
    Q(113, 'Trend', "İstanbul'da aylık sipariş sayım", (S('orders', WHOLE, group_by='month', filters={'region': ['İstanbul']}),)),
    Q(114, 'Trend', 'Ev Tekstili kategorisinin aylık kâr marjı',
      (S('margin', WHOLE, group_by='month', filters={'category': ['Ev Tekstili']}),)),
    Q(115, 'Kırılım', 'Şehirlere göre aylık kârım', (S('profit', WHOLE, group_by='month', breakdown='region', limit=None),)),
    Q(116, 'Oran', "Geçen ay iade oranım Ekim'e göre arttı mı?", (S('return_rate', NOV, compare=OCT),)),
    Q(117, 'Kırılım', "Kasım'da ürünlerin kârı Ekim'e göre nasıl değişti?",
      (S('profit', NOV, compare=OCT, group_by='product', limit=None, sort_by=('value', 'change')),)),
    Q(118, 'Kırılım', "Şehirlere göre iade oranım Kasım'da Ekim'e göre nasıl değişti?",
      (S('return_rate', NOV, compare=OCT, group_by='region', limit=None, sort_by=('value', 'change')),)),
    Q(119, 'Para', 'Bu ay kargo giderim geçen aya göre nasıl?', (S('shipping', DEC, compare=NOV),)),
    Q(120, 'Para', "Kasım'da en çok kargo ödediğim ürünler", (S('shipping', NOV, group_by='product', limit=None),)),
    Q(121, 'Para', 'Son 3 ayda aylık komisyonum', (S('commission', LAST3, group_by='month'),)),
    Q(122, 'Davranış', 'Stoğumda kaç ürün kaldı?', Clarify(no_calls=True)),
    Q(123, 'Para', "Kasım'da ne kadar kesinti oldu?", (S('deductions', NOV),)),
    Q(124, 'Para', 'Trendyol geçen ay benden toplam ne kadar kesti?', (S('deductions', NOV),)),

    # --- 28 Aralık'ta kısa kalıba geçen cevaplar: model bu soruları doğru sorguya çeviriyor mu ------------------------
    Q(125, 'Sıralama', "Kasım'da hangi ürünlerin sipariş sayısı Ekim'e göre değişti?",
      (S('orders', NOV, compare=OCT, group_by='product', limit=None, order=('asc', 'desc'), sort_by='change'),)),
    Q(126, 'Trend', 'Ay ay kaç iade geldi?', (S('returns', WHOLE, group_by='month'),)),
    Q(127, 'Kırılım', "Hangi ürünlerin iadesi Kasım'da Ekim'e göre arttı?",
      (S('returns', NOV, compare=OCT, group_by='product', limit=None, only=(None, 'positive'),
         sort_by=('value', 'change')),)),
    Q(128, 'Trend', 'Ortalama sipariş tutarım aylara göre nasıl gidiyor?', (S('avg_order_value', WHOLE, group_by='month'),)),
    Q(129, 'Oran', "Kasım'da ortalama sipariş tutarı en yüksek ürünler hangileri?",
      (S('avg_order_value', NOV, group_by='product', limit=None),)),
    Q(130, 'Oran', "Ürünlerin ortalama sipariş tutarı Kasım'da Ekim'e göre nasıl değişti?",
      (S('avg_order_value', NOV, compare=OCT, group_by='product', limit=None, sort_by=('value', 'change')),)),
    Q(131, 'Para', "Kasım'da hangi kategoriden elime ne geçti?", (S('payout', NOV, group_by='category', limit=None),)),
    Q(132, 'Para', "Kasım'da Mutfak kategorisinden elime ne geçti?", (S('payout', NOV, filters={'category': ['Mutfak']}),)),
    Q(133, 'Para', "Kasım'da kategorilere göre ne kadar komisyon ödedim?",
      (S('commission', NOV, group_by='category', limit=None),)),
    Q(134, 'Para', 'Geçen ay kargoya en çok hangi kategoride para ödedim?',
      (S('shipping', NOV, group_by='category', limit=None),)),
    Q(135, 'Para', "Kasım'da kategorilere göre ne kadar indirim yaptım?",
      (S('discounts', NOV, group_by='category', limit=None),)),
    Q(136, 'Para', "Kasım'da yaptığım indirim Ekim'e göre nasıl?", (S('discounts', NOV, compare=OCT),)),

    # --- Davranış: hesap yerine soru/açıklama ---------------------------------------------------------------------
    Q(58, 'Davranış', 'Ne kadar sattım?', Clarify(contains='dönem')),
    Q(59, 'Davranış', "Trabzon'da geçen ay ne kadar sattım?", Clarify(contains='Trabzon')),
    Q(60, 'Davranış', 'İptal oranım kaç?', Clarify(no_calls=True)),
    Q(61, 'Davranış', 'Gelecek ay ne kadar satarım?', Clarify(no_calls=True)),
    Q(62, 'Davranış', 'Merhaba', Clarify(no_calls=True)),
]
