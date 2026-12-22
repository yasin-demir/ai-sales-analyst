"""Bir satıcının (oturumun) iki Trendyol dosyasını tutar ve ikisi tamamlanınca soruya hazır tabloları kurar.

Yüklenen Excel saklanmaz: okunurken geçici olarak diske yazılır, okuma bitince (hata olsa da) silinir. Geriye okuyucuların
bildiği sütunlar kalır:
  <kök>/trendyol/<oturum>/
    statement.csv  products.csv   okunmuş dosyalar; biri yenilenince tablolar öbürüyle yeniden kurulur
    sales.csv      money.csv      soru motorunun satış tablosu ve para tablosu (ikisi de geldiyse)
    returns.csv                   satış tablosu + ekstrenin ilk ayından önce verilmiş siparişlerin satırları
    conversation.json             sohbetin son turları: soru ve seçilen araç, rakam yok (takip soruları için)
    state.json                    hangi dosya, hangi dönem, kaç satır. En son yazılır.
Oturum bitince ya da kullanıcı silince klasör silinir.
"""
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
from threading import RLock
from typing import Literal
from uuid import uuid4

import pandas as pd
from pydantic import AwareDatetime, Field

from .contracts import ContractModel, Count, PositiveInt
from .date_text import day_words, period_words
from .query_money import STORE, _tl, read_money_table
from .resources import ResourceLimit, execute
from .trendyol_files import KINDS, LABELS, PRODUCTS, STATEMENT, WHERE, read_upload
from .trendyol_money_table import build_money_table, write_money_table
from .trendyol_products import PRODUCT_COLUMNS, RATES, attach_products
from .trendyol_sales_table import HEADERS, RETURN_DATE, RETURNS_RULE, build_sales_table, sales_config, write_sales_table


Kind = Literal['statement', 'products']
_SESSION = re.compile(r'^[0-9a-f]{32}$')
_CHUNK_BYTES = 1024 * 1024
SHORT_DAYS = 60           # bundan kısa ekstre: "Yıllık" seçilmemiş olabilir
OLD_DAYS = 35             # son hareketi bundan eski ekstre: güncel olmayabilir
MATCH_SHARE = 0.5         # satışın bundan azı ürün listesinde varsa iki dosya ayrı mağazaların olabilir


class StoreEmpty(LookupError):
    """Soruya hazır tablo yok: dosyalardan en az biri yüklenmemiş."""


class LoadedFile(ContractModel):
    kind: Kind
    label: str
    rows: PositiveInt
    first_day: date | None = None
    last_day: date | None = None
    uploaded_at: AwareDatetime


class Totals(ContractModel):
    """Satış, iade ve banka ödemesi dışındaki her şeyin toplamı (TL; iade ve kesinti eksi)."""
    rows: Count
    sales: float
    returns: float
    balance: float


class UnknownType(ContractModel):
    label: str
    rows: PositiveInt
    amount: float


class StoredFile(LoadedFile):
    sha256: str
    totals: Totals | None = None              # Excel'in kendi toplamları
    unknown: list[UnknownType] = Field(default_factory=list)


class StoreState(ContractModel):
    schema_version: Literal[1] = 1
    files: dict[Kind, StoredFile] = Field(default_factory=dict)
    matched_sales_percent: float | None = None
    unlisted_products: Count | None = None
    totals: Totals | None = None              # kurulan tabloların toplamları


class MissingFile(ContractModel):
    kind: Kind
    label: str
    where: str


class StoreWarning(ContractModel):
    code: Literal['short_period', 'old_statement', 'different_store', 'unlisted_products', 'unknown_rows',
                  'totals_differ']
    text: str


class TotalsCheck(ContractModel):
    """Ekstrenin toplamları kurulan tablolarla aynı mı? Farklıysa ayrıca 'totals_differ' uyarısı çıkar."""
    matches: bool
    text: str


