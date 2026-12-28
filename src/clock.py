"""Bütün depoların kullandığı saat; testler yerine kendi saatini koyabilir."""
from datetime import datetime, timezone


# Süre sonu kontrollerini aynı zaman diliminde yapmak için UTC zamanını döndür.
def utc_now():
    return datetime.now(timezone.utc)
