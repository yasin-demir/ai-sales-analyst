"""Paket satırının rolü: sunum (presentation.py) hangi satırın zorunlu, hangisinin isteğe bağlı olduğunu buradan okur.

Satır yine düz bir metindir (str): eski şablon ve testler değişmeden çalışır; rol yalnızca ek bir etikettir.

Roller:
  day        tek gün sorusunun ilk satırı (gün, sipariş, toplam) — satış sorusunda ana cümle olur
  list       sorunun kendisine ait liste: satılan ürünler, en çok satanlar
  context    rakama ölçüt: önceki döneme / 4 haftaya göre, dosyadaki sırası
  highlight  sorulmamış ama önemli: toplamı tek ürün taşıyor
  warning    ⚠ zarar — her zaman gösterilir
  since      o dönemden bu yana kayda değer bir değişim var
  since_flat o dönemden bu yana değişim küçük ("buna yakın") — yeni bir şey söylemez
  suggest    "Şunu da sorabilirsin" satırı
"""


class Line(str):
    role = None


def line(text, role):
    tagged = Line(text)
    tagged.role = role
    return tagged


def role(text):
    return getattr(text, 'role', None)
