"""Etkileşimli terminalde yanıt geçmişini ve kısa komut yardımını yönet."""
from .answer_details import ambiguous_command_answer, followup_shortcuts, short_command, short_command_matches


NAVIGATION = ('yardım', 'komutlar', 'sorular', 'geri', 'ileri', 'özet', 'tekrar')


def _help(previous):
    text = ('Sohbet komutları\n'
            'geri: Önceki cevap. İleri: Bir sonraki kayıtlı cevap.\n'
            'özet: Bu incelemenin ilk cevabı. Tekrar: Şu anki cevap.\n'
            'yardım: Bu liste. Sorular: Örnek başlangıç soruları. Boş Enter: Çıkış.')
    shortcuts = followup_shortcuts(previous)
    if shortcuts:
        text += f'\nBu cevapta kullanılabilen takip: {", ".join(shortcuts)}, devam, göster veya evet.'
        phrases = previous.get('followup_details', {}).get('phrases', [])
        return text + '\nDiğer ifadeler: ' + ', '.join(['Evet, göster', 'Ayrıntıları göster', *phrases]) + '.'
    return text + '\nBu cevapta kısa takip önerisi yok. Türkçe bir analiz sorusu yazabilirsin.'


def _question_examples(trendyol_returns, has_sales_file, examples=None):
    if examples:
        examples = list(examples)
    elif trendyol_returns:
        examples = ['Bu ay hangi ürünlerden iade geldi?', 'Geçen ay hangi ürünlere iade talebi açıldı?']
        if has_sales_file:
            examples.append('Geçen ay sattıklarımın yüzde kaçı iade edildi?')
    else:
        examples = ['Bu ay ne kadar satış yaptım?', 'Geçen ay ne kadar sattım?', 'Bu ay kaç sipariş aldım?',
                    'Bu ay kaç ürün sattım?', 'Geçen ay kaç ürün sattım?', 'Bu ay bana ne kadar kaldı?',
                    'Bu ay hangi ürünlerde zarar ettim?', 'Son iki tamamlanmış ayda satış ve kâr nasıl değişti?']
    return '\n'.join(['Örnek başlangıç soruları', *(f'• {question}' for question in examples),
                       'Cevap için dosyada gereken alanların bulunması gerekir.'])


def run_conversation(initial_question, answer, *, trendyol_returns=False, has_sales_file=False, examples=None):
    """Başarılı cevapları yeniden hesaplamadan aç, yeni soruları görünen cevaba bağla."""
    history = []
    position = -1
    question = initial_question
    result = None
    while True:
        previous = history[position][1] if history else {}
        matches = short_command_matches(question, previous, navigation=NAVIGATION)
        command = short_command(matches[0]) if len(matches) == 1 else ''
        if len(matches) > 1:
            result = ambiguous_command_answer(matches)
            text = result['text']
        elif command in ('yardim', 'komutlar') or question.strip() == '?':
            text = _help(previous)
            if result is None:
                result = {'status': 'ok', 'text': text}
        elif command == 'sorular':
            text = _question_examples(trendyol_returns, has_sales_file, examples)
            if result is None:
                result = {'status': 'ok', 'text': text}
        elif command in ('geri', 'ileri', 'ozet', 'tekrar'):
            root = history[position][0] if history else -1
            target = {'geri': position - 1, 'ileri': position + 1, 'ozet': root, 'tekrar': position}[command]
            if 0 <= target < len(history):
                position = target
                result = history[position][1]
                text = result['text']
            else:
                text = {'geri': 'Önceki bir cevap yok.', 'ileri': 'İleride kayıtlı bir cevap yok.',
                        'ozet': 'Henüz özetlenebilecek bir cevap yok.',
                        'tekrar': 'Henüz tekrarlanabilecek bir cevap yok.'}[command]
                if result is None:
                    result = {'status': 'unavailable', 'text': text}
        else:
            result = answer(matches[0] if matches else question, previous)
            text = result['text']
            if result['status'] in ('ok', 'partial'):
                del history[position + 1:]
                root = history[position][0] if history and result.get('followed_suggestion') else len(history)
                history.append((root, result))
                position = len(history) - 1
        print(text)
        try:
            question = input('\nDevam sorusu (komutlar için “yardım”, çıkmak için boş Enter): ').strip()
        except EOFError:
            break
        if not question:
            break
    return result
