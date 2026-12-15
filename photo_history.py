"""Local photo previews for the calculator's foot terminal."""

import fcntl
import functools
import io
import os
import struct
import sys
import termios

from PIL import Image

THUMB_ROWS = 8


def cell_size():
    """Only send SIXEL graphics to the deck's graphical terminal."""
    if os.environ.get('TERM') not in ('foot', 'foot-extra') or not sys.stdout.isatty():
        return None
    try:
        size = fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, bytes(8))
        rows, cols, width, height = struct.unpack('HHHH', size)
        if rows and cols and width >= cols and height >= rows:
            return width // cols, height // rows
    except (OSError, ValueError):
        pass
    return None


def preview(jpeg):
    """Use the JPEG decoder's scaled output. Never retain the source here."""
    try:
        with Image.open(io.BytesIO(jpeg)) as image:
            image.draft('RGB', (256, 192))
            image.thumbnail((256, 192))
            return image.convert('RGB')
    except (OSError, ValueError, MemoryError, Image.DecompressionBombError):
        return None


def sixel(image):
    """Each character encodes a column of six dots in one palette colour."""
    image = image.quantize(24, method=Image.Quantize.FASTOCTREE)
    palette = image.getpalette()
    width, height = image.size
    pixels = image.tobytes()
    data = bytearray(f'\033P0;1;0q"1;1;{width};{height}'.encode())
    for color in sorted(set(pixels)):
        r, g, b = (round(c * 100 / 255) for c in palette[color*3:color*3+3])
        data.extend(f'#{color};2;{r};{g};{b}'.encode())
    for y in range(0, height, 6):
        if y:
            data.extend(b'-')
        planes = {}
        for i, color in enumerate(pixels[y*width:(y+6)*width]):
            if color not in planes:
                planes[color] = bytearray(b'?' * width)
            planes[color][i % width] += 1 << (i // width)
        for color, plane in planes.items():
            data.extend(f'$#{color}'.encode())
            data.extend(plane.rstrip(b'?'))
    data.extend(b'\033\\')
    return bytes(data)


class Photo:
    def __init__(self, first_row, image):
        self.first_row = first_row
        self.image = image

    @functools.lru_cache(maxsize=6)
    def render(self, cell, columns, rows, skip, visible):
        """Clip in pixels before encoding so scrolling can't overwrite text."""
        cw, ch = cell
        image = self.image.copy()
        image.thumbnail((columns * cw, rows * ch // 6 * 6))
        top = skip * ch
        height = min(image.height - top, visible * ch)
        # foot places complete six-pixel bands. Stay inside the reserved rows.
        height -= height % 6
        if height <= 0:
            return b''
        return sixel(image.crop((0, top, image.width, top + height)))

    def draw(self, cell, columns, row, rows=THUMB_ROWS, skip=0, visible=THUMB_ROWS, center=False):
        try:
            data = self.render(cell, columns, rows, skip, visible)
            if data:
                # Restore the cursor expected by curses after out-of-band graphics.
                out = sys.stdout.buffer
                left = max(0, (columns - self.image.width // cell[0]) // 2) if center else 0
                out.write(f'\0337\033[{row+1};{left+1}H'.encode() + data + b'\0338')
                out.flush()
        except (OSError, ValueError, MemoryError):
            pass  # Keep the chat usable if graphics are unavailable.
