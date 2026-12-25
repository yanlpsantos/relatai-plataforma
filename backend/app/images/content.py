"""Conferência do conteúdo de uma imagem enviada: é mesmo PNG ou JPEG, e de que tamanho.

Não confia na extensão nem no Content-Type: lê a assinatura e o cabeçalho do arquivo. SVG e
outros formatos ficam de fora (SVG pode carregar script).
"""

import struct
from dataclasses import dataclass

MAX_BYTES = 2 * 1024 * 1024
MAX_SIDE = 8000  # pixels

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_END = b"IEND\xaeB`\x82"
# Marcadores SOF do JPEG que trazem altura e largura (menos DHT, JPG e DAC).
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


class NotAnImageError(ValueError):
    pass


@dataclass(frozen=True)
class ImageInfo:
    content_type: str
    width: int
    height: int


def _png(data: bytes) -> ImageInfo:
    if len(data) < 33 or data[12:16] != b"IHDR" or not data.rstrip(b"\x00").endswith(_PNG_END):
        raise NotAnImageError("O arquivo PNG está incompleto ou corrompido.")
    width, height = struct.unpack(">II", data[16:24])
    return ImageInfo("image/png", width, height)


def _jpeg(data: bytes) -> ImageInfo:
    if not data.rstrip(b"\x00").endswith(b"\xff\xd9"):
        raise NotAnImageError("O arquivo JPEG está incompleto ou corrompido.")
    index = 2
    while index + 4 <= len(data):
        if data[index] != 0xFF:
            raise NotAnImageError("O arquivo JPEG está corrompido.")
        marker = data[index + 1]
        if marker == 0xFF:  # preenchimento
            index += 1
            continue
        if marker in {0xD8, 0x01} or 0xD0 <= marker <= 0xD7:  # sem tamanho
            index += 2
            continue
        (length,) = struct.unpack(">H", data[index + 2 : index + 4])
        if length < 2:
            raise NotAnImageError("O arquivo JPEG está corrompido.")
        if marker in _SOF:
            if index + 9 > len(data):
                break
            height, width = struct.unpack(">HH", data[index + 5 : index + 9])
            return ImageInfo("image/jpeg", width, height)
        index += 2 + length
    raise NotAnImageError("Não foi possível ler o tamanho da imagem JPEG.")


def inspect(data: bytes) -> ImageInfo:
    """Tipo e tamanho em pixels; `NotAnImageError` (com a mensagem para a pessoa) se não servir."""
    if not data:
        raise NotAnImageError("O arquivo está vazio.")
    if len(data) > MAX_BYTES:
        raise NotAnImageError("A imagem pode ter no máximo 2 MB.")
    if data.startswith(_PNG_SIGNATURE):
        info = _png(data)
    elif data.startswith(b"\xff\xd8\xff"):
        info = _jpeg(data)
    else:
        raise NotAnImageError("Envie uma imagem PNG ou JPEG.")
    if not (0 < info.width <= MAX_SIDE and 0 < info.height <= MAX_SIDE):
        raise NotAnImageError(f"A imagem pode ter no máximo {MAX_SIDE} pixels de lado.")
    return info
