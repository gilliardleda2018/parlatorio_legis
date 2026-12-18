# SPDX-License-Identifier: AGPL-3.0-only
"""Ed25519 (RFC 8032) só com a biblioteca padrão: o LEGIS não depende de pacotes de fora.

Usado para conferir os pedidos assinados pelo Controle Aggilli (server/ecossistema.py). `assinar` existe para os
testes, que precisam produzir pedidos válidos sem instalar nada. Não é tempo constante: verificar uma assinatura
pública não tem segredo a vazar; assinar aqui só serve a testes.
"""
import hashlib

P = 2 ** 255 - 19
L = 2 ** 252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
_RAIZ_M1 = pow(2, (P - 1) // 4, P)


def _sha512(m: bytes) -> int:
    return int.from_bytes(hashlib.sha512(m).digest(), "little")


def _somar(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    aa = (y1 - x1) * (y2 - x2) % P
    bb = (y1 + x1) * (y2 + x2) % P
    cc = 2 * t1 * t2 * D % P
    dd = 2 * z1 * z2 % P
    e, f, g, h = bb - aa, dd - cc, dd + cc, bb + aa
    return e * f % P, g * h % P, f * g % P, e * h % P


def _vezes(s: int, ponto):
    q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            q = _somar(q, ponto)
        ponto = _somar(ponto, ponto)
        s >>= 1
    return q


def _iguais(a, b) -> bool:
    return (a[0] * b[2] - b[0] * a[2]) % P == 0 and (a[1] * b[2] - b[1] * a[2]) % P == 0


def _x(y: int, sinal: int):
    if y >= P:
        return None
    x2 = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    if x2 == 0:
        return None if sinal else 0
    x = pow(x2, (P + 3) // 8, P)
    if (x * x - x2) % P:
        x = x * _RAIZ_M1 % P
    if (x * x - x2) % P:
        return None
    if (x & 1) != sinal:
        x = P - x
    return x


_GY = 4 * pow(5, P - 2, P) % P
_G = (_x(_GY, 0), _GY, 1, _x(_GY, 0) * _GY % P)


def _comprimir(ponto) -> bytes:
    zi = pow(ponto[2], P - 2, P)
    x, y = ponto[0] * zi % P, ponto[1] * zi % P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _descomprimir(s: bytes):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sinal, y = y >> 255, y & ((1 << 255) - 1)
    x = _x(y, sinal)
    return None if x is None else (x, y, 1, x * y % P)


def _segredo(semente: bytes) -> tuple[int, bytes]:
    h = hashlib.sha512(semente).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def chave_publica(semente: bytes) -> bytes:
    if len(semente) != 32:
        raise ValueError("A chave privada Ed25519 tem 32 bytes.")
    return _comprimir(_vezes(_segredo(semente)[0], _G))


def assinar(semente: bytes, mensagem: bytes) -> bytes:
    a, prefixo = _segredo(semente)
    publica = _comprimir(_vezes(a, _G))
    r = _sha512(prefixo + mensagem) % L
    rs = _comprimir(_vezes(r, _G))
    h = _sha512(rs + publica + mensagem) % L
    return rs + int.to_bytes((r + h * a) % L, 32, "little")


def verificar(publica: bytes, mensagem: bytes, assinatura: bytes) -> bool:
    """True só se `assinatura` (64 bytes) de `mensagem` confere com a chave `publica` (32 bytes)."""
    if len(publica) != 32 or len(assinatura) != 64:
        return False
    a = _descomprimir(publica)
    r = _descomprimir(assinatura[:32])
    if a is None or r is None:
        return False
    s = int.from_bytes(assinatura[32:], "little")
    if s >= L:
        return False
    h = _sha512(assinatura[:32] + publica + mensagem) % L
    return _iguais(_vezes(s, _G), _somar(r, _vezes(h, a)))
