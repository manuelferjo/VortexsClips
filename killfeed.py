"""
Killfeed en la vertical: en cada kill TUYA se recorta del directo la línea exacta que aparece en el
killfeed (con su arma, headshot, wallbang, habilidad, agentes y nombres: es la imagen real) y se queda
fija; las siguientes de la misma ronda se van apilando debajo, como en los edits.

Cómo encuentra la línea: compara el killfeed justo antes y justo después de la kill (Riot da el
segundo exacto). Las líneas nuevas entran por ABAJO y todas van alineadas a la derecha, así que la
línea nueva es la franja de abajo que ha cambiado; se recorta a su largo real (cada una mide distinto)
y con fondo transparente fuera de la línea (los extremos inclinados quedan limpios).
"""
import os
import subprocess

import core

# zona del killfeed en la imagen del directo (fracciones del ancho / alto)
KF_X, KF_Y, KF_W, KF_H = 0.685, 0.035, 0.31, 0.27
LINE_H_1080 = 34          # alto de una línea a 1080p


def grab_region(vod: str, t: float):
    """Fotograma del killfeed a tamaño real (numpy H x W x 3) en el segundo t del VOD."""
    import numpy as np
    ffmpeg = core.find_tool("ffmpeg")
    f, lt = core.vod_resolve(vod, t)
    info = core.probe_vod(vod) if not hasattr(grab_region, "_dims") or grab_region._dims[0] != vod \
        else {"width": grab_region._dims[1], "height": grab_region._dims[2]}
    W, H = int(info.get("width") or 1920), int(info.get("height") or 1080)
    grab_region._dims = (vod, W, H)
    cw, ch = int(W * KF_W) // 2 * 2, int(H * KF_H) // 2 * 2
    cx, cy = int(W * KF_X), int(H * KF_Y)
    r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, lt):.3f}", "-i", f,
                        "-frames:v", "1", "-vf", f"crop={cw}:{ch}:{cx}:{cy}", "-f", "rawvideo", "-pix_fmt", "rgb24",
                        "pipe:1"], capture_output=True, **core._no_window())
    if len(r.stdout) < cw * ch * 3:
        return None
    return np.frombuffer(r.stdout[: cw * ch * 3], dtype=np.uint8).reshape(ch, cw, 3)


def _masks(img):
    import numpy as np
    a = img.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    teal = (g > 140) & (b > 110) & (r < 130) & (g > r + 50) & (b < g + 10)   # (no el azul cielo de Abyss)
    red = (r > 190) & (g < 120) & (b < 130)
    yel = (r > 190) & (g > 170) & (b < 110)
    return teal, red, yel


def _segs(m, min_w=1):
    out, x, n = [], 0, len(m)
    while x < n:
        if m[x]:
            a = x
            while x < n and m[x]:
                x += 1
            if x - a >= min_w:
                out.append((a, x))
        x += 1
    return out


def own_marker(band, src_h: int = 1080):
    """
    Toda línea empieza con un marcador de color justo antes del retrato de quien mata: amarillo en
    las TUYAS («Me»), verde en las de compañeros, rojo en las de rivales. Está a ~4,9 líneas de alto a
    la izquierda de donde empieza la franja verde del nombre. Devuelve (x_inicio_marcador) si es tuya.
    """
    import numpy as np
    lh = LINE_H_1080 * src_h / 1080.0
    core_ = band[3:-3] if band.shape[0] > 10 else band
    teal, red, yel = _masks(core_)
    t_cols = teal.mean(axis=0) > 0.5
    # la franja del nombre suele ser la primera zona verde azulada ancha, pero algunos retratos
    # (Sova, Neon, Fade…) tienen azules que también lo parecen y la adelantan: se prueba cada una
    cands = [s_[0] for s_ in _segs(t_cols) if s_[1] - s_[0] >= 0.3 * lh]
    if not cands:
        return None
    c = core_.astype(np.int16)
    pure = (c[..., 0] > 200) & (c[..., 1] > 200) & (c[..., 2] < 80)
    for xt in cands:
        r = _marker_at(core_, pure, yel, xt, lh)
        if r is not None:
            # en tus kills el que muere es un rival: la línea ACABA en rojo. Si acaba en verde, la víctima
            # eres tú («X → Me») y el amarillo era el de tu retrato o el del retrato del que te mata
            # (se compara dónde está el rojo respecto al verde a la derecha del marcador, no solo el
            # final: la pastilla del delay de tu emisión puede tapar el final de la línea)
            rc = np.flatnonzero(red[:, r:].mean(axis=0) > 0.5)
            tcc = np.flatnonzero(teal[:, r:].mean(axis=0) > 0.5)
            if len(rc) >= 0.4 * lh and len(tcc) >= 0.4 * lh and np.median(rc) < np.median(tcc):
                continue
            return r
    # línea tan larga (Operator con modificadores y nombre largo) que su marcador queda fuera del
    # recorte por la izquierda: las tuyas llevan un marco amarillo arriba y abajo alrededor de tu retrato
    if band.shape[0] > 10:
        _t, _r, yb = _masks(band)
        edge = int(1.2 * lh)
        top = max(yb[i, :edge].mean() for i in range(0, 3))
        bot = max(yb[-i, :edge].mean() for i in range(1, 4))
        if top >= 0.8 and bot >= 0.8:
            rc = np.flatnonzero(red.mean(axis=0) > 0.5)
            tcc = np.flatnonzero(teal.mean(axis=0) > 0.5)
            if len(rc) >= 0.4 * lh and len(tcc) >= 0.4 * lh and np.median(rc) > np.median(tcc):
                return 0
        # (y en cualquier sitio de la línea: con algunos agentes, como Waylay, el marcador es una
        # cuña finísima y el «Me» sale en verde oscuro; lo que sí se ve claro es ese marco amarillo
        # arriba y abajo de tu retrato, de casi un retrato de ancho; 30/12)
        def span(row):
            xs = np.flatnonzero(row)
            return (xs.min(), xs.max(), len(xs)) if len(xs) else None
        tops = [s for s in (span(yb[i]) for i in range(0, 3)) if s and s[2] >= 0.6 * lh]
        bots = [s for s in (span(yb[-i]) for i in range(1, 4)) if s and s[2] >= 0.6 * lh]
        if tops and bots:
            t_, b_ = max(tops, key=lambda s: s[2]), max(bots, key=lambda s: s[2])
            ov = min(t_[1], b_[1]) - max(t_[0], b_[0])
            if ov >= 0.6 * lh and t_[1] - t_[0] <= 3 * lh:
                x0 = max(t_[0], b_[0])
                rc = np.flatnonzero(red.mean(axis=0) > 0.5)
                rc = rc[rc > x0]
                if len(rc) >= 0.4 * lh:
                    return int(x0)
    return None


def _marker_at(core_, pure, yel, xt, lh):
    import numpy as np
    # tu marcador es un bloque amarillo casi de arriba abajo justo antes de tu retrato, con un núcleo
    # de amarillo PURO (≈240,244,9). Según el agente el bloque es más ancho y puro (≈11 px de puro) o
    # más estrecho con algo de degradado (Sova: ~18 px amarillos y 3–5 de puro). En las líneas de
    # compañeros ahí hay su retrato o fondo, sin ese bloque. Su distancia a la franja verde también
    # depende del agente: entre ~1,5 y ~5,6 líneas de alto a la izquierda.
    w0, w1 = max(0, int(xt - 6.6 * lh)), max(0, int(xt - 1.5 * lh))
    if w1 <= w0:
        return None
    ycol = yel[:, w0:w1].mean(axis=0) >= 0.6
    pcol = pure[:, w0:w1].mean(axis=0) >= 0.5
    best = None
    for a, b in _segs(ycol):
        if not (0.15 * lh <= b - a <= 1.3 * lh):          # (el de Hush mide ~10 px; con Vyse, ~6)
            continue
        if int(pcol[a:b].sum()) < 3:
            continue
        best = (w0 + a, w0 + b)              # el más cercano al nombre
    if best is None:
        best = _chevron(pure, yel, w0, w1)
    if best is None:
        return None
    a = best[0]
    ycols = yel.mean(axis=0) > 0.15
    while a > 0 and ycols[a - 1] and (best[1] - a) < 1.3 * lh:
        a -= 1
    return a


