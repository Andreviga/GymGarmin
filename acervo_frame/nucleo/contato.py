"""Folha de contato para revisão: miniatura do original com o corte marcado."""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

COLUNAS = 5
LARG = 360
ALT_IMG = 240
ALT_TXT = 46
MARGEM = 12
POR_PAGINA = 60


def _fonte(tam: int):
    for nome in ("arial.ttf", "segoeui.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(nome, tam)
        except OSError:
            continue
    return ImageFont.load_default()


def _encurtar(d: ImageDraw.ImageDraw, texto: str, fonte, largura: int) -> str:
    if d.textlength(texto, font=fonte) <= largura:
        return texto
    while texto and d.textlength(texto + "…", font=fonte) > largura:
        texto = texto[:-1]
    return texto + "…"


def gerar(itens: list[dict], pasta_miniaturas: Path, destino: Path) -> list[Path]:
    """itens: linhas do catálogo. Grava contact_sheet.jpg (ou _01, _02… se muitas)."""
    for antigo in destino.parent.glob("contact_sheet*.jpg"):
        antigo.unlink()
    if not itens:
        return []
    f1, f2 = _fonte(15), _fonte(13)
    paginas = math.ceil(len(itens) / POR_PAGINA)
    saidas = []
    for p in range(paginas):
        lote = itens[p * POR_PAGINA:(p + 1) * POR_PAGINA]
        linhas = math.ceil(len(lote) / COLUNAS)
        W = COLUNAS * (LARG + MARGEM) + MARGEM
        H = linhas * (ALT_IMG + ALT_TXT + MARGEM) + MARGEM
        folha = Image.new("RGB", (W, H), (28, 28, 28))
        d = ImageDraw.Draw(folha)
        for i, item in enumerate(lote):
            x = MARGEM + (i % COLUNAS) * (LARG + MARGEM)
            y = MARGEM + (i // COLUNAS) * (ALT_IMG + ALT_TXT + MARGEM)
            mini_arq = pasta_miniaturas / (item["chave"].replace(":", "_") + ".jpg")
            if mini_arq.exists():
                with Image.open(mini_arq) as m:
                    m = m.convert("RGB")
                    m.thumbnail((LARG, ALT_IMG))
                    folha.paste(m, (x + (LARG - m.width) // 2, y + (ALT_IMG - m.height) // 2))
            else:
                d.rectangle((x, y, x + LARG, y + ALT_IMG), outline=(90, 90, 90))
            n = p * POR_PAGINA + i + 1
            t1 = _encurtar(d, f"{n}. {item['titulo']}", f1, LARG)
            t2 = _encurtar(d, f"{item['artista']} · {item['categoria']} · {item['museu']}", f2, LARG)
            d.text((x, y + ALT_IMG + 4), t1, fill=(235, 235, 235), font=f1)
            d.text((x, y + ALT_IMG + 24), t2, fill=(160, 160, 160), font=f2)
        nome = "contact_sheet.jpg" if paginas == 1 else f"contact_sheet_{p + 1:02d}.jpg"
        arq = destino.parent / nome
        folha.save(arq, "JPEG", quality=85)
        saidas.append(arq)
    return saidas
