"""Reads one PDF and prints JSON. Runs in its own process, so a bad file cannot harm the app.

Usage: python -I -B pdfworker.py FILE MAX_PAGES MAX_CHARACTERS [plain]
       dome-copilot --pdf-worker FILE MAX_PAGES MAX_CHARACTERS [plain]   (a frozen app)
It imports nothing from this package and gets no settings, keys or proxy address.

Text that a reader cannot see is left out, because a paper can use it to give a model orders. With
`plain` the pages are not drawn, so only the checks that need no drawing are made.
"""

import ctypes
import json
import sys
import time
from collections.abc import Sequence

try:
    import resource
except ImportError:  # Windows has no resource limits. See limit().
    resource = None  # type: ignore[assignment]

MEMORY = 512 * 1024 * 1024
CPU_SECONDS = 45
# Drawing stops after this long. The pages that are left are read without it.
DRAW_SECONDS = 20
DRAW_SCALE = 1.5
MAX_PIXELS = 3_000_000
# Points. Print that a person is meant to read is larger.
SMALLEST = 2.0
# Differences of grey, out of 255, below which nothing can be seen.
FAINT = 16
DARK = 160
SCAN_SHARE = 0.6
MAX_HIDDEN = 4_000
INVISIBLE_MODES = (3, 7)


def limit() -> None:
    """Limits memory, CPU time, files and open handles where the system offers it.

    Linux must accept every limit, or the worker stops before it reads anything. macOS refuses
    some of them, such as the address space, so a limit it refuses is left out there. Windows has
    no resource module: there the parent's wall clock and its cap on the output are the only
    limits, and the paper is already at most 20 MB. A job object could add a memory limit on
    Windows later.
    """
    if resource is None:
        return
    for kind, value in (
        (resource.RLIMIT_AS, MEMORY),
        (resource.RLIMIT_CPU, CPU_SECONDS),
        (resource.RLIMIT_FSIZE, 0),
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_NOFILE, 32),
    ):
        _set(kind, value)


def _set(kind: int, value: int) -> None:
    try:
        resource.setrlimit(kind, (value, value))
    except (ValueError, OSError):
        if sys.platform.startswith("linux"):
            raise


def read(path: str, max_pages: int, max_characters: int, draw: bool) -> dict:
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    if resource is not None:
        _set(resource.RLIMIT_NPROC, 0)
    with open(path, "rb") as handle:
        data = handle.read()
    if b"%PDF-" not in data[:1024]:
        return {"error": "not_pdf"}
    try:
        document = pdfium.PdfDocument(data)
        pages = len(document)
    except pdfium.PdfiumError:
        code = raw.FPDF_GetLastError()
        encrypted = code in (raw.FPDF_ERR_PASSWORD, raw.FPDF_ERR_SECURITY)
        return {"error": "encrypted" if encrypted else "malformed"}
    if pages == 0:
        return {"error": "malformed"}
    if pages > max_pages:
        return {"error": "too_long"}
    texts: list[str] = []
    notes: dict = {"hidden": [], "scans": 0, "unchecked": 0}
    total = 0
    started = time.monotonic()
    for index in range(pages):
        page = document[index]
        text = page.get_textpage()
        # Ask for the length first, so one page cannot fill the memory.
        count = max(0, text.count_chars())
        total += count
        if total > max_characters:
            return {"error": "too_long"}
        draw_now = draw and time.monotonic() - started < DRAW_SECONDS
        sheet = Sheet(raw, page, text, count, draw_now)
        dropped = sheet.hidden()
        notes["scans"] += sheet.is_scan
        notes["unchecked"] += not sheet.drawn
        if dropped:
            texts.append(sheet.without(dropped))
            words = sheet.only(dropped)
            notes["hidden"].append([index + 1, len("".join(words.split())), words[:MAX_HIDDEN]])
        else:
            texts.append(text.get_text_bounded() or "")
        text.close()
        page.close()
    return {"pages": texts, **notes}