def _chevron(pure, yel, w0, w1):
    """Otra forma del marcador (p. ej. con Sova): una raya vertical de amarillo puro de 2–4 px de
    alto completo con una punta de flecha amarilla a su alrededor (◀|), que cubre parte de la altura."""
    pm = pure.mean(axis=0)
    ym = yel.mean(axis=0)
    n = len(pm)
    best = None
    # la raya: amarillo casi de arriba abajo, con buena parte puro (la compresión del directo lo ensucia)
    for a, b in _segs((ym[w0:w1] >= 0.85) & (pm[w0:w1] >= 0.5)):
        a, b = w0 + a, w0 + b
        if b - a > 5:
            continue
        right = ym[b:min(n, b + 14)]
        left = ym[max(0, a - 8):a]
        if int(((right > 0.1) & (right < 0.75)).sum()) >= 8 and int(((left > 0.03) & (left < 0.8)).sum()) >= 3:
            best = (max(0, a - 8), b + 14)
    return best


def lines(img, src_h: int = 1080):
    """Líneas del killfeed en la imagen: [(y0, y1, x_marcador_propio o None)]. Se buscan por sus
    colores (franja verde azulada / roja), que no dependen del fondo del juego."""
    teal, red, yel = _masks(img)
    h, w = teal.shape
    lh = LINE_H_1080 * src_h / 1080.0
    bar = (teal | red)[:, int(w * 0.30):int(w * 0.98)]
    # fondo del juego del mismo color (pared verde azulada, humo rojo…): esas columnas son de ese color
    # en casi toda la altura, no solo en una línea; no cuentan
    bg = bar.mean(axis=0) > 0.6
    if bg.any() and (~bg).sum() >= bar.shape[1] * 0.3:
        bar = bar[:, ~bg]
    cov = bar.mean(axis=1)
    on = cov >= 0.15
    rb = red[:, int(w * 0.30):int(w * 0.98)].mean(axis=1)
    tb = teal[:, int(w * 0.30):int(w * 0.98)].mean(axis=1)
    quiet = rb < 0.01
    if quiet.sum() > h * 0.3 and tb[quiet].mean() > 0.2:
        # fondo del juego verde azulado como las líneas (por filas, no por columnas): solo sirve el
        # rojo del nombre de la víctima para encontrar cada línea
        cov = rb
        on = cov >= 0.06
        g_lo = 0.03
    else:
        g_lo = 0.08
    # dentro de una línea corta (nombre corto, icono de habilidad) algunas filas tienen poco color por
    # el texto blanco: un hueco corto con algo de color entre dos tramos de línea se rellena
    gmax = max(2, int(round(LINE_H_1080 * src_h / 1080.0 * 0.4)))
    y = 0
    while y < h:
        if not on[y] and y > 0 and on[y - 1]:
            y1 = y
            while y1 < h and not on[y1] and cov[y1] >= g_lo:
                y1 += 1
            if y1 < h and on[y1] and y1 - y <= gmax:
                # (solo si todo junto sigue midiendo como una línea: no se juntan dos líneas)
                ya = y
                while ya > 0 and on[ya - 1]:
                    ya -= 1
                yb = y1
                while yb < h and on[yb]:
                    yb += 1
                if yb - ya <= LINE_H_1080 * src_h / 1080.0 * 1.3:
                    on[y:y1] = True
            y = y1
        y += 1
    out, y = [], 0
    top = int(h * 0.20)                 # por encima: marcador y pastilla «Sin delay», nunca líneas
    while y < h:
        if on[y]:
            y0 = y
            while y < h and on[y]:
                y += 1
            n = y - y0
            # una línea de verdad mide ~34 px a 1080p y hay un hueco entre líneas; un fondo de color
            # (pared, destello) da franjas de otro alto
            if y0 >= top and lh * 0.8 <= n <= lh * 1.3:
                out.append((y0, y, own_marker(img[y0:y], src_h)))
            elif lh * 0.45 <= n < lh * 0.8 and y <= top + lh * 1.5:
                # la primera línea con la mitad de arriba tapada por la pastilla «EN DIRECTO · Sin delay»
                # de tu emisión: se ve solo su parte de abajo; se toma con su alto normal
                ya = max(0, y - int(round(lh)))
                out.append((ya, y, own_marker(img[ya:y], src_h)))
        y += 1
    # tus líneas tienen un borde amarillo fino abajo: con un fondo del mismo color que las líneas (pared
    # verde azulada…) las franjas de color no sirven, pero ese borde sí
    import numpy as np
    L = int(round(lh))
    for yy in range(max(top, L), h - 2):
        row = yel[yy]
        if row.sum() < lh * 1.7:
            continue
        idx = np.flatnonzero(row)
        # tramo continuo más largo
        cuts = np.flatnonzero(np.diff(idx) > 2)
        starts = np.r_[idx[0], idx[cuts + 1]]
        ends = np.r_[idx[cuts], idx[-1]]
        k = int(np.argmax(ends - starts))
        xs, xe = int(starts[k]), int(ends[k]) + 1
        if xe - xs < lh * 1.7 or (yy + 1 < h and yel[yy + 1, xs:xe].mean() > 0.5):
            continue                      # (la fila de abajo del borde: se toma la última)
        # fino: ni encima (dentro de la línea) ni debajo es amarillo
        if yel[max(0, yy - L // 2), xs:xe].mean() > 0.3 or (yy + 3 < h and yel[yy + 3, xs:xe].mean() > 0.3):
            continue
        yb = yy + 1
        ya = yb - L
        # y su borde de arriba, una línea más arriba (así no se confunde con el de arriba de otra
        # línea ni con el borde de la pastilla «Sin delay»)
        if max(yel[r, xs:xe].mean() for r in range(max(0, ya - 3), ya + 4)) < 0.25:
            continue
        if any(o[0] < yb - 4 and ya + 4 < o[1] for o in out):   # (ya hay una línea ahí)
            continue
        mx = own_marker(img[ya:yb], src_h)
        out.append((ya, yb, mx if mx is not None else xs))
    out.sort()
    return out


def grab_seq(vod: str, t: float, dur: float, fps: int = 10) -> list:
    """Fotogramas del killfeed a tamaño real entre t y t+dur (fps por segundo), en una sola lectura."""
    import numpy as np
    ffmpeg = core.find_tool("ffmpeg")
    if not hasattr(grab_region, "_dims") or grab_region._dims[0] != vod:
        info = core.probe_vod(vod)
        grab_region._dims = (vod, int(info.get("width") or 1920), int(info.get("height") or 1080))
    _, W, H = grab_region._dims
    cw, ch = int(W * KF_W) // 2 * 2, int(H * KF_H) // 2 * 2
    cx, cy = int(W * KF_X), int(H * KF_Y)
    f, lt = core.vod_resolve(vod, t)
    r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, lt):.3f}", "-t", f"{dur:.3f}",
                        "-i", f, "-an", "-vf", f"fps={fps},crop={cw}:{ch}:{cx}:{cy}", "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "pipe:1"], capture_output=True, **core._no_window())
    sz = cw * ch * 3
    n = len(r.stdout) // sz
    return [np.frombuffer(r.stdout[i * sz:(i + 1) * sz], dtype=np.uint8).reshape(ch, cw, 3) for i in range(n)]


def _name_mask(img, y0, y1):
    """Texto blanco (nombre de a quién mataste) de la parte roja de una línea, o None."""
    import numpy as np
    w = img.shape[1]
    band = img[max(0, y0 + 2):max(0, y1 - 2)]
    if band.shape[0] < 6:
        return None
    # rojo tolerante: cuando la línea se va apagando antes de caducar, su rojo se vuelve rosado
    bi = band.astype(np.int16)
    rr_, gg_, bb_ = bi[..., 0], bi[..., 1], bi[..., 2]
    red = (rr_ > 140) & (rr_ > gg_ + 45) & (rr_ > bb_ + 35) & (np.abs(gg_ - bb_) < 40)  # rosado sí, naranja no
    xa, xe = int(w * 0.30), int(w * 0.978)
    # la parte roja de la propia línea es el último tramo rojo largo antes del retrato (a la derecha);
    # un fondo rojo o naranja a la izquierda de la línea o el distintivo de racha no cuentan
    # (con la mitad de abajo de la línea: la de arriba puede taparla la pastilla «Sin delay»)
    hb = red.shape[0]
    on = red[int(hb * 0.5):, xa:xe].mean(axis=0) >= 0.3
    runs, i = [], 0
    while i < len(on):
        if on[i]:
            j = i
            while j < len(on) and on[j]:
                j += 1
            runs.append((i, j))
            i = j
        else:
            i += 1
    runs = [r for r in runs if r[1] - r[0] >= 16]
    if not runs:
        return None
    # el tramo que llega hasta el retrato (en tus líneas, el nombre de a quién mataste); si ninguno
    # llega (línea de otro: su rojo va a la izquierda), el primero
    lhp = max(8, y1 - y0)
    # el tramo largo más a la derecha (los trocitos junto al retrato, con el degradado rosado, no)
    big = [r for r in runs if r[1] - r[0] >= lhp and r[0] < (xe - xa) - 2 * lhp]
    x0 = xa + (big[-1][0] if big else runs[0][0])
    # umbral relativo: cuando la línea se desvanece (va a caducar) o hay un destello, todo cambia de
    # brillo a la vez, pero el texto sigue siendo lo más claro de la parte roja
    mn = band.min(axis=2).astype(np.int16)
    part = mn[:, x0:int(w * 0.97)]
    if part.size == 0:
        return None
    top = float(np.percentile(part, 97))
    thr = max(110.0, top * 0.82)
    return x0, mn > thr


