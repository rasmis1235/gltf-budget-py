"""Pure-Python header readers for PNG, JPEG, WebP, and KTX2 image dimensions."""

from __future__ import annotations

import struct
from dataclasses import dataclass

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
KTX2_MAGIC = b"\xabKTX 20\xbb\r\n\x1a\n"


@dataclass(frozen=True)
class ImageInfo:
    """Decoded image dimension and format metadata."""

    width: int
    height: int
    format: str

    @property
    def is_power_of_two(self) -> bool:
        return self.width > 0 and self.height > 0 and (self.width & (self.width - 1)) == 0 and (self.height & (self.height - 1)) == 0

    @property
    def estimated_gpu_bytes(self) -> int:
        bpp = 1 if self.format == "ktx2" else 4
        return round(self.width * self.height * bpp * 4 / 3)


def png_size(data: bytes) -> ImageInfo | None:
    if len(data) < 24 or not data.startswith(PNG_MAGIC):
        return None
    width, height = struct.unpack(">II", data[16:24])
    return ImageInfo(width=width, height=height, format="png")


def jpeg_size(data: bytes) -> ImageInfo | None:
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    n = len(data)
    while i + 3 < n:
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        while marker == 0xFF and i + 2 < n:
            i += 1
            marker = data[i + 1]
        if marker == 0x01 or 0xD0 <= marker <= 0xD9:
            i += 2
            continue
        is_sof = 0xC0 <= marker <= 0xCF and marker not in {0xC4, 0xC8, 0xCC}
        if is_sof:
            if i + 9 > n:
                return None
            height, width = struct.unpack(">HH", data[i + 5 : i + 9])
            return ImageInfo(width=width, height=height, format="jpeg")
        seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
        if seg_len < 2:
            return None
        i += 2 + seg_len
    return None


def webp_size(data: bytes) -> ImageInfo | None:
    if len(data) < 30 or not data.startswith(b"RIFF") or data[8:12] != b"WEBP":
        return None
    fourcc = data[12:16]
    if fourcc == b"VP8 ":
        width = struct.unpack("<H", data[26:28])[0] & 0x3FFF
        height = struct.unpack("<H", data[28:30])[0] & 0x3FFF
        return ImageInfo(width=width, height=height, format="webp")
    if fourcc == b"VP8L":
        if data[20] != 0x2F:
            return None
        b0, b1, b2, b3 = data[21:25]
        width = 1 + (((b1 & 0x3F) << 8) | b0)
        height = 1 + (((b3 & 0x0F) << 10) | (b2 << 2) | ((b1 & 0xC0) >> 6))
        return ImageInfo(width=width, height=height, format="webp")
    if fourcc == b"VP8X":
        width = 1 + int.from_bytes(data[24:27], "little")
        height = 1 + int.from_bytes(data[27:30], "little")
        return ImageInfo(width=width, height=height, format="webp")
    return None


def ktx2_size(data: bytes) -> ImageInfo | None:
    if len(data) < 28 or not data.startswith(KTX2_MAGIC):
        return None
    width, height = struct.unpack("<II", data[20:28])
    return ImageInfo(width=width, height=max(1, height), format="ktx2")


def inspect_image_bytes(data: bytes) -> ImageInfo | None:
    """Detect PNG/JPEG/WebP/KTX2 dimensions without third-party dependencies."""
    return png_size(data) or jpeg_size(data) or webp_size(data) or ktx2_size(data)
