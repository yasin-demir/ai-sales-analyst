"""Takvim kuralları. İşletmenin yerel referans tarihini çağıran uygulama verir."""
from datetime import date, timedelta


def last_two_complete_months(reference_date: date) -> dict[str, str]:
    """Referans tarihinin ayından önceki iki ayın başlangıç ve bitiş günlerini dahil ederek ISO biçiminde döndür."""
    if type(reference_date) is not date:
        raise ValueError('reference_date must be a datetime.date, without a time.')
    try:
        # Referans ayının ilk gününden bir gün geri gel. Böylece yalnızca tamamlanmış ayı seçersin.
        current_end = reference_date.replace(day=1) - timedelta(days=1)
        # Bitiş günüyle aynı ayın ilk günü, seçilen dönemin başlangıcıdır.
        current_start = current_end.replace(day=1)
        # Son tamamlanmış ayın başlangıcından bir gün geri gel ve daha önceki ayın sonunu bul.
        baseline_end = current_start - timedelta(days=1)
        # Önceki dönemin de bütün ayı kapsaması için ilk gününü al.
        baseline_start = baseline_end.replace(day=1)
    except OverflowError as exc:
        raise ValueError('Reference date must allow two preceding calendar months.') from exc
    return {
        'baseline_start': baseline_start.isoformat(),
        'baseline_end': baseline_end.isoformat(),
        'current_start': current_start.isoformat(),
        'current_end': current_end.isoformat(),
    }
