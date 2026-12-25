"""Cifra de segredos guardados no banco interno (ex.: senhas das fontes de dados).

AES-256-GCM com nonce aleatório e *associated data* (AAD) que amarra o texto cifrado ao registro
dono dele: copiar a senha cifrada de uma fonte para outra (ou de outra organização) não funciona.

Formato: ``v1:<key_id>:<base64url(nonce || ciphertext+tag)>``. O `key_id` permite rotacionar a
chave: novas cifras usam a chave ativa; as antigas continuam legíveis enquanto a chave anterior
estiver configurada.
"""

import base64
import binascii
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings

_VERSION = "v1"
_NONCE_BYTES = 12


class CryptoConfigError(RuntimeError):
    pass


class DecryptionError(Exception):
    pass


def _decode_key(raw: str) -> bytes:
    try:
        key = base64.urlsafe_b64decode(raw.encode())
    except (binascii.Error, ValueError) as exc:
        raise CryptoConfigError("RELATAI_ENCRYPTION_KEY não é base64 válido") from exc
    if len(key) != 32:
        raise CryptoConfigError("RELATAI_ENCRYPTION_KEY precisa ter 32 bytes (base64)")
    return key


class SecretBox:
    def __init__(self, keys: dict[str, bytes], active_key_id: str) -> None:
        if active_key_id not in keys:
            raise CryptoConfigError("chave ativa não encontrada")
        self._keys = {kid: AESGCM(key) for kid, key in keys.items()}
        self._active = active_key_id

    @classmethod
    def from_settings(cls, settings: Settings) -> "SecretBox":
        if settings.encryption_key is None:
            raise CryptoConfigError("RELATAI_ENCRYPTION_KEY não configurada (veja .env.example)")
        key = _decode_key(settings.encryption_key.get_secret_value())
        return cls({settings.encryption_key_id: key}, settings.encryption_key_id)

    def encrypt(self, plaintext: str, *, context: str) -> str:
        nonce = os.urandom(_NONCE_BYTES)
        sealed = self._keys[self._active].encrypt(nonce, plaintext.encode(), context.encode())
        payload = base64.urlsafe_b64encode(nonce + sealed).decode()
        return f"{_VERSION}:{self._active}:{payload}"

    def decrypt(self, token: str, *, context: str) -> str:
        try:
            version, key_id, payload = token.split(":", 2)
            if version != _VERSION or key_id not in self._keys:
                raise DecryptionError("formato ou chave desconhecidos")
            blob = base64.urlsafe_b64decode(payload.encode())
            nonce, sealed = blob[:_NONCE_BYTES], blob[_NONCE_BYTES:]
            return self._keys[key_id].decrypt(nonce, sealed, context.encode()).decode()
        except (ValueError, binascii.Error, InvalidTag) as exc:
            raise DecryptionError("não foi possível decifrar o segredo") from exc
