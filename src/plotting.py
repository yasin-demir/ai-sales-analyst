"""Grafikleri Agg ile aynı süreçte sırayla üretir. Grafik oluşturan kod buradan içe aktarır."""
from contextlib import contextmanager
from contextvars import ContextVar
from io import BytesIO
from threading import RLock

import matplotlib

# Arka ucu pyplot içe aktarılmadan ve figür oluşturulmadan önce seç.
matplotlib.use('Agg')
import matplotlib.pyplot as plt


_lock = RLock()
_figures = ContextVar('owned_render_figures', default=None)


@contextmanager
def render_session(style=None):
    """Kilit; çizim ayarlarını, grafik öğelerini, çizimi, kodlamayı ve temizliği kapsar."""
    with _lock:
        owned = []
        # Bu işe ait figürleri ayrı izle. İş sonunda önceki çizim bağlamı geri yüklenir.
        token = _figures.set(owned)
        try:
            # Her iş Matplotlib varsayılanlarıyla başlar. Başka pyplot stilleri bu işi etkilemez.
            defaults = {key: value for key, value in matplotlib.rcParamsDefault.items() if key != 'backend'}
            with matplotlib.rc_context({**defaults, 'text.usetex': False,
                                        'text.parse_math': False, **(style or {})}):
                yield
        finally:
            for fig in owned:
                plt.close(fig)
            _figures.reset(token)


# Grafik alanını Matplotlib’in Agg çizim arka ucuyla oluştur.
def subplots(nrows=1, ncols=1, *, figsize=None, **kwargs):
    owned = _figures.get()
    if owned is None:
        raise RuntimeError('Figure creation requires a serialized render session.')
    fig = plt.figure(figsize=figsize)
    owned.append(fig)
    return fig, fig.subplots(nrows, ncols, **kwargs)


# Çizilen figürü dosya yazmadan PNG baytlarına dönüştür.
def png(fig):
    if _figures.get() is None or fig not in _figures.get():
        raise RuntimeError('Encoding requires an owned figure in a serialized render session.')
    try:
        with BytesIO() as image:
            fig.savefig(image, format='png', dpi=120, bbox_inches='tight')
            return image.getvalue()
    finally:
        plt.close(fig)
