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
_D2 = 2 * D % P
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

_ID_EXT = (0, 1, 1, 0)


def _to_ext(pt):
    x, y = pt
    return (x, y, 1, x * y % P)


def _add_ext(p1, p2):
    """RFC 8032 §5.1.4 扩展扭曲爱德华射影坐标加点（统一公式，全程无模逆）。"""
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = (y1 - x1) * (y2 - x2) % P
    b = (y1 + x1) * (y2 + x2) % P
    c = t1 * _D2 * t2 % P
    d = 2 * z1 * z2 % P
    e = b - a
    f = d - c
    g = d + c
    h = b + a
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def _dbl_ext(p1):
    """RFC 8032 §5.1.4 扩展扭曲爱德华射影坐标倍点（a = -1，全程无模逆）。"""
    x1, y1, z1, _ = p1
    a = x1 * x1 % P
    b = y1 * y1 % P
    c = 2 * z1 * z1 % P
    h = (a + b) % P
    s = (x1 + y1) % P
    e = (h - s * s) % P
    g = (a - b) % P
    f = (c + g) % P
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def _build_base_table():
    tbl = [_to_ext(B)]
    cur = tbl[0]
    for _ in range(255):
        cur = _dbl_ext(cur)
        tbl.append(cur)
    return tuple(tbl)


import threading

_B_LOCK = threading.Lock()
_B_POW2 = None


def _get_base_table():
    global _B_POW2
    if _B_POW2 is None:
        with _B_LOCK:
            if _B_POW2 is None:
                _B_POW2 = _build_base_table()
    return _B_POW2


def _mul_base(scalar):
    """基点标量乘：查懒加载倍点表，仅做点加。"""
    tbl = _get_base_table()
    res = _ID_EXT
    i = 0
    while scalar:
        if scalar & 1:
            res = _add_ext(res, tbl[i])
        scalar >>= 1
        i += 1
    return res


def _mul_ext(pt_ext, scalar):
    """任意点标量乘（扩展射影坐标）。"""
    res = _ID_EXT
    addend = pt_ext
    while scalar:
        if scalar & 1:
            res = _add_ext(res, addend)
        scalar >>= 1
        if scalar:
            addend = _dbl_ext(addend)
    return res


def _encode_ext(pt):
    """射影坐标转字节：仅末尾做 1 次模逆。"""
    x, y, z, _ = pt
    inv_z = pow(z, P - 2, P)
    x = x * inv_z % P
    y = y * inv_z % P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _eq_ext(p1, p2):
    """射影坐标相等判定，无需模逆。"""
    x1, y1, z1, _ = p1
    x2, y2, z2, _ = p2
    return (x1 * z2 - x2 * z1) % P == 0 and (y1 * z2 - y2 * z1) % P == 0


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
    return _encode_ext(_mul_base(a))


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
    r_enc = _encode_ext(_mul_base(r))
    pk = _encode_ext(_mul_base(a))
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
        return _eq_ext(_mul_base(s), _add_ext(_to_ext(r_point), _mul_ext(_to_ext(a_point), k)))
    except (ValueError, OverflowError):
        return False
