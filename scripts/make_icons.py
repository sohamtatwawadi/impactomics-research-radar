"""Generate the PWA icons (pure Python, no dependencies): teal tile with radar rings."""
import math, struct, zlib
from pathlib import Path

def png(size, path):
    bg, ring, dot = (15, 118, 110), (204, 251, 241), (255, 255, 255)
    rows = []
    c = size / 2
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            d = math.hypot(x + .5 - c, y + .5 - c) / size
            col = bg
            if any(abs(d - r) < 0.018 for r in (0.13, 0.25, 0.37)):
                col = ring
            ang = math.atan2(y - c, x - c)
            if d < 0.37 and -0.9 < ang < -0.1 and abs(math.sin(ang + 0.5)) < 1:  # sweep wedge
                col = tuple(int(a * .55 + b * .45) for a, b in zip(col, ring))
            if math.hypot(x - c * 1.32, y - c * 0.62) < size * 0.035 or d < 0.03:
                col = dot
            row += bytes(col)
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + chunk(b"IDAT", raw) + chunk(b"IEND", b""))

out = Path(__file__).resolve().parent.parent / "web" / "icons"
out.mkdir(parents=True, exist_ok=True)
for s in (180, 192, 512):
    png(s, out / f"icon-{s}.png")
print("icons written to", out)