def _left_side(img, y0, y1, x0):
    """Color de la línea justo a la izquierda de su nombre rojo: 'verde' (kill de tu equipo),
    'rojo' (de un enemigo) o None si no se ve claro."""
    lh = max(8, y1 - y0)
    xa, xb = max(0, int(x0 - 2.2 * lh)), max(0, int(x0 - 0.15 * lh))
    if xb - xa < 6:
        return None
    hb = y1 - y0
    band = img[y0 + int(hb * 0.5):max(y0 + int(hb * 0.5) + 1, y1 - 3), xa:xb]
    if band.size == 0:
        return None
    teal, red, _y = _masks(band)
    t, r = float(teal.mean()), float(red.mean())
    if t > 0.25 and t > 2 * r:
        return "verde"
    if r > 0.25 and r > 2 * t:
        return "rojo"
    return None


def same_line(img_a, a0, a1, img_b, b0, b1, tol: float = 28.0) -> bool:
    """¿Es la misma línea del killfeed (aunque esté a otra altura)?
    Se compara sobre todo el NOMBRE (texto blanco de la parte roja): no depende del fondo, que se
    transparenta, ni de la pastilla que tapa parte de la línea. Si no hay nombre que comparar, el color."""
    import numpy as np
    h = min(a1 - a0, b1 - b0) - 8
    if h < 8:
        return False
    w = img_a.shape[1]
    na, nb = _name_mask(img_a, a0, a1), _name_mask(img_b, b0, b1)
    if na and nb:
        # la misma línea tiene su parte roja empezando en el mismo sitio (solo se mueve en vertical)
        icon = False
        if abs(na[0] - nb[0]) > 10:
            # (salvo un icono rojo y blanco delante del nombre, como el del clon de Phoenix: según el
            # fotograma la parte roja «empieza» antes o después de él; 30/12)
            lo_, hi_ = min(na[0], nb[0]), max(na[0], nb[0])
            if hi_ - lo_ > 2.6 * (a1 - a0):
                return False
            im_lo, y_lo = (img_a, (a0, a1)) if na[0] == lo_ else (img_b, (b0, b1))
            _t, rr, _y = _masks(im_lo[y_lo[0] + 3:y_lo[1] - 3, lo_:hi_])
            if rr.mean() < 0.3:
                return False
            icon = True
        # y lo que hay a la izquierda del nombre es del mismo color: tu kill (verde) no es la línea roja
        # de un enemigo con el mismo nombre (p. ej. la Clove que se revive con su ulti: «X ♥ X»)
        if not icon:
            sa, sb = _left_side(img_a, a0, a1, na[0]), _left_side(img_b, b0, b1, nb[0])
            if sa and sb and sa != sb:
                return False
        x0 = max(na[0], nb[0]) if icon else min(na[0], nb[0])
        # hasta el retrato (el retrato tiene brillos blancos que cambian con el fondo)
        xb = int(w * 0.978 - 1.6 * (a1 - a0))
        if xb - x0 < 20:
            xb = int(w * 0.97)
        ma = na[1][:, x0:xb]
        n = min(ma.shape[0], nb[1].shape[0])
        if ma[:n].sum() >= 25 and nb[1][:n, x0:xb].sum() >= 25:   # (hay nombre que comparar)
            best = 0.0
            # solo la mitad de abajo de la línea: la de arriba puede taparla la pastilla «Sin delay»
            r0, r1 = int(n * 0.38), int(n * 0.92)
            nbm = nb[1][r0:r1, x0:xb]
            ma = ma[r0:r1]
            n = r1 - r0
            for dy in range(-6, 7):        # (mientras sube al caducar la de encima, va unos píxeles movida)
                A, B = (ma[0:n - dy], nbm[dy:n]) if dy >= 0 else (ma[-dy:n], nbm[0:n + dy])
                for dx in range(-6, 7):
                    Bs = np.roll(B, dx, axis=1)
                    u = (A | Bs).sum()
                    if u:
                        best = max(best, (A & Bs).sum() / u)
            return best >= 0.55
    # (la banda de una línea puede salir unos píxeles más arriba o más abajo, sobre todo mientras sube
    # en el killfeed al caducar la de encima: se prueba con ese pequeño desplazamiento)
    xa, xb = int(w * 0.45), int(w * 0.97)
    pa = img_a[a0 + 4:a0 + 4 + h, xa:xb].astype(np.int16)
    best = 1e9
    for dy in range(-4, 5):
        y = b0 + 4 + dy
        if y < 0 or y + h > img_b.shape[0]:
            continue
        pb = img_b[y:y + h, xa:xb].astype(np.int16)
        best = min(best, float(np.abs(pa - pb).mean()))
    return best < tol


def _match_lines(before, after, src_h: int = 1080, known=(), own_only: bool = True):
    """Líneas de «después» (de arriba a abajo) y si cada una ya estaba antes (o es de las ya colocadas)."""
    olds = lines(before, src_h) if before is not None and before.shape == after.shape else []
    # las que ya estaban: las de «antes» y tus líneas ya colocadas (sin repetir la misma línea dos veces)
    pool = [(before, b0, b1) for b0, b1, _bmx in olds]
    for img, k0, k1 in known:
        if not any(same_line(img, k0, k1, pi, p0, p1) for pi, p0, p1 in pool[:len(olds)]):
            pool.append((img, k0, k1))
    # emparejado de arriba a abajo y una a una: dos líneas iguales (p. ej. matas dos veces a la misma
    # Clove que se revive) no se «explican» con una sola de antes
    # (y en orden: el killfeed no cambia el orden de las líneas, así que una de «después» que está debajo
    # de otra solo puede ser una de «antes» que también estaba debajo)
    # (se emparejan TODAS las líneas, también las de otros, para respetar el orden: una tuya que sale
    # debajo de la línea roja de un enemigo no puede ser una tuya de antes que estaba encima de ella)
    al_all = lines(after, src_h)
    used, was_all, last = set(), [], -1
    nold = len(olds)
    lh_min = LINE_H_1080 * src_h / 1080.0 * 0.75
    full = lambda a0, a1: a1 - a0 >= lh_min and a0 > 2
    rank, r_ = [], -1                       # puesto de cada línea de «antes» contando solo las enteras
    for b0, b1, _bmx in olds:
        if full(b0, b1):
            r_ += 1
        rank.append(max(0, r_))
    idx = -1
    for y0, y1, mx in al_all:
        # (solo cuentan líneas enteras: un trozo suelto arriba, de una que se va, no)
        if full(y0, y1):
            idx += 1
        # las líneas solo se van por arriba y entran por abajo: la idx-ésima de «después» no puede ser
        # una de «antes» que tenía menos de idx líneas encima
        hit = next((k for k, (pi, p0, p1) in enumerate(pool)
                    if k not in used and (k >= nold or (k > last and rank[k] >= idx))
                    and same_line(pi, p0, p1, after, y0, y1)
                    and (mx is None or k >= nold or _yellow_at(pi, p0, p1, mx, src_h))), None)
        if hit is not None:
            used.add(hit)
            if hit < nold:
                last = hit
        was_all.append(hit is not None)
    al, was = [], []
    for ln, w_ in zip(al_all, was_all):
        if ln[2] is not None or not own_only:
            al.append(ln)
            was.append(w_)
    return al, was


