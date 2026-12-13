"""National Gallery of Art (Washington) — dataset aberto no GitHub + IIIF.

Dataset: https://github.com/NationalGalleryOfArt/opendata (CC0, atualizado ~diariamente)
Imagens: https://api.nga.gov/iiif/{uuid}  (openaccess=1 → domínio público/CC0)
Sem campo de destaque: o ranking usa a popularidade no Wikidata (coluna wikidataid).
"""
from __future__ import annotations

import csv
import sys
from typing import Iterator

from nucleo import popularidade
from nucleo.modelo import Obra
from fontes import Contexto

NOME = "nga"
MUSEU = "National Gallery of Art, Washington"
BASE = "https://raw.githubusercontent.com/NationalGalleryOfArt/opendata/main/data/"

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def listar_destaques(ctx: Contexto) -> Iterator[Obra]:
    cfg = ctx.cfg
    pasta = ctx.http.pasta_cache.parent / "dados" / "nga"
    validade = float(cfg.get("atualizar_dados_dias", 30))
    arq_obj = ctx.http.arquivo(BASE + "objects.csv", pasta / "objects.csv", validade)
    arq_img = ctx.http.arquivo(BASE + "published_images.csv", pasta / "published_images.csv",
                               validade)
    classificacoes = {c.lower() for c in cfg.get("classificacoes", ["Painting"])}
    largura_pedida = int(cfg.get("largura_download", 4000))

    imagens: dict[str, dict] = {}
    with arq_img.open(encoding="utf-8", newline="") as f:
        for l in csv.DictReader(f):
            if l.get("viewtype") != "primary" or l.get("openaccess") != "1":
                continue
            try:
                w, h = int(l["width"]), int(l["height"])
            except (TypeError, ValueError):
                continue
            if w < ctx.largura_min or w / max(h, 1) < ctx.proporcao_min:
                continue
            imagens[l["depictstmsobjectid"]] = {"iiif": l["iiifurl"], "w": w, "h": h}

    obras: list[Obra] = []
    with arq_obj.open(encoding="utf-8", newline="") as f:
        for l in csv.DictReader(f):
            img = imagens.get(l.get("objectid", ""))
            if not img or (l.get("classification") or "").lower() not in classificacoes:
                continue
            w, h = img["w"], img["h"]
            pedida = min(w, largura_pedida)
            obras.append(Obra(
                fonte=NOME, museu=MUSEU, id=l["objectid"],
                titulo=(l.get("title") or "").strip(),
                artista=(l.get("attribution") or "").strip(),
                ano=l.get("displaydate") or "",
                url_imagem=[f"{img['iiif']}/full/{pedida},/0/default.jpg"],
                largura=w, altura=h,
                licenca="CC0 (Open Access, National Gallery of Art)",
                link=f"https://www.nga.gov/collection/art-object-page.{l['objectid']}.html",
                tags=[x for x in (l.get("subclassification"), l.get("visualbrowserclassification"))
                      if x],
                classificacao=l.get("classification") or "",
                departamento=l.get("departmentabbr") or "",
                origem="",
                wikidata=popularidade.qid(l.get("wikidataid")),
            ))
    ctx.log.info("[NGA] %d pinturas horizontais em domínio público com imagem grande", len(obras))
    popularidade.aplicar(ctx.http, obras)
    obras.sort(key=lambda o: o.popularidade, reverse=True)
    yield from obras[:ctx.limite]
