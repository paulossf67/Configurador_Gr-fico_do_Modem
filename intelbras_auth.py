"""Embaralhamento de usuário/senha usado pela interface web dos roteadores Intelbras
(portado do JavaScript da própria página de login)."""
import secrets

_T = [35, 19, 32, 48, 14, 31, 51, 11, 50, 39, 8, 47, 45, 29, 42, 30, 38, 44, 46, 23, 25,
      12, 9, 41, 43, 7, 40, 49, 26, 18, 36, 33, 24, 34, 27, 22, 28, 20, 10, 37, 16, 13,
      35, 19, 32, 48, 14, 31, 51, 11, 50, 39, 41, 43, 7, 40, 49, 26, 18, 36, 33, 24, 34, 27]


def _rand8():
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    return "".join(secrets.choice(chars) for _ in range(8))


def encode(text, salt=None):
    if len(text) < 8:
        s = salt or _rand8()
        left = right = s[:4]
        m1, m2 = "$", "&"  # no JS original a soma vira NaN neste caso
    else:
        left, right = text[:4], text[4:8]
        u = sum(ord(ch) for ch in text[:4])
        d = sum(ord(ch) for ch in text[4:8])
        m1 = "#" if u / 4 < 79 else "$"
        m2 = "%" if d / 4 < 79 else "&"
    h = left + m1 + text + m2 + right
    out, r = [], 0
    for ch in h:
        out.append(str((ord(ch) << 1) ^ _T[r]) + "%")
        if r >= len(_T) - 1:
            r = 0
        r += 1
    return "".join(out)


def decode(text):
    """Desfaz o embaralhamento (a interface usa isto para exibir a senha do Wi-Fi)."""
    parts = text.split("%")
    # Um código válido é uma sequência de números terminada em "%", com no
    # mínimo 10 números (4 do prefixo + 1 marcador + texto + 1 marcador + 4
    # do sufixo). Sem essa checagem, um texto curto qualquer retornava ""
    # em silêncio, sem validar nada.
    if len(parts) < 11 or parts[-1] != "" or not all(
            p and p.isdigit() for p in parts[:-1]):
        raise ValueError("Código Intelbras inválido.")
    out, r = [], 5
    for n in range(5, len(parts) - 6):
        part = parts[n]
        if not part or not part.isdigit():
            raise ValueError("Código Intelbras inválido.")
        a = (int(part) ^ _T[r]) >> 1
        out.append(chr(a))
        if r >= len(_T) - 1:
            r = 0
        r += 1
    return "".join(out)
