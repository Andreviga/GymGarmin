"""Utilitários de texto: normalização, nomes de arquivo."""
from __future__ import annotations

import re
import unicodedata


_ESPECIAIS = str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "œ": "oe",
                            "Œ": "OE", "ß": "ss", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D",
                            "þ": "th", "Þ": "Th", "ð": "d", "ı": "i",
                            "‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def sem_acentos(texto: str) -> str:
    nfkd = unicodedata.normalize("NFKD", texto.translate(_ESPECIAIS))
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def normalizar(texto: str | None) -> str:
    """Minúsculas, sem acentos e sem pontuação; espaços simples."""
    if not texto:
        return ""
    t = sem_acentos(texto).lower()
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


_ARTIGOS = {"the", "a", "an", "le", "la", "les", "l", "de", "het", "o", "os", "as",
            "el", "il", "der", "die", "das"}


def chave_titulo(titulo: str) -> str:
    palavras = [p for p in normalizar(titulo).split() if p not in _ARTIGOS]
    return " ".join(palavras)


def chave_artista(artista: str) -> str:
    """'Monet, Claude' e 'Claude Monet' viram a mesma chave."""
    a = artista or ""
    a = re.sub(r"\(.*?\)", " ", a)          # remove datas/nacionalidade entre parênteses
    a = a.split("\n")[0]
    if "," in a:
        partes = [p.strip() for p in a.split(",")]
        # "Monet, Claude" -> "Claude Monet"; ignora sufixos tipo "French, 1840-1926"
        if len(partes) >= 2 and partes[1] and not re.search(r"\d", partes[1]):
            a = f"{partes[1]} {partes[0]}"
        else:
            a = partes[0]
    palavras = normalizar(a).split()
    return " ".join(sorted(palavras))


def limpar_nome_arquivo(texto: str, max_len: int = 90) -> str:
    """Só letras ASCII, números, espaço e - _ . (sem acentos, seguro no Windows)."""
    t = sem_acentos(texto or "")
    t = re.sub(r"[\r\n\t]+", " ", t)
    t = re.sub(r"[^A-Za-z0-9 _.\-]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" .-_")
    if len(t) > max_len:
        t = t[:max_len].rsplit(" ", 1)[0].strip(" .-_")
    return t


_RESERVADOS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
               *(f"LPT{i}" for i in range(1, 10))}


def nome_arquivo(artista: str, titulo: str, ano: int | None, reserva: str) -> str:
    a = limpar_nome_arquivo(artista or "Desconhecido", 50) or "Desconhecido"
    t = limpar_nome_arquivo(titulo, 90) or limpar_nome_arquivo(reserva, 40) or "Sem titulo"
    base = f"{a} - {t}"
    if ano:
        base += f" ({ano})"
    if base.upper() in _RESERVADOS:
        base += " _"
    return base + ".jpg"
