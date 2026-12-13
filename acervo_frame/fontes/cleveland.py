"""Cleveland Museum of Art — Open Access API (CC0).

Documentação: https://openaccess-api.clevelandart.org/
"""
from __future__ import annotations

from typing import Iterator

from nucleo.http import ErroHTTP
from nucleo.modelo import Obra
from fontes import Contexto

NOME = "cleveland"
MUSEU = "Cleveland Museum of Art"
API = "https://openaccess-api.clevelandart.org/api/artworks/"
POR_PAGINA = 100


def listar_destaques(ctx: Contexto) -> Iterator[Obra]:
    cfg = ctx.cfg
    tipos = cfg.get("tipos", ["Painting"])
    so_destaques = cfg.get("so_destaques", True)
    entregues = 0
    for tipo in tipos:
        # 1ª passada: só destaques; 2ª (se so_destaques=false): o resto
        passadas = [True] if so_destaques else [True, False]
        for destaque in passadas:
            skip = 0
            while True:
                params = {"cc0": 1, "has_image": 1, "type": tipo, "limit": POR_PAGINA,
                          "skip": skip}
                if destaque:
                    params["highlight"] = 1
                try:
                    resp = ctx.http.json(API, params=params)
                except ErroHTTP as e:
                    ctx.log.error("[Cleveland] tipo %s (skip %d): %s", tipo, skip, e)
                    break
                dados = (resp or {}).get("data") or []
                for d in dados:
                    if not destaque and _eh_destaque(d):
                        continue   # já entregue na 1ª passada
                    obra = _converter(d)
                    if obra is None:
                        continue
                    r = obra.proporcao_estimada()
                    if r is not None and r < ctx.proporcao_min:
                        continue
                    if obra.largura and obra.largura < ctx.largura_min:
                        continue
                    yield obra
                    entregues += 1
                    if entregues >= ctx.limite:
                        return
                total = ((resp or {}).get("info") or {}).get("total") or 0
                skip += POR_PAGINA
                if not dados or skip >= total:
                    break


def _eh_destaque(d: dict) -> bool:
    return bool(d.get("is_highlight") or d.get("highlight"))


def _melhor_imagem(imagens: dict) -> tuple[list[str], int | None, int | None]:
    """Prefere 'print' (JPEG grande); 'full' costuma ser TIFF enorme."""
    urls, w, h = [], None, None
    for chave in ("print",):   # "web" tem ~1200 px: pequena demais para 4K
        im = imagens.get(chave) or {}
        url = im.get("url")
        if not url:
            continue
        if not urls:
            w = _int(im.get("width"))
            h = _int(im.get("height"))
        urls.append(url)
    return urls, w, h


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _converter(d: dict) -> Obra | None:
    if (d.get("share_license_status") or "").upper() != "CC0":
        return None
    urls, w, h = _melhor_imagem(d.get("images") or {})
    if not urls:
        return None
    criadores = d.get("creators") or []
    artista = ""
    if criadores:
        desc = criadores[0].get("description") or ""
        artista = desc.split("(")[0].strip()
    cultura = d.get("culture") or []
    if isinstance(cultura, str):
        cultura = [cultura]
    tags = []
    for campo in ("subjects", "subject", "tags"):
        v = d.get(campo)
        if isinstance(v, list):
            tags += [str(x) for x in v]
    return Obra(
        fonte=NOME, museu=MUSEU, id=str(d.get("id")),
        titulo=(d.get("title") or "").strip(),
        artista=artista,
        ano=d.get("creation_date") or "",
        url_imagem=urls, largura=w, altura=h,
        licenca="CC0 1.0",
        link=d.get("url") or "",
        tags=tags,
        estilos=[x for x in [d.get("technique") or ""] if x],
        classificacao=d.get("type") or "",
        departamento=d.get("department") or "",
        origem=", ".join(cultura),
        destaque=_eh_destaque(d),
        popularidade=1.0 if _eh_destaque(d) else 0.3,
    )
