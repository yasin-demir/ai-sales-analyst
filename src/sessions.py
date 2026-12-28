"""Yerel API oturumları üretir ve kalıcı depoda belirteçlerin yalnızca özetini tutar."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
from threading import RLock
from uuid import uuid4
from typing import Literal

from pydantic import AwareDatetime
from .clock import utc_now
from .contracts import ContractModel
from .sellers import CREATE_SELLERS


# Hesaplı satıcının oturumu son ziyaretinden 30 gün sonra biter (karar 23 Aralık 2026).
SELLER_TTL = timedelta(days=30)
# Her istekte diske yazmamak için süre en fazla günde bir uzatılır.
RENEW_AFTER = timedelta(days=1)


class AuthenticationRequired(PermissionError):
    pass


class StoreInUse(RuntimeError):
    pass


class APIStoreLock:
    """İşletim sisteminin serbest bıraktığı kilit, iki API sürecinin aynı oturum deposunu kullanmasını engeller."""
    # Aynı depoyu iki API sürecinin birlikte açmasını engelleyen dosya kilidini al.
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = path.open('a+b')
        try:
            if path.stat().st_size == 0:
                self._file.write(b'0')
                self._file.flush()
            self._file.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._file.close()
            self._file = None
            raise StoreInUse('Another API process is already using this store.') from None

    # Açık sistem kaynağını serbest bırak.
    def close(self):
        if self._file is None:
            return
        if os.name == 'nt':
            import msvcrt
            self._file.seek(0)
            msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
        self._file.close()
        self._file = None


@dataclass(frozen=True)
class SessionContext:
    session_id: str
    _digest: str = field(repr=False)
    _issuer: object = field(repr=False)
    # Hesapsız deneyende None.
    seller_id: int | None = None


class SessionCredentials(ContractModel):
    access_token: str
    token_type: Literal['bearer'] = 'bearer'
    expires_at: AwareDatetime


class SessionStore:
    # Oturum kayıtlarını sorgulamak ve güncellemek için kalıcı depoyu aç.
    def __init__(self, path, *, ttl_seconds=86400, clock=utc_now):
        if type(ttl_seconds) is not int or ttl_seconds <= 0:
            raise ValueError('Session TTL must be a positive integer.')
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute('PRAGMA foreign_keys = ON')
        self._db.execute(CREATE_SELLERS)
        self._db.execute('CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, expires TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0)')
        # Sütun sonradan eklendi; eski depolardaki oturumlar hesapsız (NULL) kalır.
        if 'seller_id' not in [row[1] for row in self._db.execute('PRAGMA table_info(sessions)')]:
            self._db.execute('ALTER TABLE sessions ADD COLUMN seller_id INTEGER REFERENCES sellers (seller_id)')
        self._db.execute('CREATE TABLE IF NOT EXISTS deleted_datasets (id TEXT PRIMARY KEY)')
        self._db.commit()
        self._lock = RLock()
        self._issuer = object()
        self._clock = clock
        self._ttl = ttl_seconds

    # Yeni oturum kimliği ve süreli oturum belirteci üret. Satıcı no yalnızca e-posta kodu doğrulandıktan sonra verilir.
    def issue(self, seller_id=None):
        # İstemciye verilecek tahmin edilmesi zor oturum belirtecini üret. Depoya yalnızca özeti yazılır.
        token = secrets.token_urlsafe(32)
        # Oturumu ham belirteç yerine aynı yöntemle üretilen özet üzerinden kaydet veya bul.
        digest = hashlib.sha256(token.encode('ascii')).hexdigest()
        expires = self._clock() + (timedelta(seconds=self._ttl) if seller_id is None else SELLER_TTL)
        with self._lock, self._db:
            self._db.execute('INSERT INTO sessions(id,digest,expires,seller_id) VALUES (?,?,?,?)',
                             (uuid4().hex, digest, expires.isoformat(), seller_id))
        return SessionCredentials(access_token=token, expires_at=expires)

    # Belirtecin özetini kayıtla karşılaştır ve geçerli oturum bağlamını döndür.
    def authenticate(self, token):
        if not isinstance(token, str) or len(token) != 43 or not token.isascii():
            raise AuthenticationRequired('A valid local session is required.')
        # Oturumu ham belirteç yerine aynı yöntemle üretilen özet üzerinden kaydet veya bul.
        digest = hashlib.sha256(token.encode('ascii')).hexdigest()
        with self._lock:
            now = self._clock()
            row = self._db.execute('SELECT id,expires,revoked,seller_id FROM sessions WHERE digest=?', (digest,)).fetchone()
            if row is None or row[2] or datetime.fromisoformat(row[1]) <= now:
                raise AuthenticationRequired('Session is invalid, expired or revoked.')
            # Hesaplı satıcının her ziyareti 30 günü yeniden başlatır; hesapsız oturum uzamaz.
            if row[3] is not None and now + SELLER_TTL - datetime.fromisoformat(row[1]) >= RENEW_AFTER:
                with self._db:
                    self._db.execute('UPDATE sessions SET expires=? WHERE id=?', ((now + SELLER_TTL).isoformat(), row[0]))
        return SessionContext(row[0], digest, self._issuer, row[3])

    # İşlemdeki bağlamın halen geçerli bir oturuma ait olduğunu doğrula.
    def require(self, context):
        if not isinstance(context, SessionContext) or context._issuer is not self._issuer:
            raise AuthenticationRequired('Session context must come from this server.')
        with self._lock:
            row = self._db.execute('SELECT expires,revoked FROM sessions WHERE id=? AND digest=?',
                                   (context.session_id, context._digest)).fetchone()
        if row is None or row[1] or datetime.fromisoformat(row[0]) <= self._clock():
            raise AuthenticationRequired('Session is invalid, expired or revoked.')
        return datetime.fromisoformat(row[0])

    # Oturumun iptal edilmediğini ve süresinin dolmadığını denetle.
    def is_active(self, session_id):
        with self._lock:
            row = self._db.execute('SELECT expires,revoked FROM sessions WHERE id=?', (session_id,)).fetchone()
        return bool(row and not row[1] and datetime.fromisoformat(row[0]) > self._clock())

    # Oturumun daha sonraki erişimini engellemek için iptalini kaydet.
    def revoke(self, context):
        self.require(context)
        with self._lock, self._db:
            self._db.execute('UPDATE sessions SET revoked=1 WHERE id=?', (context.session_id,))

    # "Bütün cihazlardan çıkış yap": satıcının bütün oturumlarını iptal et. Verilerine dokunulmaz.
    def revoke_all(self, seller_id):
        with self._lock, self._db:
            self._db.execute('UPDATE sessions SET revoked=1 WHERE seller_id=?', (seller_id,))

    # Silinen veri kümesi kimliğini kalıcı kayda ekle.
    def mark_deleted(self, dataset_id):
        with self._lock, self._db:
            self._db.execute('INSERT OR IGNORE INTO deleted_datasets(id) VALUES (?)', (dataset_id,))

    # Veri kümesinin silinmiş olarak işaretlenip işaretlenmediğini kontrol et.
    def is_deleted(self, dataset_id):
        with self._lock:
            return self._db.execute('SELECT 1 FROM deleted_datasets WHERE id=?', (dataset_id,)).fetchone() is not None

    # İptal edilmiş veya süresi bitmiş oturum kayıtlarını kaldır.
    def prune(self):
        with self._lock, self._db:
            expired = [row[0] for row in self._db.execute('SELECT id,expires,revoked FROM sessions').fetchall()
                       if row[2] or datetime.fromisoformat(row[1]) <= self._clock()]
            self._db.executemany('DELETE FROM sessions WHERE id=?', ((session_id,) for session_id in expired))

    # Açık sistem kaynağını serbest bırak.
    def close(self):
        with self._lock:
            self._db.close()