def _yellow_at(img, y0, y1, x, src_h: int = 1080) -> bool:
    """¿Hay amarillo de marcador en esa línea justo donde está el tuyo? Una línea tuya y la de un compañero
    que mató al MISMO rival (una Clove que se revive, 13/12) tienen la misma parte roja; lo que las
    distingue es tu marcador amarillo: la de antes no lo tiene ahí."""
    lh = LINE_H_1080 * src_h / 1080.0
    # si la de antes ya se reconoce como tuya, vale (el marcador puede salir unos píxeles movido, o
    # confundirse con un fondo amarillo: 30/12, Bind)
    try:
        if own_marker(img[y0:y1], src_h) is not None:
            return True
    except Exception:
        pass
    band = img[max(0, y0 - 2):y1 + 2]
    _t, _r, yel = _masks(band)
    a, b = max(0, int(x - 1.5 * lh)), min(band.shape[1], int(x + 1.5 * lh))
    if b <= a:
        return True
    # (el marcador de arriba abajo, o solo el marco amarillo de arriba y abajo de tu retrato)
    return float(yel[:, a:b].mean()) >= 0.05


def find_new_lines(before, after, src_h: int = 1080, n: int = 1, known=()) -> list:
    """
    Las n líneas TUYAS (marcador amarillo) más bajas del killfeed «después» que no estaban ya igual
    «antes», ordenadas de arriba a abajo (= en el orden en que salieron). Cada una: (x0, y0, x1, y1, alpha).
    """
    import numpy as np
    if after is None:
        return []
    h, w = after.shape[:2]
    lh = LINE_H_1080 * src_h / 1080.0
    al, was = _match_lines(before, after, src_h, known)
    news = []
    for (y0, y1, mx), old in zip(reversed(al), reversed(was)):
        # ¿ya estaba antes (en cualquier altura: cuando caduca una de arriba, todas suben)?
        if old:
            break                       # por encima de una que ya estaba, todo es anterior
        news.append((y0, y1, mx))
        if len(news) >= n:
            break
    out = []
    for y0, y1, mx in reversed(news):
        y0, y1 = max(0, y0 - 1), min(h, y1 + 1)
        teal, red, yel = _masks(after[y0:y1])
        x1 = int(round(w * 0.978))
        x0 = max(0, mx - 2)
        # el «III» / «IV» de racha va a la izquierda del marcador, separado por un hueco
        win0 = max(0, int(x0 - lh * 1.8))
        rr = red[:, win0:x0]
        badge = False
        if rr.any():
            cols = np.flatnonzero(rr.sum(axis=0) >= 3)
            if len(cols):
                c0, c1 = win0 + int(cols.min()), win0 + int(cols.max()) + 1
                # solo si es de verdad un distintivo: pequeño, sin tocar el borde de la ventana y sin
                # seguir por encima ni por debajo de la línea (un fondo rojo o naranja sí sigue)
                _t2, red_all, _y2 = _masks(after)
                above = red_all[max(0, y0 - 6):max(0, y0 - 2), c0:c1]
                below = red_all[min(h, y1 + 2):min(h, y1 + 6), c0:c1]
                bg_ = (above.mean() if above.size else 0) > 0.25 or (below.mean() if below.size else 0) > 0.25
                if c1 - c0 <= lh * 1.3 and cols.min() > 2 and not bg_:
                    x0 = c0 - 2
                    badge = True
        x0 = max(0, x0)
        # transparencia: desde el marcador (inclinado, por fila) hasta el borde derecho, más el distintivo
        sub_r, sub_y = red[:, x0:x1], yel[:, x0:x1]
        hh, ww = sub_y.shape
        alpha = np.zeros((hh, ww), dtype=np.uint8)
        m0 = mx - x0
        for r in range(hh):
            yy = np.flatnonzero(sub_y[r, max(0, m0 - 2): m0 + int(lh * 1.2)])
            start = max(0, m0 - 2) + (int(yy[0]) if len(yy) else 2)
            alpha[r, start:] = 255
            idx = np.flatnonzero(sub_r[r, : max(0, m0 - 2)]) if badge else []
            if len(idx) >= 2:
                alpha[r, idx[0]: idx[-1] + 1] = 255
        out.append((x0, y0, x1, y1, alpha))
    return out


def find_new_line(before, after, src_h: int = 1080):
    r = find_new_lines(before, after, src_h, 1)
    return r[0] if r else None


def save_rgba(after, box, path: str) -> tuple[int, int]:
    """Guarda la línea recortada como PNG con transparencia. Devuelve (ancho, alto)."""
    import numpy as np
    x0, y0, x1, y1, alpha = box
    rgb = after[y0:y1, x0:x1]
    rgba = np.dstack([rgb, alpha]).astype(np.uint8)
    hh, ww = rgba.shape[:2]
    ffmpeg = core.find_tool("ffmpeg")
    r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba",
                        "-s", f"{ww}x{hh}", "-i", "pipe:0", "-frames:v", "1", path],
                       input=rgba.tobytes(), capture_output=True, **core._no_window())
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-300:])
    return ww, hh


# ---------------------------------------------------------------- preparar las líneas de un vídeo
OUT_LINE_H = 42          # alto de cada línea en la vertical (1080x1920): como en tus edits
GAP = 10
OUT_MAX_W = 486          # 45 % de los 1080 de ancho: la línea nunca llega al centro (la mira)
SEQ_FPS = 10


def locate(seq, t0, cl, H, known=(), fps=SEQ_FPS, after_t=None):
    """
    En los fotogramas seq (desde t0, fps por segundo): las líneas de las kills cl [(t_vod, t_vídeo)].
    Devuelve ([((t_vod, t_vídeo), caja, momento en que entra)], fotograma del que se recortan).
    known: tus líneas de la ronda ya colocadas, que no cuentan como nuevas.
    """
    n = len(cl)
    # after_t: momento en que entró tu kill anterior de la ronda. Con kills muy seguidas, su línea
    # podría verse aún como «nueva» desde t0 (sobre todo si mientras tanto ha subido de sitio);
    # entonces la imagen «antes» se toma justo después de que esa entrara.
    if after_t is not None:
        import math
        k = int(math.ceil((after_t + 0.4 - t0) * fps))
        if 0 < k < len(seq) - 2:
            seq, t0 = seq[k:], t0 + k / fps
    before = seq[0]

    def new(i):
        return find_new_lines(before, seq[i], H, n, known)
    # la imagen «después»: el primer momento en que tus líneas nuevas están enteras (y estables);
    # no un fotograma fijo, que puede caer cuando el killfeed está tapado (destello, muerte…)
    best_i, boxes = None, []
    cache = {}

    def new_c(i):
        if i not in cache:
            cache[i] = new(i) if 0 < i < len(seq) else []
        return cache[i]

    def steady(i, got):
        """Que no sea un fotograma suelto (transición, destello): sigue ahí en alguno de los 3 siguientes."""
        if i + 1 >= len(seq):
            return True
        for j in range(i + 1, min(len(seq), i + 4)):
            nxt = new_c(j)
            if len(nxt) >= len(got) and all(any(abs(b[1] - c[1]) <= 8 for c in nxt) for b in got):
                return True
        return False
    for i in range(1, len(seq)):
        got = new_c(i)
        if len(got) > len(boxes) and steady(i, got):
            best_i, boxes = i, got
        if boxes and len(boxes) == n and i >= best_i + 2:
            break
    if not boxes:
        return [], None
    # se recorta un par de fotogramas después de que entre (ya con su amarillo pleno)
    src_i = min(len(seq) - 1, best_i + 2)
    again = new_c(src_i)
    if len(again) == len(boxes):
        boxes = again
    else:
        src_i = best_i
    # al entrar, tu línea lleva un barrido amarillo brillante unas décimas (con Chamber se nota mucho,
    # 30/12): de los fotogramas siguientes en que sigue igual, se recorta el que tenga menos amarillo
    # dentro de la línea (sin contar tu marcador y el marco de tu retrato)
    lh_ = LINE_H_1080 * H / 1080.0

    def glare(img, bxs):
        tot = 0.0
        for b in bxs:
            x0_, y0_, x1_, y1_ = b[0], b[1], b[2], b[3]
            a_ = int(x0_ + 1.6 * lh_)
            if x1_ - a_ < lh_:
                continue
            _t, _r, yl = _masks(img[y0_ + 3:y1_ - 3, a_:x1_])
            tot += float(yl.mean())
        return tot
    best_g = glare(seq[src_i], boxes)
    for j in range(src_i + 1, min(len(seq), best_i + 10)):
        if best_g < 0.02:
            break
        got = new_c(j)
        if len(got) != len(boxes) or not all(abs(a[1] - b[1]) <= 3 for a, b in zip(got, boxes)):
            continue
        g_ = glare(seq[j], got)
        if g_ < best_g - 0.01:
            best_g, src_i, boxes = g_, j, got
    found = []
    for (tv, tout), box in zip(cl[n - len(boxes):], boxes):
        appear = None
        for i in range(1, src_i + 1):
            # primer fotograma en que esta línea ya se reconoce como TUYA y nueva, en su sitio
            # (comparando su contenido: con varias seguidas, cada una con la suya)
            # (por su contenido, a cualquier altura y aunque aún no se reconozca su marcador amarillo:
            # al entrar, con su destello, puede salir más abajo y subir cuando caduca la de encima)
            al_, was_ = _match_lines(before, seq[i], H, known, own_only=False)
            if any(same_line(seq[i], y0, y1, seq[src_i], box[1], box[3])
                   for (y0, y1, _m), old_ in zip(al_, was_) if not old_):
                appear = t0 + i / fps - 0.1      # el amarillo llega ~0,1 s después de la línea
                break
        if appear is None:
            appear = t0 + best_i / fps
        found.append(((tv, tout), box, appear))
    return found, seq[src_i]


