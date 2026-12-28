"""query aracının filters argument'i: modelin yazdığı ürün/kategori/bölge adını dosyadaki etiketle eşleştirir.

Model 'masa lambasi' veya "Ankara'da" yazabilir; dosyada 'Masa Lambası' ve 'Ankara' vardır. Eşleştirme:
1. Büyük/küçük harf, Türkçe karakter ve kesme işareti ekinden bağımsız birebir eşleşme.
2. Yoksa etiketin içinde geçme ('lamba' → 'Masa Lambası'); birden fazla etiket uyarsa kullanıcıya sorulur.
3. Yoksa aynı ad başka bir boyutta birebir varsa oraya taşınır ('Mutfak' ürün değil kategori).
4. Yoksa ad eksiz denenir ('çizmelerde', 'terlikler' → 'çizme', 'terlik'): önce kategori, sonra yazıldığı boyut.
5. Hiçbiri yoksa hesap yapılmaz; benzer etiketler önerilir ("bunu mu demek istedin?").
Sonuç, satırları read_input aşamasında süzen bir FilteredImportConfig'tir; ölçü fonksiyonları değişmez.
"""
from dataclasses import asdict, replace
import difflib
import re

from .importing import FilteredImportConfig, normalized, read_input

FILTER_FIELDS = {
    'product': (('product', 'product_id'), 'Ürün', 'ürün'),
    'category': (('category',), 'Kategori', 'kategori'),
    'region': (('region',), 'Bölge', 'bölge'),
}
_SUGGESTIONS = 5


class FilterError(ValueError):
    """Filtre değeri dosyada bulunamadı veya birden fazla etikete uyuyor. Mesaj kullanıcıya gösterilir."""


def _key(value):
    """'Ankara'da' → 'ankara', 'MASA  Lambası' → 'masa lambasi'."""
    text = re.split(r"['’`]", str(value), maxsplit=1)[0]
    return ' '.join(normalized(text).split())


_PLURAL = re.compile(r'^(.{3,}?)l[ae]r(?:im|imiz|iniz)?(?:[dt][ae]n?|in|[iea])?$')
_LOCATIVE = re.compile(r'^(.{3,}?)[dt][ae]n?$')


def _stem(value):
    """'çizmelerde' → 'cizme', 'terlikler' → 'terlik', 'çizmede' → 'cizme'; ek yoksa None."""
    found = _PLURAL.match(_key(value)) or _LOCATIVE.match(_key(value))
    return found[1] if found else None


def _match_stem(requested, name, available):
    """(boyut, etiketler, adaylar): eksiz ad önce kategoride, sonra modelin yazdığı boyutta aranır."""
    stem = _stem(requested)
    for field in dict.fromkeys(('category', name)) if stem else ():
        labels, candidates = _match(stem, available.get(field, {}))
        if labels or candidates:
            return field, labels, candidates
    return name, [], []


def _column(config, name):
    candidates = FILTER_FIELDS[name][0]
    return next((config.mapping[field] for field in candidates if field in config.mapping), None)


def _labels(raw, column):
    """Kaynak sütundaki boş olmayan etiketler, normalize anahtara göre: {'ankara': ['Ankara', 'ANKARA']}."""
    groups = {}
    for cell in raw[column]:
        label = str(cell).strip()
        if label and label.lower() != 'nan':
            groups.setdefault(_key(label), [])
            if label not in groups[_key(label)]:
                groups[_key(label)].append(label)
    return groups


def _match(requested, groups):
    """(eşleşen etiketler, aday anahtarlar). Birebir veya tek içerme eşleşmesi varsa adaylar boş döner."""
    key = _key(requested)
    if not key:
        return [], []
    if key in groups:
        return groups[key], []
    contains = sorted(name for name in groups if len(key) >= 3 and key in name)
    if len(contains) == 1:
        return groups[contains[0]], []
    return [], contains


def _quoted(names, groups):
    return ', '.join(f'“{groups[name][0]}”' for name in names)


def resolve_filters(path, config, filters):
    """(süzülmüş config, uygulanan filtreler) döndür. filters: {'product': ['masa lambası'], ...}.

    Uygulanan her filtre: {'field', 'column', 'requested', 'labels'}. Eşleşme yoksa FilterError.
    """
    if not filters:
        return config, []
    raw = read_input(path, replace(config, mapping={}))
    columns = {name: _column(config, name) for name in FILTER_FIELDS}
    available = {name: _labels(raw, column) for name, column in columns.items()
                 if column is not None and column in raw}

    chosen = {}  # field → etiketler
    applied = []
    for name, values in filters.items():
        label, noun = FILTER_FIELDS[name][1], FILTER_FIELDS[name][2]
        for requested in values:
            groups = available.get(name)
            target, labels, candidates = name, [], []
            if groups is not None:
                labels, candidates = _match(requested, groups)
            if not labels and not candidates:
                # Model değeri yanlış boyuta yazmış olabilir: 'Mutfak' kategori, 'İzmir' bölge.
                for other, other_groups in available.items():
                    if other != name and _key(requested) in other_groups:
                        target, labels = other, other_groups[_key(requested)]
                        break
            if not labels and not candidates:
                target, labels, candidates = _match_stem(requested, name, available)
                if candidates:
                    groups, noun = available[target], FILTER_FIELDS[target][2]
            if candidates:
                raise FilterError(f'“{requested}” birden fazla {noun} ile eşleşiyor: {_quoted(candidates[:8], groups)}. '
                                  f'Hangisini kastettin?')
            if not labels:
                if groups is None:
                    raise FilterError(f'Dosya ayarlarında {noun} sütunu eşlenmemiş; {label.lower()} filtresi '
                                      f'uygulayamıyorum.')
                close = difflib.get_close_matches(_key(requested), list(groups), n=_SUGGESTIONS, cutoff=0.6)
                if close:
                    hint = f'Bunu mu demek istedin: {_quoted(close, groups)}?'
                else:
                    sample = sorted(groups)[:8]
                    hint = f'Dosyadaki {noun} adlarından bazıları: {_quoted(sample, groups)}.'
                raise FilterError(f'Dosyada “{requested}” adında bir {noun} bulamadım. {hint}')
            chosen.setdefault(target, [])
            chosen[target] += [item for item in labels if item not in chosen[target]]
            applied.append({'field': target, 'column': columns[target], 'requested': requested,
                            'labels': list(labels)})

    row_filters = {columns[name]: labels for name, labels in chosen.items()}
    base = {key: value for key, value in asdict(config).items() if key != 'row_filters'}
    return FilteredImportConfig(**base, row_filters=row_filters), applied


def filter_note(applied):
    """'Filtre: Bölge = Ankara · Ürün = Masa Lambası'."""
    parts = {}
    for item in applied:
        parts.setdefault(item['field'], [])
        parts[item['field']] += [label for label in item['labels'] if label not in parts[item['field']]]
    return 'Filtre: ' + ' · '.join(f'{FILTER_FIELDS[name][1]} = {", ".join(labels)}' for name, labels in parts.items())