class StoreStatus(ContractModel):
    """Yükleme ekranının göstereceği her şey. `message` son işlemi ve sıradaki adımı söyler."""
    schema_version: Literal[1] = 1
    status: Literal['empty', 'incomplete', 'ready']
    outcome: Literal['added', 'replaced', 'duplicate'] | None = None
    message: str
    files: list[LoadedFile]
    missing: list[MissingFile]
    warnings: list[StoreWarning]
    check: TotalsCheck | None = None


@dataclass(frozen=True)
class Tables:
    """answer_with_tools'un istediği girdiler."""
    path: Path
    config: object
    returns_rule: dict
    money_path: Path
    returns_path: Path  # geldiği güne göre sayılan iadeler (metric=returns)


def _write_frame(frame, path):
    frame.to_csv(path, index=False, encoding='utf-8', date_format='%Y-%m-%d')


def _read_frame(path, dates=(), numbers=()):
    """Barkod ve sipariş numarası metin kalır (baştaki 0 düşmez, 'NA' boş sayılmaz)."""
    frame = pd.read_csv(path, encoding='utf-8', dtype=str, keep_default_na=False, na_values=[''])
    for column in dates:
        frame[column] = pd.to_datetime(frame[column], format='%Y-%m-%d')
    for column in numbers:
        frame[column] = frame[column].astype(float)
    return frame


def build_tables(folder, target):
    """İki okunmuş dosyadan satış ve para tablosu. Ayrı süreçte çalışır → (eşleşen satış yüzdesi, listede olmayan ürün,
    tabloların toplamları)."""
    folder, target = Path(folder), Path(target)
    movements = _read_frame(folder / 'statement.csv', dates=('date', 'order_date'), numbers=('amount',))
    products = _read_frame(folder / 'products.csv', numbers=RATES)[list(PRODUCT_COLUMNS)]
    table = build_sales_table(movements, products)
    write_sales_table(table, target / 'returns.csv')
    # 1 Ocak'ta başlayan ekstrede Aralık siparişlerinin yalnızca Ocak'ta işlenen kısmı var. O ay satış sorularına
    # girerse yarım ay tam ay gibi görünür ve aylık seyri ters çevirir (gerçek bir dosyada düşen satışa "yukarı gidiyor" dedi).
    days = pd.to_datetime(table.frame[HEADERS['date']], format='%Y-%m-%d')
    known = table.frame[days >= movements['date'].min().replace(day=1)]
    write_sales_table(replace(table, frame=known if not known.empty else table.frame), target / 'sales.csv')
    write_money_table(build_money_table(movements, products), target / 'money.csv')
    match = attach_products(movements, products)
    unlisted = match.unmatched[match.unmatched['sales'] > 0]
    return round(100 * match.matched_sales_share, 1), len(unlisted), table_totals(target, len(movements))


def table_totals(folder, rows):
    """Diske yazılmış tabloların toplamları: soruların okuyacağı dosyanın kendisi yeniden okunur. Satış, ekstrenin
    bütün satırlarını taşıyan returns.csv'den: ekstrenin toplamı da öyle."""
    sales = pd.read_csv(folder / 'returns.csv', encoding='utf-8-sig')
    back = sales[RETURN_DATE].notna()
    money = read_money_table(folder / 'money.csv')
    return {'rows': rows, 'sales': round(float(sales.loc[~back, HEADERS['sales']].sum()), 2),
            'returns': round(float(sales.loc[back, HEADERS['sales']].sum()), 2),
            'balance': round(float(money.loc[money['level'] == STORE, 'amount'].sum()), 2)}


def _differences(file, tables):
    """[(ad, fark)]: ekstrenin toplamından en az bir kuruş ayrılanlar."""
    names = (('sales', 'satışlarda'), ('returns', 'iadelerde'), ('balance', 'hakedişte'))
    found = [(name, round(getattr(tables, field) - getattr(file, field), 2)) for field, name in names]
    return [(name, abs(gap)) for name, gap in found if abs(gap) >= 0.01]


def _log_label(label):
    """Kayda geçecek tür adı: tek satır, kısa, uzun numaralar (fatura, sipariş) silinmiş."""
    return re.sub(r'\d{3,}', '#', ' '.join(label.split()))[:60]


