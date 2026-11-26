"""Dosya verisini hazırlayan ve kural tabanlı soru fonksiyonlarına bağlayan katman."""
from pathlib import Path
import hashlib
from copy import deepcopy
from .importing import read_input,prepare
from .questions import run_question
from pydantic import ValidationError
from .contracts import parse_question_request, FileQuestionResponse, ContractViolation
from .resources import execute


# Dosya yanıtını şemasına göre doğrula ve geçerliyse mevcut içeriği döndür.
def _checked_response(payload):
    try:
        FileQuestionResponse.model_validate(payload)
    except ValidationError as exc:
        raise ContractViolation('Generated question response failed the version-one contract.') from exc
    # Doğrulamayı ek alan üretmeden yap. Böylece eski JSON çıktı biçimi korunur.
    return payload

# Dosyayı oku ve hazırla, sonra doğrulanmış soruyu bu veri üzerinde çalıştır.
def answer_file_question(path,config,request):
    request=parse_question_request(request).model_dump(exclude_none=True)
    # Yolu dosya nesnesine dönüştür, kaynağı oku ve hazırla, sonra tabloyu kalite bilgilerinden ayır.
    path=Path(path);quality=prepare(read_input(path,config),config);frame=quality.pop('frame')
    # Sonucun hangi dosya ve içerikle üretildiği görülsün diye adı ve dosya özetini sakla.
    source={'file':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    return answer_prepared_question(frame,source=source,config=config,quality=quality,request=request)


def answer_prepared_question(frame,*,source,config,quality,request):
    """Daha önce doğrulanmış ve hazırlanmış veri üzerinde soruyu çalıştır. Dosya okuma ve özet çıkarma hazırlıkta yapılır.

    Kopyalar, servisin belleğindeki tabloyu ve veri kalitesi bilgilerini korur.
    Yukarıdaki dosya fonksiyonu hazırlığı her çalıştırmada tek seferde yapar.
    """
    request=parse_question_request(request).model_dump(exclude_none=True)
    # Soruya özgü düzenlemelerin saklanan kalite raporunu değiştirmesini engelle.
    quality=deepcopy(quality)
    payload={'schema_version':1,'source':deepcopy(source),
             'import_config':config.payload(),'quality':quality,'status':quality['status'],'answer':None}
    if quality['status']!='ready':return _checked_response(payload)
    # Soruyu hazırlanmış tablonun kopyası üzerinde çalıştır. Girdinin para birimini de motorla paylaş.
    answer=execute(run_question,frame.copy(deep=True),unit=config.currency,**request)
    for entry in answer['results']:
        entry['warnings'] += [issue['message'] for issue in quality['issues'] if issue['severity']=='warning']
        entry['scope']['raw_input_records']=quality['input_rows']
        entry['scope']['explicitly_excluded_records']=len(quality['excluded_records'])
    payload.update(status=answer['status'],answer=answer)
    return _checked_response(payload)
