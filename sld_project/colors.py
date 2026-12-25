"""
Contrasto fra colori (WCAG 1.4.3) e varianti leggibili ricavate da un colore.

Qui non c'è nessun colore del sito: stanno tutti in Impostazioni Studio.
"""
import colorsys
import re

# Minimo per il testo normale, livello AA
MIN_CONTRAST = 4.5

_HEX = re.compile(r'#[0-9a-f]{6}', re.IGNORECASE)


def is_hex_color(value):
    """True per la forma #rrggbb, l'unica accettata in Impostazioni Studio."""
    return bool(_HEX.fullmatch(value or ''))


def _channels(color):
    if not is_hex_color(color):
        raise ValueError(f'Colore non in formato #rrggbb: {color!r}')
    return [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]


def _luminance(color):
    red, green, blue = (
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
        for c in _channels(color)
    )
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first, second):
    """Rapporto di contrasto fra due colori, da 1 a 21."""
    dark, light = sorted((_luminance(first), _luminance(second)))
    return (light + 0.05) / (dark + 0.05)


def is_readable(text, backgrounds):
    return all(contrast(text, background) >= MIN_CONTRAST for background in backgrounds)


def _lighter_shades(color):
    """Lo stesso colore, tinta e saturazione comprese, via via più chiaro."""
    hue, lightness, saturation = colorsys.rgb_to_hls(*_channels(color))
    for step in range(int(lightness * 100) + 1, 101):
        channels = colorsys.hls_to_rgb(hue, step / 100, saturation)
        yield '#' + ''.join(f'{round(c * 255):02x}' for c in channels)


def lighten_for_dark(color, backgrounds):
    """Schiarisce il colore quanto basta per leggerlo su tutti gli sfondi scuri."""
    try:
        if is_readable(color, backgrounds):
            return color
        for shade in _lighter_shades(color):
            if is_readable(shade, backgrounds):
                return shade
    except ValueError:
        return color
    return shade


def lighten_while_readable(color, background):
    """La sfumatura più chiara del colore che si legge ancora sullo sfondo chiaro."""
    muted = color
    try:
        for shade in _lighter_shades(color):
            if not is_readable(shade, [background]):
                break
            muted = shade
    except ValueError:
        pass
    return muted
