"""Sohbetin aynı hesap üzerinden gösterebileceği takip ayrıntıları."""
from .importing import normalized


CONFIRMATIONS = ('evet', 'göster', 'devam', 'evet göster', 'ayrıntıları göster')
ANALYSIS_SHORTCUTS = {
    'category_profit_change': 'kategoriler',
    'category_products': 'ürünler',
    'product_profit_change': 'ürünler',
    'product_quantity': 'adet',
    'product_expense': 'giderler',
    'sales_by_day': 'günlük',
    'sales_units_by_day': 'günlük',
    'match_sales': 'siparişler',
}
DETAIL_SHORTCUTS = {
    'order_average': 'ortalama',
    'product_sales': 'tutar',
    'expense_breakdown': 'giderler',
    'product_losses': 'zararlar',
    'event_days': 'günlük',
    'unmatched_returns': 'eşleşmeyenler',
    'return_orders': 'siparişler',
}


def short_command(question):
    if not isinstance(question, str):
        return ''
    phrasing = normalized(question).strip(' .!?/').replace(',', ' ')
    return ' '.join(phrasing.split()).removeprefix('peki ').removesuffix(' lutfen')


def followup_shortcut(previous):
    analysis = previous.get('next_analysis')
    if analysis == 'answer_details':
        return DETAIL_SHORTCUTS.get(previous.get('followup_details', {}).get('kind'))
    return ANALYSIS_SHORTCUTS.get(analysis)


def followup_shortcuts(previous):
    shortcut = followup_shortcut(previous)
    if previous.get('next_analysis') == 'sales_units_by_day' and previous.get('sales_units_by_product'):
        return (shortcut, 'ürünler')
    return (shortcut,) if shortcut else ()


def _one_typo(left, right):
    """Tek harf ekleme, silme, değiştirme veya bitişik iki harfi yer değiştirme."""
    if len(left) > len(right):
        left, right = right, left
    difference = len(right) - len(left)
    if difference > 1:
        return False
    mismatches = [index for index, pair in enumerate(zip(left, right)) if pair[0] != pair[1]]
    if difference == 1:
        index = mismatches[0] if mismatches else len(left)
        return left[index:] == right[index + 1:]
    if len(mismatches) == 1:
        return True
    if len(mismatches) != 2:
        return False
    first, second = mismatches
    return second == first + 1 and left[first:second + 1] == right[first:second + 1][::-1]


def short_command_matches(question, previous, *, navigation=()):
    """Önce tam eşleşmeyi, sonra etkin tek sözcüklü komutları denetle."""
    command = short_command(question)
    known = (*navigation, *CONFIRMATIONS, *ANALYSIS_SHORTCUTS.values(), *DETAIL_SHORTCUTS.values())
    exact = next((phrase for phrase in known if normalized(phrase) == command), None)
    if exact:
        return (exact,)
    if len(command) < 3 or not command.isalpha() or command in ('hayir', 'yok', 'dur'):
        return ()
    shortcuts = followup_shortcuts(previous)
    candidates = (*navigation, *CONFIRMATIONS, *shortcuts) if shortcuts else navigation
    return tuple(phrase for phrase in dict.fromkeys(candidates)
                 if len(phrase) >= 4 and phrase.isalpha() and _one_typo(command, normalized(phrase)))


def ambiguous_command_answer(matches):
    options = ', '.join(f'“{phrase}”' for phrase in matches)
    return {'status': 'needs_clarification', 'text': f'Hangi kısa komutu kastettin? {options}'}


def accepts_followup(question, previous):
    shortcuts = followup_shortcuts(previous)
    if not shortcuts:
        return False
    return short_command(question) in {normalized(phrase) for phrase in (*CONFIRMATIONS, *shortcuts)}


def is_reserved_followup(question):
    phrases = (*CONFIRMATIONS, *ANALYSIS_SHORTCUTS.values(), *DETAIL_SHORTCUTS.values())
    command = short_command(question)
    return command in {normalized(phrase) for phrase in phrases} or (
        len(command) >= 3 and command.isalpha() and command not in ('hayir', 'yok', 'dur')
        and any(_one_typo(command, normalized(phrase)) for phrase in CONFIRMATIONS if phrase.isalpha())
    )


def offer_details(answer, prompt, text, *phrases, kind):
    """Takip metnini yalnızca dayanağı hazır olan başarılı yanıtlara ekle."""
    return {**answer, 'next_analysis': 'answer_details',
            'followup_details': {'text': text, 'phrases': list(phrases), 'kind': kind},
            'text': answer['text'] + '\n\nSonraki adım: ' + prompt}


def accepts_details(question, previous):
    if not isinstance(question, str) or previous.get('next_analysis') != 'answer_details':
        return False
    return accepts_followup(question, previous) or short_command(question) in {
        normalized(phrase) for phrase in previous['followup_details']['phrases']
    }


def show_details(previous):
    scope = {key: previous[key] for key in ('period', 'periods', 'date_basis', 'as_of', 'order_average')
             if key in previous}
    text = previous['followup_details']['text']
    if previous['status'] == 'partial':
        text += '\nAyrıntılar, önceki cevaptaki okunabilen kayıtları kapsıyor.'
    return {'status': previous['status'], 'followed_suggestion': True, **scope, 'text': text}
