"""纯 Python Ed25519（RFC 8032）—— 零依赖，用于给策略包签名

为什么不用 HMAC：HMAC 的密钥必须放在代码里，使用者把密钥抠出来就能伪造签名。
非对称签名只有公钥随包分发，私钥永远在分发者手上，伪造在数学上不可行。

安全声明：本实现为可读性优先的简化版，不是常数时间实现，存在理论上的侧信道
风险。它防的是「修改配置内容」，不是防「侧信道攻击」。适合策略完整性校验，
不适合保护高价值长期密钥。
"""

import hashlib

P = 2 ** 255 - 19
L = 2 ** 252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
I = pow(2, (P - 1) // 4, P)

B_Y = 4 * pow(5, P - 2, P) % P


def _recover_x(y, sign):
    if y >= P:
        raise ValueError("y out of range")
    x2 = (y * y - 1) * pow(D * y * y + 1, P - 2, P)
    if x2 == 0:
        if sign:
            raise ValueError("invalid point")
        return 0
    x = pow(x2, (P + 3) // 8, P)
    if (x * x - x2) % P != 0:
        x = x * I % P
    if (x * x - x2) % P != 0:
        raise ValueError("invalid point")
    if (x & 1) != sign:
        x = P - x
    return x


B_X = _recover_x(B_Y, 0)
B = (B_X, B_Y)


def _add(p1, p2):
    x1, y1 = p1
    x2, y2 = p2
    t = D * x1 * x2 * y1 * y2 % P
    x3 = (x1 * y2 + x2 * y1) * pow(1 + t, P - 2, P) % P
    y3 = (y1 * y2 + x1 * x2) * pow(1 - t, P - 2, P) % P
    return (x3, y3)


def _mul(point, scalar):
    result = (0, 1)
    addend = point
    while scalar:
        if scalar & 1:
            result = _add(result, addend)
        addend = _add(addend, addend)
        scalar >>= 1
    return result


def _encode(point):
    x, y = point
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _decode(data):
    if len(data) != 32:
        raise ValueError("point must be 32 bytes")
    n = int.from_bytes(data, "little")
    y = n & ((1 << 255) - 1)
    sign = n >> 255
    x = _recover_x(y, sign)
    return (x, y)


def _hash_int(msg):
    return int.from_bytes(hashlib.sha512(msg).digest(), "little")


def public_key(seed: bytes) -> bytes:
    """32 字节私钥种子 -> 32 字节公钥"""
    if len(seed) != 32:
        raise ValueError("seed must be 32 bytes")
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= (1 << 254)
    return _encode(_mul(B, a))


def sign(seed: bytes, msg: bytes) -> bytes:
    """返回 64 字节签名"""
    if len(seed) != 32:
        raise ValueError("seed must be 32 bytes")
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= (1 << 254)
    prefix = h[32:]
    r = _hash_int(prefix + msg) % L
    r_enc = _encode(_mul(B, r))
    pk = _encode(_mul(B, a))
    k = _hash_int(r_enc + pk + msg) % L
    s = (r + k * a) % L
    return r_enc + s.to_bytes(32, "little")


def verify(pk: bytes, msg: bytes, sig: bytes) -> bool:
    """验签，任何结构异常一律返回 False（不抛异常，避免调用方漏判）"""
    try:
        if len(pk) != 32 or len(sig) != 64:
            return False
        r_point = _decode(sig[:32])
        s = int.from_bytes(sig[32:], "little")
        if s >= L:
            return False
        a_point = _decode(pk)
        k = _hash_int(sig[:32] + pk + msg) % L
        return _mul(B, s) == _add(r_point, _mul(a_point, k))
    except (ValueError, OverflowError):
        return False