# ---------------------------------------------------------------- a quién mataste (retrato del agente)
# En el killfeed, a la derecha de cada línea sale el retrato del agente al que mataste: el
# «killfeedPortrait» de Riot (valorant-api.com), en espejo y del alto de la línea. Se descarga una vez
# y se guarda; si no se puede descargar, la comprobación simplemente no se hace.
_PORTRAITS: dict | None = None


def _norm_agent(n: str) -> str:
    return "".join(ch for ch in str(n).lower() if ch.isalnum())


def portraits() -> dict:
    """{agente normalizado: imagen RGBA en espejo} (vacío si no hay forma de tenerlas)."""
    global _PORTRAITS
    if _PORTRAITS is not None:
        return _PORTRAITS
    _PORTRAITS = {}
    try:
        import json
        import urllib.request
        from PIL import Image
        # primero los que vienen con el programa (por si en ese PC no se pueden descargar)
        try:
            import ui as _ui
            bd = os.path.join(_ui.res_dir(), "agentes")
        except Exception:
            bd = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agentes")
        if os.path.isdir(bd):
            for fn in os.listdir(bd):
                if fn.endswith(".png"):
                    try:
                        _PORTRAITS[fn[:-4]] = Image.open(os.path.join(bd, fn)).convert("RGBA").transpose(
                            Image.FLIP_LEFT_RIGHT)
                    except Exception:
                        pass
        d = os.path.join(core.data_dir(), "agentes")
        os.makedirs(d, exist_ok=True)
        idx = os.path.join(d, "agentes.json")

        def get(url, path):
            req = urllib.request.Request(url, headers={"User-Agent": "VortexsClips/1.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = r.read()
            with open(path, "wb") as f:
                f.write(data)

        def load_idx():
            with open(idx, encoding="utf-8") as f:
                return {_norm_agent(a["displayName"]): a.get("killfeedPortrait")
                        for a in json.load(f)["data"] if a.get("killfeedPortrait")}
        try:
            items = load_idx()
        except Exception:
            items = {}
        # agentes nuevos: la lista se refresca como mucho una vez al día
        import time
        if not items or time.time() - os.path.getmtime(idx) > 86400:
            try:
                get("https://valorant-api.com/v1/agents?isPlayableCharacter=true", idx + ".tmp")
                os.replace(idx + ".tmp", idx)
                items = load_idx()
            except Exception:
                pass
        for n, url in items.items():
            if n in _PORTRAITS:
                continue
            p = os.path.join(d, n + ".png")
            try:
                if not os.path.isfile(p):
                    get(url, p + ".tmp")
                    os.replace(p + ".tmp", p)
                _PORTRAITS[n] = Image.open(p).convert("RGBA").transpose(Image.FLIP_LEFT_RIGHT)
            except Exception:
                continue
    except Exception:
        _PORTRAITS = {}
    return _PORTRAITS


_PCACHE: dict = {}

# ---------------------------------------------------------------- icono del arma de la línea
_WEAPONS = None
_SLOTS = ("ability1", "ability2", "grenade", "ultimate")


def weapons() -> dict:
    """Iconos del killfeed (armas y habilidades), en el sentido del killfeed (apuntando a la víctima):
    {clave: (nombre, alfa 0..1)}. Clave: el id del arma o «agente_ranura» (sova_ability1…)."""
    global _WEAPONS
    if _WEAPONS is not None:
        return _WEAPONS
    _WEAPONS = {}
    try:
        import json
        from PIL import Image
        try:
            import ui as _ui
            bd = os.path.join(_ui.res_dir(), "armas")
        except Exception:
            bd = os.path.join(os.path.dirname(os.path.abspath(__file__)), "armas")
        if not os.path.isdir(bd):
            bd = os.path.join(os.path.dirname(os.path.abspath(__file__)), "armas")
        with open(os.path.join(bd, "nombres.json"), encoding="utf-8") as f:
            names = json.load(f)
        import numpy as np
        for key, nm in names.items():
            p = os.path.join(bd, key + ".png")
            if not os.path.isfile(p):
                continue
            a = np.asarray(Image.open(p).convert("RGBA"))[..., 3]
            ys, xs = np.where(a > 40)
            if len(xs) == 0:
                continue
            a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1][:, ::-1]
            _WEAPONS[key.lower()] = (nm, a.astype(np.float32) / 255.0)
    except Exception:
        _WEAPONS = {}
    return _WEAPONS


def weapon_key(m, k) -> str:
    """Qué icono debería salir en la línea de esa kill."""
    wid = (k.weapon_id or "").strip().lower()
    wt = (k.weapon_type or "").lower()
    if wid in _SLOTS or "ability" in wt:
        if wid not in _SLOTS:
            return ""
        ags = getattr(m, "agents", None) or {}
        ag = ags.get(k.killer) or (m.agent if k.killer == m.my_puuid else "")
        return f"{_norm_agent(ag)}_{wid}" if ag else ""
    return wid


def weapon_name(key: str) -> str:
    return (weapons().get((key or "").lower()) or (key, None))[0]


def weapon_scores(img, box, keys=None) -> tuple:
    """Parecido (-1..1) del icono blanco de la línea con cada arma -> ({clave: nota}, anchura vista)."""
    import numpy as np
    W = weapons()
    if not W:
        return {}, 0
    y0, y1 = box[1], box[3]
    lh = max(8, y1 - y0)
    nm = _name_mask(img, y0, y1)
    if not nm:
        return {}, 0
    x0 = nm[0]
    from PIL import Image
    xa, xb = max(0, int(x0 - 5 * lh)), int(x0 - 0.05 * lh)
    if xb - xa < lh:
        return {}, 0
    reg = img[y0 + 1:y1 - 1, xa:xb].astype(np.float32)
    g = reg.min(axis=2) / 255.0
    msk = g > 0.72
    cols = msk.any(axis=0)
    if cols.sum() < 5:
        return {}, 0
    # el icono es el bloque blanco que acaba más a la derecha (el nombre del que mata va a su izquierda)
    xe = int(np.where(cols)[0].max())
    xs_, gap = xe, 0
    while xs_ > 0:
        if cols[xs_ - 1]:
            gap = 0
        else:
            gap += 1
            if gap > int(0.35 * lh):
                break
        xs_ -= 1
    rows = np.where(msk[:, xs_:xe + 1].any(axis=1))[0]
    if len(rows) == 0:
        return {}, 0
    ya, yb = int(rows.min()), int(rows.max()) + 1
    h, wsub = yb - ya, xe + 1 - xs_
    if h < 4:
        return {}, 0
    out = {}
    for key, (_nm, t) in W.items():
        if keys is not None and key not in keys:
            continue
        wt = max(4, int(round(t.shape[1] * h / t.shape[0])))
        tt = np.asarray(Image.fromarray((t * 255).astype("uint8")).resize((wt, h), Image.BILINEAR)) \
            .astype(np.float32) / 255.0
        tb = tt - tt.mean()
        nb = float((tb * tb).sum())
        best = -1.0
        for dx in range(-3, 4):
            x_ = xe + 1 - wt + dx
            if x_ < 0 or x_ + wt > g.shape[1]:
                continue
            p = g[ya:yb, x_:x_ + wt]
            pa = p - p.mean()
            best = max(best, float((pa * tb).sum() / np.sqrt(float((pa * pa).sum()) * nb + 1e-6)))
        pen = min(wt, wsub) / max(wt, wsub)
        out[key] = best * (0.6 + 0.4 * pen)
    return out, wsub


def weapon_check(img, box, key: str):
    """'ok' si el icono de la línea es ese arma, 'otro' si es claramente otra, '?' si no se sabe.
    -> (veredicto, nombre del arma que se ve si es otra)."""
    key = (key or "").lower()
    W = weapons()
    if not key or key not in W or "_" in key:
        return "?", ""          # (las habilidades no: su icono del killfeed no siempre es el de la API)
    # candidatas: todas las armas y las habilidades de ese agente
    ag = key.split("_")[0] if "_" in key else None
    keys = [k_ for k_ in W if "_" not in k_ or (ag and k_.startswith(ag + "_"))]
    if key not in keys:
        keys.append(key)
    try:
        sc, _w = weapon_scores(img, box, keys)
    except Exception:
        return "?", ""
    if not sc or key not in sc:
        return "?", ""
    best = max(sc, key=sc.get)
    if best != key and sc[best] >= 0.62 and sc[best] - sc[key] >= 0.15:
        return "otro", W[best][0]
    return ("ok" if sc[key] >= 0.55 else "?"), ""


def agent_scores(img, box, agents) -> dict:
    """Parecido (0..1) del retrato de la derecha de la línea `box` con cada uno de esos agentes."""
    import numpy as np
    try:
        from PIL import Image
    except ImportError:          # (sin Pillow no hay comparación de retratos: se sigue sin ella)
        return {}
    P = portraits()
    x0b, y0b, x1b, y1b = box[:4]
    c = img[y0b:y1b, max(0, x1b - 3 * (y1b - y0b)):x1b].astype(np.float32)
    h, W = c.shape[:2]
    out = {}
    if h < 12:
        return out
    for ag in agents:
        n = _norm_agent(ag)
        im = P.get(n)
        if im is None:
            continue
        best = -1.0
        for sc in (0.94, 1.0, 1.06, 1.12, 1.18):
            hh = int(round(h * sc))
            key = (n, hh)
            a = _PCACHE.get(key)
            if a is None:
                a = _PCACHE[key] = np.asarray(im.resize((2 * hh, hh), Image.LANCZOS)).astype(np.float32)
            ww = a.shape[1]
            for e in range(-16, 13, 2):
                x0 = W + e - ww
                for y0 in range(min(-2, -(hh - h) - 2), 3):
                    xa, xb = max(0, x0), min(W, x0 + ww)
                    ya, yb = max(0, y0), min(h, y0 + hh)
                    if xb - xa < h or yb - ya < h * 0.7:
                        continue
                    t = a[ya - y0:yb - y0, xa - x0:xb - x0]
                    m = t[..., 3] > 200
                    if m.sum() < 150:
                        continue
                    A = c[ya:yb, xa:xb][m]
                    B = t[..., :3][m]
                    A = A - A.mean(0)
                    B = B - B.mean(0)
                    v = float((A * B).sum() / np.sqrt((A * A).sum() * (B * B).sum() + 1e-6))
                    if v > best:
                        best = v
        out[ag] = best
    return out


def victim_check(img, box, want, enemies) -> tuple[str, float, str]:
    """
    ¿La línea es de tu kill a `want` (agente)? Devuelve (veredicto, parecido con want, agente que más se
    parece). veredicto: "ok" (es él), "otro" (claramente es otro enemigo), "?" (no se puede saber).
    """
    if not want or not enemies or not portraits():
        return "?", 0.0, ""
    sc = agent_scores(img, box, set(enemies) | {want})
    if _norm_agent(want) not in {_norm_agent(k) for k in sc}:
        return "?", 0.0, ""
    w = sc.get(want, -1.0)
    best = max(sc, key=sc.get)
    if _norm_agent(best) == _norm_agent(want) or w >= 0.5:
        return ("ok" if w >= 0.45 else "?"), w, best
    if sc[best] >= 0.5 and sc[best] - w >= 0.15:
        return "otro", w, best
    return "?", w, best


def _check_victims(found, src, seq, t0, cl, H, known, last_in, g, victim_of, enemies, placed, log):
    """
    Revisa las líneas encontradas antes de ponerlas:
    1) con varias kills seguidas, cada línea va con la kill cuyo agente sale en su retrato;
    2) si el retrato es claramente de OTRO enemigo, se busca otra vez sin esa línea (y si tampoco, no se pone);
    3) nunca la misma línea dos veces en la ronda (salvo que sea el mismo enemigo, p. ej. revivido).
    """
    import itertools
    if not found:
        return [], src
    want = lambda tv: (tuple(victim_of.get((g, round(tv, 3))) or ()) + ("", "", ""))[:3]
    # 1) reparto por retrato
    if len(found) > 1 and enemies:
        boxes = [f[1] for f in found]
        kills = [f[0] for f in found]
        S = [[agent_scores(src, b, [want(k[0])[1]]).get(want(k[0])[1], 0.0) if want(k[0])[1] else 0.0
              for k in kills] for b in boxes]
        best = max(itertools.permutations(range(len(kills))),
                   key=lambda p: sum(S[i][p[i]] for i in range(len(boxes))))
        if list(best) != list(range(len(kills))):
            found = [(kills[best[i]], boxes[i], found[i][2]) for i in range(len(boxes))]
    def problem(s_, b_, vic, ag, wk=""):
        """Por qué no vale esa línea para esta kill (o None si vale)."""
        v, _w, other = victim_check(s_, b_, ag, enemies)
        if v == "otro":
            return f"el retrato es de {other}, no de {ag}"
        wv, wother = weapon_check(s_, b_, wk)
        if wv == "otro":
            return f"el arma de la línea es {wother}, no {weapon_name(wk)}"
        for (ps, pb, pv) in placed:
            if pv and vic and pv == vic:        # el mismo enemigo otra vez (revivido): puede repetirse
                continue
            if same_line(ps, pb[1], pb[3], s_, b_[1], b_[3]):
                return "es la misma línea que la de una kill anterior de la ronda"
        return None

    def phoenix_far(ag, appear, tv):
        """Phoenix con su ulti: matar a su «copia» sale en el killfeed pero no es una kill. Si la víctima
        es Phoenix, la línea tiene que salir pegada a la kill de los datos (no segundos antes)."""
        return ag == "Phoenix" and appear is not None and not (-1.5 <= appear - tv <= 1.2)

    out = []
    for (tv, tout), box, appear in found:
        vic, ag, wk = want(tv)
        cur = (src, box, appear)
        why = problem(src, box, vic, ag, wk)
        if not why and phoenix_far(ag, appear, tv):
            why = "es la de la copia de Phoenix (su ulti), no la kill"
        if why and len(cl) == 1:
            # se busca otra vez sin contar esa línea
            f2, s2 = locate(seq, t0, cl, H, list(known) + [(src, box[1], box[3])], SEQ_FPS, last_in)
            if f2 and problem(s2, f2[0][1], vic, ag, wk) is None and not phoenix_far(ag, f2[0][2], tv):
                log.append(f"{core.fmt_ts(tv)}  la primera línea que salía no valía ({why}): se usa otra")
                cur, why = (s2, f2[0][1], f2[0][2]), None
        if why and why.startswith("el arma"):
            # el arma sola no basta para quitar una línea (skins, iconos tapados...): se avisa y se deja
            log.append(f"{core.fmt_ts(tv)}  ojo: {why} (no se encontró otra, se deja)")
            why = None
        if why:
            log.append(f"{core.fmt_ts(tv)}  no se pone la línea: {why}")
            continue
        # (con la imagen de la que se recorta: si vino de la segunda búsqueda, es otra)
        out.append(((tv, tout), cur[1], cur[2], cur[0]))
    return out, src


LAST_STATS: dict = {}


def match_shifts(stats: dict | None) -> dict:
    """Partidas cuya sincronización ha quedado corta: sus líneas del killfeed entran DESPUÉS de la kill
    de los datos (lo normal es entre 0,1 y 0,6 s antes). -> {partida: segundos a retrasar sus cortes}"""
    out = {}
    for mid, ds in ((stats or {}).get("drift") or {}).items():
        if len(ds) < 2:
            continue
        ds = sorted(ds)
        med = ds[len(ds) // 2] if len(ds) % 2 else (ds[len(ds) // 2 - 1] + ds[len(ds) // 2]) / 2
        # todas tarde y con la mediana claramente pasada (un fallo suelto no mueve la partida)
        if med > 0.25 and sum(1 for d in ds if d > 0.1) >= max(2, int(0.75 * len(ds))):
            out[mid] = round(med + 0.3, 2)
    return out


def snap_cuts(clips: list, stats: dict | None, pre: float = 1.2, post: float = 1.8,
              most: float = 3.0) -> int:
    """Ajusta cada corte a sus kills de verdad: el instante en que entra cada línea tuya en el killfeed
    (no la hora de Riot). Si la primera kill entra pegada al principio del corte, se empieza antes; si la
    última entra pegada al final, se alarga para que se vea. Como mucho `most` segundos por lado y sin
    pisar el trozo siguiente de la misma ronda. -> cuántos cortes cambiaron."""
    ap = (stats or {}).get("appear") or {}
    n = 0
    by_g: dict = {}
    for c in clips:
        by_g.setdefault(c.group, []).append(c)
    for g, cs in by_g.items():
        ts = sorted(ap.get(g) or [])
        if not ts:
            continue
        cs.sort(key=lambda c: c.vod_start)
        for i, c in enumerate(cs):
            mine = [t for t in ts if c.vod_start - most <= t <= c.vod_end + most]
            if not mine:
                continue
            lo = cs[i - 1].vod_end if i > 0 else -1e9
            hi = cs[i + 1].vod_start if i + 1 < len(cs) else 1e18
            s2 = max(lo, c.vod_start - most, min(c.vod_start, mine[0] - pre))
            e2 = min(hi, c.vod_end + most, max(c.vod_end, mine[-1] + post))
            if s2 < c.vod_start - 0.05 or e2 > c.vod_end + 0.05:
                c.vod_start, c.vod_end = max(0.0, s2), e2
                n += 1
    return n


def best_shift(events: list, kills: list, lo: float = -45.0, hi: float = 15.0, tol: float = 0.7):
    """Con los momentos en que entra alguna línea tuya en el killfeed (events) y las horas de tus kills
    según los datos (kills): el desplazamiento de la partida que mejor los casa. Tu línea entra ~0,3 s
    antes de la hora de Riot. -> (desplazamiento, kills que casan) o (None, 0)."""
    if not events or not kills:
        return None, 0
    best, best_n = None, 0
    cands = sorted({round(e + 0.3 - tv, 2) for e in events for tv in kills})
    for d in cands:
        if not (lo <= d <= hi):
            continue
        n = sum(1 for tv in kills if any(abs(e - (tv + d - 0.3)) <= tol for e in events))
        if n > best_n or (n == best_n and best is not None and abs(d) < abs(best)):
            best, best_n = d, n
    return best, best_n


def search_shift(vod: str, clips: list, match_id: str, should_stop=None, lo: float = -45.0,
                 hi: float = 15.0, fps: int = 5, need_frac: float = 0.6):
    """Partida muy mal sincronizada (12/12, Haven: los datos ponían tus 3 kills cuando en el directo ya
    estabas muerto): se buscan TUS líneas en el killfeed hasta `lo` s antes y `hi` s después de lo que
    dicen los datos y se devuelve cuánto hay que mover la partida (None si no casa con claridad)."""
    kills = []
    m = None
    for c in clips:
        if c.match.match_id != match_id or c.base is None:
            continue
        m = c.match
        for k in m.kills:
            if k.round == c.round.index and m.is_mine(k):
                tv = core.kill_vod_time(m, c.base, k.t_match)
                if all(abs(tv - x) > 0.01 for x in kills):
                    kills.append(tv)
    kills.sort()
    if len(kills) < 2:
        return None
    # ventanas de vídeo a mirar (las kills de una misma ronda, juntas)
    wins = []
    for tv in kills:
        a, b = tv + lo - 1.0, tv + hi + 1.0
        if wins and a <= wins[-1][1]:
            wins[-1][1] = max(wins[-1][1], b)
        else:
            wins.append([a, b])
    info = core.probe_vod(vod)
    H = int(info.get("height") or 1080)
    events = []
    gap = max(1, int(round(0.4 * fps)))
    for a, b in wins:
        if should_stop and should_stop():
            raise RuntimeError("Cancelado.")
        a = max(0.0, a)
        seq = grab_seq(vod, a, b - a, fps)
        for i in range(gap, len(seq) - 1):
            got = find_new_lines(seq[i - gap], seq[i], H, 3, ())
            if not got:
                continue
            # que siga ahí en el fotograma siguiente (no un destello)
            nxt = find_new_lines(seq[i - gap], seq[i + 1], H, 3, ())
            if len(nxt) < len(got):
                continue
            t = a + i / fps
            if not events or t - events[-1] > 0.8:
                events.append(t)
    d, n = best_shift(events, kills, lo, hi)
    import math
    need = max(2 if need_frac <= 0.6 else 3, math.ceil(len(kills) * need_frac))   # al menos 2 (3) y el 60 % (70 %)
    if d is None or n < need or abs(d) < 1.0:
        return None
    return d


def badly_synced(stats: dict | None) -> list:
    """Partidas en las que casi no aparecen tus líneas donde dicen los datos: la sincronización pudo
    quedarse en el «eco» del cartel o del marcador (~6,75 s de diferencia)."""
    out = []
    for mid, (tot, ok) in ((stats or {}).get("per_match") or {}).items():
        if tot >= 2 and ok * 2 < tot:
            out.append(mid)
    return out


def prepare(vod: str, clips, cam, folder: str, progress=None, should_stop=None,
            log_path: str | None = None) -> list[dict]:
    """
    Para el vídeo montado con esos clips: las líneas del killfeed de TUS kills, recortadas del directo,
    con su posición y su momento en la vertical. [{png, x, y, w, h, start, end}] (tiempos del vídeo).
    """
    os.makedirs(folder, exist_ok=True)
    info = core.probe_vod(vod)
    W, H = int(info.get("width") or 1920), int(info.get("height") or 1080)
    # dónde cae cada clip en el vídeo montado y hasta dónde dura su ronda
    spans, t = [], 0.0
    gend = {}
    for c in clips:
        d = c.vod_end - c.vod_start
        spans.append((c, t))
        gend[c.group] = t + d
        t += d
    # tus kills, en orden, con su momento en el VOD y en el vídeo
    by_group: dict = {}
    victim_of: dict = {}             # (grupo, segundo) -> (puuid, agente) de a quién mataste
    enemy_agents: dict = {}          # grupo -> agentes del equipo rival
    seen = set()
    for c, t0 in spans:
        if c.base is None:
            continue
        m, r = c.match, c.round
        for k in m.kills:
            if k.round != r.index or not m.is_mine(k):
                continue
            tv = core.kill_vod_time(m, c.base, k.t_match)
            key = (c.group, k.t_match, k.victim)     # con la ulti puedes matar a dos en el mismo instante
            if key in seen or not (c.vod_start <= tv <= c.vod_end):
                continue
            seen.add(key)
            # dos kills en el mismo instante (una bala de Operator que atraviesa a dos): cada una con su
            # segundo propio, para no confundir a quién mató cada línea (02/12: Yoru y Jett)
            while (c.group, round(tv, 3)) in victim_of:
                tv += 0.002
            by_group.setdefault(c.group, []).append((tv, t0 + (tv - c.vod_start)))
            ags = getattr(m, "agents", None) or {}
            victim_of[(c.group, round(tv, 3))] = (k.victim, ags.get(k.victim, ""), weapon_key(m, k))
            enemy_agents[c.group] = [ags[p] for p in m.enemies if p in ags]
    # kills tuyas de esas rondas que no caen dentro de ningún corte (no pueden salir)
    fuera = []
    rounds_done = set()
    for c, _t0 in spans:
        if c.base is None or c.group in rounds_done:
            continue
        rounds_done.add(c.group)
        m, r = c.match, c.round
        for k in m.kills:
            if k.round == r.index and m.is_mine(k) and (c.group, k.t_match, k.victim) not in seen:
                fuera.append(f"{core.fmt_ts(core.kill_vod_time(m, c.base, k.t_match))}  ronda {r.index + 1}: "
                             f"esta kill cae fuera del corte (no sale en el vídeo)")
    # rondas del vídeo en las que no se encontró ninguna kill tuya (para el registro)
    sin = []
    for c, _t0 in spans:
        if c.group in by_group or c.group in sin:
            continue
        sin.append(c.group)
    pre_log = []
    for g in sin:
        c = next(c for c, _ in spans if c.group == g)
        why = "la partida no está sincronizada" if c.base is None else "no hay kills tuyas dentro del corte"
        pre_log.append(f"{core.fmt_ts(c.vod_start)}  ronda {c.round.index + 1}: sin línea ({why})")
    # justo debajo de la cámara y de los subtítulos (que van en su borde de abajo), pegadas a la derecha
    y_top = core.cam_bottom_y(cam, W, H) + 95 if cam else 700
    out, log = [], list(pre_log) + fuera
    drift: dict = {}                 # partida -> [cuánto después de la kill de los datos entra su línea]
    placed_n: dict = {}              # (partida, ronda) -> líneas puestas
    total = sum(len(v) for v in by_group.values())
    missing = []                     # [(segundo del VOD, ronda, foto)]
    pics = os.path.join(os.path.dirname(log_path), "killfeed sin línea") if log_path else None

    def photo(seq_, t0_, tv_, rnd):
        """Foto del killfeed de una kill sin línea (para revisarla o mandarla)."""
        if not pics or not seq_:
            return None
        try:
            from PIL import Image
            i = max(0, min(len(seq_) - 1, int(round((tv_ + 0.6 - t0_) * SEQ_FPS))))
            os.makedirs(pics, exist_ok=True)
            p = os.path.join(pics, f"{core.fmt_ts(tv_).replace(':', '-')} ronda {rnd}.png")
            Image.fromarray(seq_[i]).save(p)
            return p
        except Exception:
            return None
    cases = os.path.join(pics, "casos") if pics else None

    def save_case(seq_, t0_, cl_, g_, known_, after_=None):
        """Cada línea que no sale se guarda como caso de prueba (los fotogramas del killfeed y lo que
        decían los datos): tools/kf_casos.py los vuelve a pasar para que un fallo no se repita."""
        if not cases:
            return
        try:
            import json
            import numpy as np
            os.makedirs(cases, exist_ok=True)
            name = f"{g_[0][:8]}_r{g_[1] + 1}_{int(cl_[0][0])}"
            extra = {f"known{j}": kn[0] for j, kn in enumerate(known_)}
            np.savez_compressed(os.path.join(cases, name + ".npz"), seq=np.stack(seq_), **extra)
            info = {"t0": t0_, "H": H, "fps": SEQ_FPS, "group": list(g_), "cl": [list(x) for x in cl_],
                    "victims": [list(victim_of.get((g_, round(tv_, 3))) or ("", "", "")) for tv_, _ in cl_],
                    "enemies": enemy_agents.get(g_) or [], "known_n": len(known_),
                    "known": [[int(kn[1]), int(kn[2])] for kn in known_], "after": after_}
            with open(os.path.join(cases, name + ".json"), "w", encoding="utf-8") as f:
                json.dump(info, f, ensure_ascii=False, indent=1)
        except Exception:
            pass
    appears: dict = {}               # (partida, ronda) -> [segundo del VOD en que entra cada línea tuya]
    groups = list(by_group.items())
    for gi, (g, ks) in enumerate(groups):
        if should_stop and should_stop():
            raise RuntimeError("Cancelado.")
        if progress:
            progress(gi / max(1, len(groups)), f"Killfeed: ronda {gi + 1} de {len(groups)}…")
        ks.sort()
        # kills muy seguidas: sus líneas entran casi juntas, se buscan de una vez
        clusters, cur = [], []
        for kv in ks:
            if cur and kv[0] - cur[-1][0] > 0.7:
                clusters.append(cur)
                cur = []
            cur.append(kv)
        if cur:
            clusters.append(cur)
        slot = 0
        known = []                      # tus líneas de esta ronda ya colocadas
        placed = []                     # (fotograma, caja, a quién) de esas líneas
        last_in = None                  # cuándo entró la última de ellas
        for cl in clusters:
            # se mira el directo 10 veces por segundo alrededor de la(s) kill(s): la línea sale en el
            # instante exacto en que entra en el killfeed (no en la hora de Riot, que puede ir desfasada)
            # desde 2,5 s antes: según el directo la línea sale hasta ~2 s ANTES de la hora de Riot
            t0 = cl[0][0] - 2.5
            seq = grab_seq(vod, t0, (cl[-1][0] + 1.0) - t0, SEQ_FPS)
            if len(seq) < 4:
                log.append(f"{core.fmt_ts(cl[0][0])}  ronda {g[1] + 1}: no se pudo leer el vídeo")
                missing += [(tv_, g[1] + 1, None) for tv_, _ in cl]
                continue
            # si a este enemigo ya lo mataste en la ronda (Clove que se revive, Sage…), su línea anterior se
            # parece a la nueva (mismo nombre): no se usa para descartar
            vics = {(victim_of.get((g, round(tv_, 3))) or ("", ""))[0] for tv_, _ in cl}
            known_c = [k for k, pl in zip(known, placed) if not (pl[2] and pl[2] in vics)]
            found, src = locate(seq, t0, cl, H, known_c, SEQ_FPS, last_in)
            found, src = _check_victims(found, src, seq, t0, cl, H, known_c, last_in, g,
                                        victim_of, enemy_agents.get(g) or [], placed, log)
            got = {round(x[0][0], 3) for x in found}
            for tv_, _ in cl:
                if round(tv_, 3) not in got and len(found) < len(cl):
                    missing.append((tv_, g[1] + 1, photo(seq, t0, tv_, g[1] + 1)))
            if len(found) < len(cl):
                save_case(seq, t0, cl, g, known_c, last_in)
            if not found:
                log.append(f"{core.fmt_ts(cl[0][0])}  ronda {g[1] + 1}: NO se ve tu línea en el killfeed "
                           f"({len(cl)} kill(s))")
                continue
            for (tv, tout), box, appear, src in found:
                drift.setdefault(g[0], []).append(appear - tv)
                appears.setdefault(g, []).append(appear)
                placed_n[g] = placed_n.get(g, 0) + 1
                known.append((src, box[1], box[3]))
                placed.append((src, box, (victim_of.get((g, round(tv, 3))) or ("", ""))[0]))
                last_in = appear if last_in is None else max(last_in, appear)
                png = os.path.join(folder, f"kf_{len(out):03d}.png")
                ww, hh = save_rgba(src, box, png)
                # nunca más ancha que algo menos de media pantalla: así no tapa la mira del centro
                sc = min(OUT_LINE_H / max(1, hh), OUT_MAX_W / max(1, ww))
                w2 = int(round(ww * sc / 2)) * 2
                h2 = int(round(hh * sc / 2)) * 2
                start = max(0.0, tout + (appear - tv) - 0.03)
                out.append({"png": png, "w": w2, "h": h2, "x": 1080 - w2,
                            "y": int(y_top + slot * (OUT_LINE_H + GAP)),
                            "start": start, "end": gend[g]})
                who = (victim_of.get((g, round(tv, 3))) or ("", ""))[1]
                log.append(f"{core.fmt_ts(tv)}  ronda {g[1] + 1}: línea {slot + 1}"
                           f"{f' ({who})' if who else ''}, entra a {core.fmt_ts(appear)}")
                slot += 1
    global LAST_STATS
    per_match: dict = {}
    for g_, v_ in by_group.items():
        pm = per_match.setdefault(g_[0], [0, 0])
        pm[0] += len(v_)
    for g_, n_ in placed_n.items():
        per_match.setdefault(g_[0], [0, 0])[1] += n_
    LAST_STATS = {"total": total, "ok": len(out), "missing": missing, "pics": pics if missing else None,
                  "drift": drift, "per_match": per_match, "appear": appears}
    for p in [os.path.join(folder, "registro_killfeed.txt")] + ([log_path] if log_path else []):
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write("Killfeed de la vertical: una línea por cada kill tuya (segundo del VOD)\n")
                f.write(f"Resumen: {len(out)} de {total} kills con su línea"
                        + (f" · faltan {len(missing)} (fotos en «killfeed sin línea»)" if missing else "") + "\n\n")
                f.write("\n".join(log) + "\n")
        except OSError:
            pass
    return out
