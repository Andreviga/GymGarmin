"""SMK – Statens Museum for Kunst (Copenhague) — API aberta, sem chave.

Documentação: https://open.smk.dk/  e  https://api.smk.dk/api/v1/docs
Filtros: public_domain:true, has_image:true, object_names:maleri (pintura).
Imagem: preferimos o IIIF (image_iiif_id) a 'image_native' (TIFFs de >100 MB).
OBS.: não foi possível testar esta fonte a partir do ambiente de desenvolvimento
(a conexão com api.smk.dk caía); os nomes de campos seguem a documentação.
"""
from __future__ import annotations

from typing import Iterator

from nucleo.http import ErroHTTP
from nucleo.modelo import Obra
from fontes import Contexto

NOME = "smk"
MUSEU = "SMK – Statens Museum for Kunst"
API = "https://api.smk.dk/api/v1/art/search/"
POR_PAGINA = 100


def listar_destaques(ctx: Contexto) -> Iterator[Obra]:
    cfg = ctx.cfg
    filtros = "[public_domain:true],[has_image:true],[object_names:maleri]"
    largura = int(cfg.get("largura_download", 4000))
    entregues, offset = 0, 0
    while offset < int(cfg.get("max_registros", 5000)):
        try:
            resp = ctx.http.json(API, params={"keys": "*", "filters": filtros,
                                              "offset": offset, "rows": POR_PAGINA,
                                              "lang": "en"})
        except ErroHTTP as e:
            ctx.log.error("[SMK] %s", e)
            return
        itens = (resp or {}).get("items") or []
        if not itens:
            return
        for d in itens:
            obra = _converter(d, largura)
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
        offset += POR_PAGINA
        if offset >= int((resp or {}).get("found") or 0):
            return


def _primeiro(lista, campo):
    for x in lista or []:
        if isinstance(x, dict) and x.get(campo):
            return str(x[campo])
    return ""


def _converter(d: dict, largura: int) -> Obra | None:
    if not d.get("public_domain") or not d.get("has_image"):
        return None
    w, h = d.get("image_width"), d.get("image_height")
    urls = []
    iiif = d.get("image_iiif_id")
    if iiif:
        pedida = min(int(w), largura) if w else largura
        urls.append(f"{iiif.rstrip('/')}/full/{pedida},/0/default.jpg")
    if d.get("image_native") and not iiif:
        urls.append(d["image_native"])
    if not urls:
        return None
    titulo = _primeiro(d.get("titles"), "title")
    artista = _primeiro(d.get("production"), "creator")
    ano = _primeiro(d.get("production_date"), "period")
    tags = [*(d.get("content_subject") or []), *(d.get("labels") or [])]
    tags = [t if isinstance(t, str) else (t.get("text") or t.get("value") or "") for t in tags]
    return Obra(
        fonte=NOME, museu=MUSEU, id=str(d.get("object_number") or d.get("id")),
        titulo=titulo, artista=artista or "Desconhecido", ano=ano,
        url_imagem=urls, largura=int(w) if w else None, altura=int(h) if h else None,
        licenca="Domínio público (CC0)",
        link=d.get("frontend_url") or "",
        tags=[t for t in tags if t],
        classificacao="painting",
        origem=_primeiro(d.get("production"), "creator_nationality") or "Denmark",
        destaque=bool(d.get("on_display")),
        popularidade=0.6 if d.get("on_display") else 0.3,
    )
