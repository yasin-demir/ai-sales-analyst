"""Bir satıcının (oturumun) iki Trendyol dosyasını tutar ve ikisi tamamlanınca soruya hazır tabloları kurar.

Yüklenen Excel saklanmaz: okunurken geçici olarak diske yazılır, okuma bitince (hata olsa da) silinir. Geriye okuyucuların
bildiği sütunlar kalır:
  <kök>/trendyol/<oturum>/
    statement.csv  products.csv   okunmuş dosyalar; biri yenilenince tablolar öbürüyle yeniden kurulur
    sales.csv      money.csv      soru motorunun satış tablosu ve para tablosu (ikisi de geldiyse)
    state.json                    hangi dosya, hangi dönem, kaç satır. En son yazılır.
Oturum bitince ya da kullanıcı silince klasör silinir.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
import hashlib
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
from .resources import ResourceLimit, execute
from .trendyol_files import KINDS, LABELS, PRODUCTS, STATEMENT, WHERE, read_upload
from .trendyol_money_table import build_money_table, write_money_table
from .trendyol_products import PRODUCT_COLUMNS, RATES, attach_products
from .trendyol_sales_table import RETURNS_RULE, build_sales_table, sales_config, write_sales_table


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


class StoredFile(LoadedFile):
    sha256: str


class StoreState(ContractModel):
    schema_version: Literal[1] = 1
    files: dict[Kind, StoredFile] = Field(default_factory=dict)
    matched_sales_percent: float | None = None
    unlisted_products: Count | None = None


class MissingFile(ContractModel):
    kind: Kind
    label: str
    where: str


class StoreWarning(ContractModel):
    code: Literal['short_period', 'old_statement', 'different_store', 'unlisted_products']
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


@dataclass(frozen=True)
class Tables:
    """answer_with_tools'un istediği girdiler."""
    path: Path
    config: object
    returns_rule: dict
    money_path: Path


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
    """İki okunmuş dosyadan satış ve para tablosu. Ayrı süreçte çalışır → (eşleşen satış yüzdesi, listede olmayan ürün)."""
    folder, target = Path(folder), Path(target)
    movements = _read_frame(folder / 'statement.csv', dates=('date', 'order_date'), numbers=('amount',))
    products = _read_frame(folder / 'products.csv', numbers=RATES)[list(PRODUCT_COLUMNS)]
    write_sales_table(build_sales_table(movements, products), target / 'sales.csv')
    write_money_table(build_money_table(movements, products), target / 'money.csv')
    match = attach_products(movements, products)
    unlisted = match.unmatched[match.unmatched['sales'] > 0]
    return round(100 * match.matched_sales_share, 1), len(unlisted)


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
                last_day=read.last_day, uploaded_at=self._clock(), sha256=sha256)}
            state = StoreState(files=files)
            for kind in files:
                if kind != read.kind:
                    shutil.copyfile(folder / f'{kind}.csv', work / f'{kind}.csv')
            if set(files) == set(KINDS):
                percent, unlisted = execute(build_tables, work, work)
                state = state.model_copy(update={'matched_sales_percent': percent, 'unlisted_products': unlisted})
            (work / 'state.json').write_text(state.model_dump_json(indent=2), encoding='utf-8')
            with self._lock:
                if self.storage_check is not None:
                    self.storage_check(context.session_id, sum(item.stat().st_size for item in work.iterdir()))
                self._sessions.require(context)  # okuma sürerken oturum kapatılmış olabilir
                folder.mkdir(exist_ok=True)
                for item in sorted(work.iterdir(), key=lambda path: path.name == 'state.json'):
                    os.replace(item, folder / item.name)
            return self._status(state, 'replaced' if previous else 'added',
                                self._added_text(files[read.kind], previous))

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
            files=[LoadedFile(**state.files[kind].model_dump(exclude={'sha256'})) for kind in KINDS
                   if kind in state.files],
            missing=missing, warnings=self._warnings(state))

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
        return Tables(folder / 'sales.csv', sales_config(), dict(RETURNS_RULE), folder / 'money.csv')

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
