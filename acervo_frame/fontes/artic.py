"""Art Institute of Chicago — API pública + IIIF (CC0 para obras em domínio público).

Documentação: https://api.artic.edu/docs/
"""
from __future__ import annotations

from typing import Iterator

from nucleo.http import ErroHTTP
from nucleo.modelo import Obra
from fontes import Contexto

NOME = "artic"
MUSEU = "Art Institute of Chicago"
API = "https://api.artic.edu/api/v1/artworks/search"
IIIF = "https://www.artic.edu/iiif/2/{image_id}/full/{largura},/0/default.jpg"
CAMPOS = ("id,title,artist_title,artist_display,date_display,image_id,thumbnail,is_boosted,"
          "is_public_domain,classification_title,style_titles,subject_titles,term_titles,"
          "department_title,place_of_origin")
CABECALHOS = {"AIC-User-Agent": "acervo-frame (colecao pessoal, uso nao comercial)"}


def listar_destaques(ctx: Contexto) -> Iterator[Obra]:
    cfg = ctx.cfg
    consultas = cfg.get("consultas", ["painting"])
    tamanhos = [t for t in cfg.get("tamanhos", [3000, 1686, 843]) if t >= ctx.largura_min]
    so_destaques = cfg.get("so_destaques", True)
    classificacoes = [c.lower() for c in cfg.get("classificacoes", [])]
    vistos: set[int] = set()
    entregues = 0

    for q in consultas:
        for pagina in range(1, int(cfg.get("max_paginas", 10)) + 1):
            params = {"q": q, "query[term][is_public_domain]": "true", "fields": CAMPOS,
                      "limit": 100, "page": pagina}
            try:
                resp = ctx.http.json(API, params=params, headers=CABECALHOS)
            except ErroHTTP as e:
                ctx.log.error("[AIC] busca '%s' página %d: %s", q, pagina, e)
                break
            dados = (resp or {}).get("data") or []
            if not dados:
                break
            for d in dados:
                if d.get("id") in vistos:
                    continue
                vistos.add(d.get("id"))
                obra = _converter(d, tamanhos)
                if obra is None:
                    continue
                if so_destaques and not obra.destaque:
                    continue
                if classificacoes and not any(c in obra.classificacao.lower()
                                              for c in classificacoes):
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
            pag = (resp or {}).get("pagination") or {}
            if pagina >= int(pag.get("total_pages") or pagina):
                break


def _converter(d: dict, tamanhos: list[int]) -> Obra | None:
    image_id = d.get("image_id")
    if not image_id or not d.get("is_public_domain", True):
        return None
    thumb = d.get("thumbnail") or {}
    w, h = thumb.get("width"), thumb.get("height")
    urls = []
    for t in tamanhos:
        t_real = min(t, w) if w else t
        url = IIIF.format(image_id=image_id, largura=t_real)
        if url not in urls:
            urls.append(url)
    tags = [*(d.get("subject_titles") or []), *(d.get("term_titles") or [])]
    return Obra(
        fonte=NOME, museu=MUSEU, id=str(d["id"]),
        titulo=(d.get("title") or "").strip(),
        artista=(d.get("artist_title") or "").strip() or
                (d.get("artist_display") or "").split("\n")[0].strip(),
        ano=d.get("date_display") or "",
        url_imagem=urls, largura=w, altura=h,
        licenca="CC0 1.0 (domínio público)",
        link=f"https://www.artic.edu/artworks/{d['id']}",
        tags=tags, estilos=d.get("style_titles") or [],
        classificacao=d.get("classification_title") or "",
        departamento=d.get("department_title") or "",
        origem=d.get("place_of_origin") or "",
        destaque=bool(d.get("is_boosted")),
        popularidade=1.0 if d.get("is_boosted") else 0.3,
        headers_imagem=dict(CABECALHOS),
    )
