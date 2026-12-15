"""Local photo previews for the calculator's foot terminal."""

import ctypes
import fcntl
import functools
import io
import os
import struct
import sys
import tempfile
import termios

from PIL import Image

THUMB_ROWS = 8


class Originals:
    """One anonymous, disk-backed file for this chat. Closed on exit or exec."""
    def __init__(self, directory=None):
        self.directory = directory or os.path.expanduser('~')
        self.file = None

    def save(self, jpeg):
        try:
            if self.file is None:
                # /tmp is RAM on the Pi. The home filesystem is on the SD card.
                self.file = tempfile.TemporaryFile(dir=self.directory)
            offset = self.file.seek(0, os.SEEK_END)
            if self.file.write(jpeg) != len(jpeg):
                return None
            self.file.flush()
            return offset, len(jpeg)
        except (OSError, ValueError, MemoryError):
            return None

    def open_zoom(self, location):
        if location is None or self.file is None:
            return None
        try:
            offset, length = location
            self.file.seek(offset)
            jpeg = self.file.read(length)
            if len(jpeg) != length:
                return None
            with io.BytesIO(jpeg) as source:
                image = Image.open(source)
                image.load()
                return Zoom(image if image.mode == 'RGB' else image.convert('RGB'))
        except (OSError, ValueError, MemoryError, Image.DecompressionBombError):
            return None

    def close(self):
        if self.file is not None:
            self.file.close()
            self.file = None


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


def display_palette(image):
    """Estimate the palette cheaply, then diffuse colour errors at display size."""
    sample = image.resize((48, 36), Image.Resampling.NEAREST)
    palette = sample.quantize(112, method=Image.Quantize.MEDIANCUT)
    # A thin black stroke on white paper can fall between every sample.
    # Reserve neutral shades including pure black and white for fine text.
    palette.putpalette(palette.getpalette() + [v for v in range(0, 256, 17) for _ in range(3)])
    return image.quantize(palette=palette, dither=Image.Dither.FLOYDSTEINBERG)


def sixel(image):
    """Each character encodes a column of six dots in one palette colour."""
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
            # Each colour starts at x=0. Compress long blank prefixes when
            # a band contains many colours confined to small regions.
            dots = plane.strip(b'?')
            offset = plane.find(dots)
            if offset > 4:
                data.extend(f'!{offset}?'.encode())
            else:
                data.extend(b'?' * offset)
            data.extend(dots)
    data.extend(b'\033\\')
    return bytes(data)


def _emit(data, row, left):
    # Restore the cursor expected by curses after out-of-band graphics.
    out = sys.stdout.buffer
    out.write(f'\0337\033[{row+1};{left+1}H'.encode() + data + b'\0338')
    out.flush()


class Zoom:
    """Pan in original coordinates, scaling just the visible crop."""
    def __init__(self, image):
        self.image = image
        self.x, self.y = image.width // 2, image.height // 2
        self.level = self.maximum = 1

    def start(self, cell, columns, rows):
        fit_w = min(256, cell[0] * columns)
        fit_h = min(192, rows * cell[1] // 6 * 6)
        self.maximum = 2
        while self.maximum < 8 and (fit_w * self.maximum < self.image.width or
                                    fit_h * self.maximum < self.image.height):
            self.maximum *= 2
        self.level = 2

    def bounds(self, cell, columns, rows, dx=0, dy=0):
        scale = self.maximum // self.level
        w = min(self.image.width, columns * cell[0] * scale)
        h = min(self.image.height, rows * cell[1] // 6 * 6 * scale)
        left = min(max(0, self.x - w//2 + dx * w//2), self.image.width - w)
        top = min(max(0, self.y - h//2 + dy * h//2), self.image.height - h)
        self.x, self.y = left + w//2, top + h//2
        return left, top, left + w, top + h

    def draw(self, box):
        with self.image.crop(box) as region:
            scale = self.maximum // self.level
            if scale > 1:
                region.thumbnail((region.width // scale, region.height // scale),
                                 Image.Resampling.BILINEAR)
            _emit(sixel(display_palette(region)), 1, 0)

    def close(self):
        self.image.close()
        # glibc otherwise holds ~12 MiB of freed JPEG buffers on the Zero 2.
        if sys.platform == 'linux':
            try:
                ctypes.CDLL(None).malloc_trim(0)
            except (AttributeError, OSError):
                pass


class Photo:
    def __init__(self, first_row, image, location=None):
        self.first_row = first_row
        self.image = image
        self.location = location

    @functools.lru_cache(maxsize=4)
    def fitted(self, cell, columns, rows):
        """Fit the full field of view and keep one palette across scrolls."""
        cw, ch = cell
        image = self.image.copy()
        image.thumbnail((max(1, columns * cw), max(1, rows * ch // 6 * 6)))
        return display_palette(image)

    @functools.lru_cache(maxsize=6)
    def render(self, cell, columns, rows, skip, visible):
        """Clip in pixels before encoding so scrolling can't overwrite text."""
        image = self.fitted(cell, columns, rows)
        ch = cell[1]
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
                width = self.fitted(cell, columns, rows).width
                remaining = max(0, columns * cell[0] - width)
                left = remaining // (cell[0] * (2 if center else 1))
                _emit(data, row, left)
        except (OSError, ValueError, MemoryError):
            pass  # Keep the chat usable if graphics are unavailable.
