"""Popularidade pelo Wikidata: número de artigos da Wikipédia sobre a obra.

Usada nas fontes sem campo de destaque (Rijksmuseum, National Gallery of Art).
Uma obra famosa tem artigo em dezenas de línguas; o artista famoso pesa menos.
"""
from __future__ import annotations

import logging
import math
import re

from .http import ClienteHTTP, ErroHTTP
from .modelo import Obra

log = logging.getLogger("acervo.popularidade")
API = "https://www.wikidata.org/w/api.php"

# Gênero (P136) e "retrata" (P180) do Wikidata viram tags em inglês, que as
# categorias e o filtro de conteúdo já entendem.
TAGS_WIKIDATA = {
    "Q191163": "landscape", "Q158607": "seascape", "Q170571": "still life",
    "Q1935974": "cityscape", "Q16875712": "cityscape", "Q1640824": "flowers",
    "Q2864737": "religious art", "Q134307": "portrait", "Q1047337": "genre art",
    "Q742333": "history painting", "Q3374376": "mythological painting",
    "Q40446": "nude", "Q10791": "nudity", "Q198": "war", "Q178561": "battle",
    "Q4": "death", "Q48422": "corpse", "Q7873": "blood", "Q36963": "hunting",
    "Q124490": "violence", "Q4991371": "soldier", "Q11417": "shipwreck",
    "Q8441": "man", "Q467": "woman", "Q7569": "child",
    "Q8502": "mountain", "Q4022": "river", "Q23397": "lake", "Q4421": "forest",
    "Q165": "sea", "Q40080": "beach", "Q44782": "port", "Q11446": "ship",
    "Q515": "city", "Q12280": "bridge", "Q506": "flower", "Q1364": "fruit",
}


def qid(texto: str | None) -> str:
    m = re.search(r"(Q\d+)", texto or "")
    return m.group(1) if m else ""


def contar_sitelinks(http: ClienteHTTP, qids: list[str],
                     tags: dict[str, list[str]] | None = None) -> dict[str, int]:
    """Conta artigos da Wikipédia por Q-id. Se `tags` for um dict, preenche com
    as tags de gênero/assunto de cada Q-id."""
    qids = sorted({q for q in qids if q})
    total: dict[str, int] = {}
    props = "sitelinks|claims" if tags is not None else "sitelinks"
    for i in range(0, len(qids), 50):
        lote = qids[i:i + 50]
        try:
            resp = http.json(API, params={"action": "wbgetentities", "ids": "|".join(lote),
                                          "props": props, "format": "json"})
        except ErroHTTP as e:
            log.warning("Wikidata indisponível (%s); seguindo sem popularidade", e)
            break
        for q, ent in ((resp or {}).get("entities") or {}).items():
            links = ent.get("sitelinks") or {}
            total[q] = sum(1 for k in links if k.endswith("wiki") and k != "commonswiki")
            if tags is not None:
                achadas = []
                for prop in ("P136", "P180"):
                    for c in (ent.get("claims") or {}).get(prop) or []:
                        valor = (((c.get("mainsnak") or {}).get("datavalue") or {})
                                 .get("value") or {})
                        t = TAGS_WIKIDATA.get(valor.get("id", "") if isinstance(valor, dict) else "")
                        if t and t not in achadas:
                            achadas.append(t)
                tags[q] = achadas
    return total


def aplicar(http: ClienteHTTP, obras: list[Obra], peso_artista: float = 0.4) -> None:
    """Preenche obra.popularidade (0..1) a partir do Wikidata da obra e do artista."""
    tags: dict[str, list[str]] = {}
    contagem = contar_sitelinks(http, [o.wikidata for o in obras], tags)
    contagem.update(contar_sitelinks(http, [o.wikidata_artista for o in obras]))
    escala = math.log1p(40)
    for o in obras:
        da_obra = math.log1p(contagem.get(o.wikidata, 0)) / escala
        do_artista = math.log1p(contagem.get(o.wikidata_artista, 0)) / math.log1p(120)
        o.popularidade = round(min(1.0, max(da_obra, peso_artista * do_artista)), 3)
        o.destaque = o.destaque or contagem.get(o.wikidata, 0) >= 10
        for t in tags.get(o.wikidata, []):
            if t not in o.tags:
                o.tags.append(t)
