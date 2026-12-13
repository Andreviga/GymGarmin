"""The Metropolitan Museum of Art — Collection API (Open Access, CC0).

Documentação: https://metmuseum.github.io/
Atenção: o endpoint /search responde HTTP 410 (desativado). Usamos
/objects?departmentIds=X para listar IDs e /objects/{id} para os detalhes.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from typing import Iterator

from nucleo.http import ErroHTTP
from nucleo.modelo import Obra
from fontes import Contexto

NOME = "met"
MUSEU = "The Metropolitan Museum of Art"
API = "https://collectionapi.metmuseum.org/public/collection/v1"
DEPARTAMENTOS = {1: "American Wing", 6: "Asian Art", 11: "European Paintings",
                 21: "Modern and Contemporary Art"}
# classificações aceitas (o depto. de arte asiática tem cerâmica, bronzes etc.)
CLASSIF_PADRAO = ["paintings", "prints", "drawings"]


def listar_destaques(ctx: Contexto) -> Iterator[Obra]:
    cfg = ctx.cfg
    deptos = cfg.get("departamentos", [11, 6, 21, 1])
    so_destaques = cfg.get("so_destaques", True)
    workers = int(cfg.get("workers", 8))
    max_ids = int(cfg.get("max_ids_por_departamento", 0)) or None
    classifs = [c.lower() for c in cfg.get("classificacoes", CLASSIF_PADRAO)]
    entregues = 0

    for n, depto in enumerate(deptos):
        # divide os candidatos entre os departamentos (mistura de continentes/épocas);
        # o que um departamento não preencher passa para os seguintes
        cota_depto = math.ceil((ctx.limite - entregues) / (len(deptos) - n))
        do_depto = 0
        try:
            lista = ctx.http.json(f"{API}/objects", params={"departmentIds": depto})
        except ErroHTTP as e:
            ctx.log.error("[Met] lista do departamento %s: %s", depto, e)
            continue
        ids = (lista or {}).get("objectIDs") or []
        if max_ids:
            ids = ids[:max_ids]
        ctx.log.info("[Met] departamento %s (%s): %d objetos para consultar",
                     depto, DEPARTAMENTOS.get(depto, "?"), len(ids))

        ex = ThreadPoolExecutor(max_workers=workers)
        try:
            for d in ex.map(lambda i: _detalhe(ctx, i), ids):
                if not d:
                    continue
                obra = _avaliar(d, ctx, so_destaques, classifs)
                if obra is None:
                    continue
                yield obra
                entregues += 1
                do_depto += 1
                if entregues >= ctx.limite:
                    return
                if do_depto >= cota_depto:
                    break
        finally:
            # cancela consultas pendentes se já temos o suficiente
            ex.shutdown(wait=True, cancel_futures=True)


def _detalhe(ctx: Contexto, obj_id: int) -> dict | None:
    try:
        return ctx.http.json(f"{API}/objects/{obj_id}", aceitar_404=True)
    except ErroHTTP as e:
        ctx.log.warning("[Met] objeto %s: %s", obj_id, e)
        return None


def proporcao_por_medidas(d: dict) -> float | None:
    """Largura/altura a partir de measurements[].elementMeasurements."""
    medidas = d.get("measurements") or []
    preferidas = sorted(medidas, key=lambda m: 0 if (m.get("elementName") or "").lower()
                        in ("overall", "image", "painting", "sheet") else 1)
    for m in preferidas:
        em = m.get("elementMeasurements") or {}
        w, h = em.get("Width"), em.get("Height")
        if w and h and h > 0:
            return float(w) / float(h)
    return None


def _avaliar(d: dict, ctx: Contexto, so_destaques: bool, classifs: list[str]) -> Obra | None:
    if not d.get("isPublicDomain") or not d.get("primaryImage"):
        return None
    if so_destaques and not d.get("isHighlight"):
        return None
    classif = (d.get("classification") or "").lower()
    if classifs and not any(c in classif for c in classifs):
        return None
    r = proporcao_por_medidas(d)
    if r is not None and r < ctx.proporcao_min:
        return None   # vertical: descartada antes de baixar
    tags = [t.get("term", "") for t in (d.get("tags") or []) if isinstance(t, dict)]
    origem = ", ".join(x for x in (d.get("culture"), d.get("country"), d.get("artistNationality"))
                       if x)
    return Obra(
        fonte=NOME, museu=MUSEU, id=str(d["objectID"]),
        titulo=(d.get("title") or "").strip(),
        artista=(d.get("artistDisplayName") or "").strip(),
        ano=d.get("objectDate") or "",
        url_imagem=[d["primaryImage"]],
        proporcao=r,
        licenca="CC0 1.0 (Open Access)",
        link=d.get("objectURL") or f"https://www.metmuseum.org/art/collection/search/{d['objectID']}",
        tags=tags,
        classificacao=d.get("classification") or d.get("objectName") or "",
        departamento=d.get("department") or "",
        origem=origem,
        destaque=bool(d.get("isHighlight")),
        popularidade=1.0 if d.get("isHighlight") else (0.6 if d.get("isTimelineWork") else 0.3),
    )