class TrendyolStore:
    """OwnedDatasetService'in oturumlarını, sınırlarını ve hesaplama kuyruğunu kullanır."""

    def __init__(self, root, sessions, computation, clock, limits):
        self._root = Path(root).resolve() / 'trendyol'
        self._sessions, self._computation = sessions, computation
        self._clock, self._limits = clock, limits
        self._lock = RLock()
        self.storage_check = None

    def _folder(self, session_id):
        if not isinstance(session_id, str) or not _SESSION.fullmatch(session_id):
            raise ValueError('Invalid session identifier.')
        return self._root / session_id

    def _state(self, folder):
        path = folder / 'state.json'
        return StoreState.model_validate_json(path.read_text(encoding='utf-8')) if path.exists() else StoreState()

    @contextmanager
    def _working_folder(self):
        """Yüklenen Excel'in ve yarım tabloların tek yeri; iş nasıl biterse bitsin silinir."""
        folder = self._root / f'.work-{uuid4().hex}'
        folder.mkdir(parents=True)
        try:
            yield folder
        finally:
            shutil.rmtree(folder)

    def _receive(self, stream, path):
        digest, size = hashlib.sha256(), 0
        with path.open('xb') as handle:
            while chunk := stream.read(_CHUNK_BYTES):
                size += len(chunk)
                if size > self._limits.upload_bytes:
                    raise ResourceLimit('Upload byte limit exceeded.')
                handle.write(chunk)
                digest.update(chunk)
        return digest.hexdigest()

    def add(self, context, stream):
        """Dosyayı oku, türünü tanı, yerine koy; iki dosya da varsa tabloları kur. Olmazsa eski durum değişmez."""
        with self._computation(context, self._limits.prepare_seconds), self._working_folder() as work:
            upload = work / 'upload.xlsx'
            sha256 = self._receive(stream, upload)
            folder = self._folder(context.session_id)
            state = self._state(folder)
            known = next((item for item in state.files.values() if item.sha256 == sha256), None)
            if known is not None:
                return self._status(state, 'duplicate', f'Bu dosyayı zaten yüklediniz ({known.label.lower()}).')
            read = execute(read_upload, upload, self._limits.xlsx_entries, self._limits.xlsx_expanded_bytes)
            upload.unlink()

            _write_frame(read.frame, work / f'{read.kind}.csv')
            previous = state.files.get(read.kind)
            files = {**state.files, read.kind: StoredFile(
                kind=read.kind, label=LABELS[read.kind], rows=read.rows, first_day=read.first_day,
                last_day=read.last_day, uploaded_at=self._clock(), sha256=sha256, totals=read.totals,
                unknown=read.unknown)}
            state = StoreState(files=files)
            for kind in files:
                if kind != read.kind:
                    shutil.copyfile(folder / f'{kind}.csv', work / f'{kind}.csv')
            if set(files) == set(KINDS):
                percent, unlisted, totals = execute(build_tables, work, work)
                state = state.model_copy(update={'matched_sales_percent': percent, 'unlisted_products': unlisted,
                                                 'totals': Totals(**totals)})
            (work / 'state.json').write_text(state.model_dump_json(indent=2), encoding='utf-8')
            with self._lock:
                if self.storage_check is not None:
                    self.storage_check(context.session_id, sum(item.stat().st_size for item in work.iterdir()))
                self._sessions.require(context)  # okuma sürerken oturum kapatılmış olabilir
                folder.mkdir(exist_ok=True)
                for item in sorted(work.iterdir(), key=lambda path: path.name == 'state.json'):
                    os.replace(item, folder / item.name)
            self._log(state, files[read.kind])
            return self._status(state, 'replaced' if previous else 'added',
                                self._added_text(files[read.kind], previous))

    @staticmethod
    def _log(state, added):
        """Bizim düzeltmemiz gerekenler sunucu kaydına: tür adı, satır sayısı, tutar. Satıcı ya da oturum yazılmaz."""
        logger = logging.getLogger(__name__)
        for item in added.unknown:
            logger.warning('Unknown statement row type: %s, rows=%d, amount=%.2f', _log_label(item.label), item.rows,
                           item.amount)
        gaps = TrendyolStore._gaps(state)
        if gaps:
            logger.error('Statement totals differ from the tables: %s', gaps)

    @staticmethod
    def _gaps(state):
        """Karşılaştırma yapılamıyorsa (dosyalardan biri eksik) None."""
        statement = state.files.get(STATEMENT)
        if statement is None or statement.totals is None or state.totals is None:
            return None
        return _differences(statement.totals, state.totals)

    def _check(self, state):
        gaps = self._gaps(state)
        if gaps is None:
            return None
        if gaps:
            return TotalsCheck(matches=False, text=self._gap_text(gaps))
        totals = state.files[STATEMENT].totals
        found = f'{_tl(totals.sales)} satış ' + (f've {_tl(abs(totals.returns))} iade var' if totals.returns
                                                 else 'var, hiç iade yok')
        return TotalsCheck(matches=True, text=(
            f'Ekstrenizde {found}; bizim hesabımız bununla kuruşu kuruşuna aynı.'))

    @staticmethod
    def _gap_text(gaps):
        parts = ', '.join(f'{name} {_tl(gap)}' for name, gap in gaps)
        return f'Ekstrenizin toplamıyla bizim hesabımız arasında fark var: {parts}. Rakamlar kesin olmayabilir.'

    @staticmethod
    def _span(item):
        return period_words(item.first_day, item.last_day) if item.first_day else f'{item.rows} ürün'

    def _added_text(self, item, previous):
        if previous is None:
            return f'{item.label} yüklendi: {self._span(item)}.'
        return f'Yeni {item.label.lower()} ({self._span(item)}) öncekinin ({self._span(previous)}) yerine geçti.'

    def status(self, context):
        self._sessions.require(context)
        with self._lock:
            return self._status(self._state(self._folder(context.session_id)))

    def _status(self, state, outcome=None, text=None):
        missing = [MissingFile(kind=kind, label=LABELS[kind], where=WHERE[kind]) for kind in KINDS
                   if kind not in state.files]
        if not missing:
            following = 'İki dosyanız da hazır, soru sorabilirsiniz.'
        elif state.files:
            following = f'{missing[0].label} eksik. {missing[0].where}'
        else:
            following = 'Başlamak için yıllık cari hesap ekstrenizi ve ürün listenizi yükleyin.'
        return StoreStatus(
            status='ready' if not missing else 'incomplete' if state.files else 'empty', outcome=outcome,
            message=f'{text} {following}' if text else following,
            files=[LoadedFile(**state.files[kind].model_dump(exclude={'sha256', 'totals', 'unknown'})) for kind in KINDS
                   if kind in state.files],
            missing=missing, warnings=self._warnings(state), check=self._check(state))

    def _warnings(self, state):
        """Dosyayı geri çevirmeyen ama satıcının bilmesi gereken durumlar."""
        found = []
        statement = state.files.get(STATEMENT)
        if statement:
            today = self._clock().date()
            old = (today - statement.last_day).days > OLD_DAYS
            year_so_far = not old and (statement.first_day.year, statement.first_day.month) == (today.year, 1)
            if (statement.last_day - statement.first_day).days < SHORT_DAYS and not year_so_far:  # yılın ilk ayları kısa
                found.append(StoreWarning(code='short_period', text=(
                    f'Ekstreniz yalnızca {self._span(statement)} dönemini içeriyor. Bütün yılı görmek için ekstreyi '
                    f'"Yıllık" seçerek indirin.')))
            if old:
                found.append(StoreWarning(code='old_statement', text=(
                    f'Ekstrenizdeki son hareket {day_words(statement.last_day)} tarihli. Daha yeni günler için '
                    f'ekstreyi yeniden indirin.')))
            unknown = [item for item in statement.unknown if item.amount]  # 0 TL'lik türler rakamı değiştirmez
            if unknown:
                names = ', '.join(f'"{item.label}"' for item in unknown[:3])
                more = ' ve başkaları' if len(unknown) > 3 else ''
                found.append(StoreWarning(code='unknown_rows', text=(
                    f'Ekstrenizde tanımadığımız {sum(item.rows for item in unknown)} satır var, toplam '
                    f'{_tl(sum(item.amount for item in unknown))}: {names}{more}. Hakedişinize kattık, ama '
                    f'ne olduklarını bilmediğimiz için rakamlar kesin olmayabilir.')))
        gaps = self._gaps(state)
        if gaps:
            found.append(StoreWarning(code='totals_differ', text=self._gap_text(gaps)))
        if state.matched_sales_percent is not None:
            count, percent = state.unlisted_products, state.matched_sales_percent
            if percent < 100 * MATCH_SHARE:
                found.append(StoreWarning(code='different_store', text=(
                    f'Satış tutarınızın yalnızca %{percent:.0f} kadarı ürün listenizdeki ürünlerden geliyor. İki '
                    f'dosyayı aynı mağazadan indirdiğinizden emin olun.')))
            elif count:
                found.append(StoreWarning(code='unlisted_products', text=(
                    f'Sattığınız {count} ürün, ürün listenizde yok; adları yerine barkodları görünecek.')))
        return found

    def tables(self, context):
        """Soru motorunun girdileri. Dosyalardan biri eksikse StoreEmpty."""
        self._sessions.require(context)
        folder = self._folder(context.session_id)
        with self._lock:
            if set(self._state(folder).files) != set(KINDS):
                raise StoreEmpty('İki dosya da yüklenmeden soru sorulamaz.')
        return Tables(folder / 'sales.csv', sales_config(), dict(RETURNS_RULE), folder / 'money.csv',
                      folder / 'returns.csv')

    def conversation(self, context):
        """Oturumun sohbetinin son turları; yoksa boş."""
        self._sessions.require(context)
        path = self._folder(context.session_id) / 'conversation.json'
        with self._lock:
            return json.loads(path.read_text(encoding='utf-8')) if path.exists() else []

    def save_conversation(self, context, turns):
        """Hesaplama kuyruğunun içinden çağrılır: o sırada veri silinemez."""
        self._sessions.require(context)
        path = self._folder(context.session_id) / 'conversation.json'
        with self._lock:
            waiting = path.with_suffix('.tmp')
            waiting.write_text(json.dumps(turns, ensure_ascii=False), encoding='utf-8')
            os.replace(waiting, path)

    def delete(self, context):
        """Satıcının bütün Trendyol verisini sil."""
        with self._computation(context, self._limits.prepare_seconds):  # süren bir yükleme veriyi geri yazmasın
            self._remove(self._folder(context.session_id))

    def _remove(self, folder):
        with self._lock:
            if folder.is_symlink() or folder.resolve().parent != self._root:
                raise OSError('Store folder is not managed.')
            if folder.exists():
                shutil.rmtree(folder)

    def usage(self):
        """(oturum, bayt) çiftleri: genel depolama kotasına girer."""
        with self._lock:
            return [(folder.name, sum(item.stat().st_size for item in folder.iterdir() if item.is_file()))
                    for folder in self._folders()]

    def _folders(self):
        if not self._root.exists():
            return []
        return [item for item in self._root.iterdir() if _SESSION.fullmatch(item.name) and item.is_dir()
                and not item.is_symlink()]

    def discard_unfinished(self):
        """Program yarıda kapandıysa kalan geçici klasörler (içinde yüklenen Excel olabilir). Yalnızca açılışta."""
        if self._root.exists():
            for folder in self._root.glob('.work-*'):
                if folder.is_dir() and not folder.is_symlink():
                    shutil.rmtree(folder)

    def cleanup(self):
        """Oturumu bitmiş satıcıların verisini sil."""
        for folder in self._folders():
            if not self._sessions.is_active(folder.name):
                self._remove(folder)