class Sheet:
    """One page: its characters, what it looks like, and which words cannot be seen."""

    def __init__(self, raw, page, text, count: int, draw: bool) -> None:
        self._raw, self._page, self._text, self._count = raw, page, text, count
        self._objects: dict[int, tuple[bool, int | None]] = {}
        self.is_scan = False
        self.drawn = False
        self._pixels: memoryview | None = None
        if draw and count:
            self._draw()

    def _draw(self) -> None:
        width, height = self._page.get_size()
        if width <= 0 or height <= 0:
            return
        scale = min(DRAW_SCALE, (MAX_PIXELS / (width * height)) ** 0.5)
        try:
            bitmap = self._page.render(scale=scale, grayscale=True, may_draw_forms=False)
        except Exception:
            return
        self._bitmap = bitmap
        self._pixels = memoryview(bitmap.buffer).cast("B")
        self._width, self._height = bitmap.width, bitmap.height
        self._stride, self._step = bitmap.stride, bitmap.n_channels
        self.drawn = True

    def _char(self, index: int) -> str:
        return chr(self._raw.FPDFText_GetUnicode(self._text, index) or 0)

    def _object(self, index: int) -> int:
        pointer = self._raw.FPDFText_GetTextObject(self._text, index)
        address = ctypes.cast(pointer, ctypes.c_void_p).value or 0
        if address and address not in self._objects:
            raw = self._raw
            mode = raw.FPDFTextObj_GetTextRenderMode(pointer)
            r, g, b, a = (ctypes.c_uint() for _ in range(4))
            known = raw.FPDFPageObj_GetFillColor(pointer, r, g, b, a)
            grey = (r.value * 299 + g.value * 587 + b.value * 114) // 1000 if known else None
            gone = mode in INVISIBLE_MODES or bool(known and mode in (0, 4) and a.value < 8)
            self._objects[address] = (gone, grey)
        return address

    def _words(self) -> list[tuple[int, int, int]]:
        """(first character, one past the last, text object). Split at spaces and objects."""
        words, start, last = [], None, 0
        for i in range(self._count):
            blank = self._char(i) in "\0 \t\r\n\x0b\x0c\xa0"
            address = 0 if blank else self._object(i)
            if start is not None and (blank or (address and address != last)):
                words.append((start, i, last))
                start = None
            if not blank and start is None:
                start, last = i, address
        if start is not None:
            words.append((start, self._count, last))
        return words

    def _box(self, first: int, end: int) -> tuple[float, float, float, float, float] | None:
        """Left, right, bottom, top and the largest height of the characters."""
        raw, box = self._raw, None
        left, right, bottom, top = (ctypes.c_double() for _ in range(4))
        loose = raw.FS_RECTF()
        tall = 0.0
        for i in range(first, end):
            if not raw.FPDFText_GetCharBox(self._text, i, left, right, bottom, top):
                continue
            if raw.FPDFText_GetLooseCharBox(self._text, i, loose):
                tall = max(tall, min(abs(loose.top - loose.bottom), abs(loose.right - loose.left)))
                tall = max(tall, abs(top.value - bottom.value), abs(right.value - left.value))
            new = (left.value, right.value, bottom.value, top.value)
            box = (
                new
                if box is None
                else (
                    min(box[0], new[0]),
                    max(box[1], new[1]),
                    min(box[2], new[2]),
                    max(box[3], new[3]),
                )
            )
        return (*box, tall) if box else None

    def _device(self, x: float, y: float) -> tuple[int, int]:
        dx, dy = ctypes.c_int(), ctypes.c_int()
        self._raw.FPDF_PageToDevice(self._page, 0, 0, self._width, self._height, 0, x, y, dx, dy)
        return dx.value, dy.value

    def _look(self, box: tuple[float, ...]) -> tuple[bool, int, int] | None:
        """(inside the page, spread of grey, middle grey) where the word is drawn."""
        x1, y1 = self._device(box[0], box[2])
        x2, y2 = self._device(box[1], box[3])
        x1, x2 = sorted((x1, x2))
        y1, y2 = sorted((y1, y2))
        x1, x2 = max(0, x1 - 1), min(self._width, x2 + 2)
        y1, y2 = max(0, y1 - 1), min(self._height, y2 + 2)
        if x1 >= x2 or y1 >= y2:
            return False, 0, 0
        values = bytearray()
        for row in range(y1, y2):
            at = row * self._stride
            values += self._pixels[at + x1 * self._step : at + x2 * self._step : self._step]
        ordered = sorted(values)
        return True, ordered[-1] - ordered[0], ordered[len(ordered) // 2]

    def hidden(self) -> list[tuple[int, int]]:
        left, bottom, right, top = self._page.get_bbox()
        words = self._words()
        invisible = letters = 0
        found: list[tuple[int, int]] = []
        unseen: list[tuple[int, int]] = []
        for first, end, address in words:
            # A comma alone is small and faint, and says nothing.
            if not any(self._char(i).isalnum() for i in range(first, end)):
                continue
            gone, grey = self._objects.get(address, (False, None))
            letters += end - first
            if gone:
                invisible += end - first
                unseen.append((first, end))
                continue
            box = self._box(first, end)
            if box is None:
                continue
            outside = box[1] < left or box[0] > right or box[3] < bottom or box[2] > top
            if outside or 0 < box[4] < SMALLEST:
                found.append((first, end))
                continue
            if not self.drawn:
                continue
            look = self._look(box)
            if look is None or not look[0]:
                continue
            _, spread, middle = look
            # White print needs a dark ground. Over a light one it is seen by nobody, whatever else
            # is in the box.
            white = grey is not None and grey > 255 - FAINT and middle > DARK
            if spread < FAINT or white:
                found.append((first, end))
        if unseen:
            # A scan has its words under the picture. Then they are all like that.
            self.is_scan = invisible >= SCAN_SHARE * letters and self._has_picture()
            if not self.is_scan:
                found += unseen
        return sorted(found)

    def _has_picture(self) -> bool:
        width, height = self._page.get_size()
        area = 0.0
        for item in self._page.get_objects(filter=[self._raw.FPDF_PAGEOBJ_IMAGE], max_depth=3):
            try:
                left, bottom, right, top = item.get_bounds()
            except Exception:  # noqa: S112
                continue
            area = max(area, (right - left) * (top - bottom))
        return area >= SCAN_SHARE * width * height

    def without(self, dropped: list[tuple[int, int]]) -> str:
        skip = {i for first, end in dropped for i in range(first, end)}
        return "".join(self._char(i) for i in range(self._count) if i not in skip)

    def only(self, dropped: list[tuple[int, int]]) -> str:
        return " ".join("".join(self._char(i) for i in range(a, b)) for a, b in dropped)


def main(argv: Sequence[str] | None = None) -> int:
    """FILE MAX_PAGES MAX_CHARACTERS [plain]. Any fault is a JSON error, never a traceback."""
    args = list(sys.argv[1:] if argv is None else argv)
    limit()
    try:
        result = read(args[0], int(args[1]), int(args[2]), "plain" not in args[3:])
    except MemoryError:
        result = {"error": "too_long"}
    except Exception:
        result = {"error": "malformed"}
    sys.stdout.write(json.dumps(result))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
