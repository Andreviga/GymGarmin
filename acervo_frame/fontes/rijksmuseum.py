"""Rijksmuseum (Amsterdã) — Data Services: Search API + Linked Art + IIIF (micr.io).

Documentação: https://data.rijksmuseum.nl/docs/
Sem chave. A API antiga com chave foi desativada. Não há campo de destaque: o
ranking usa a popularidade no Wikidata (da obra, quando houver, ou do artista).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Iterator

from nucleo import popularidade
from nucleo.http import ErroHTTP
from nucleo.modelo import Obra
from fontes import Contexto

NOME = "rijksmuseum"
MUSEU = "Rijksmuseum"
BUSCA = "https://data.rijksmuseum.nl/search/collection"
INGLES = "300388277"
HOLANDES = "300388256"
LICENCAS_ABERTAS = ("publicdomain/mark", "publicdomain/zero")


def listar_destaques(ctx: Contexto) -> Iterator[Obra]:
    cfg = ctx.cfg
    max_obj = int(cfg.get("max_objetos", 6000))
    ids: list[str] = []
    url, params = BUSCA, {"type": cfg.get("tipo", "painting"), "imageAvailable": "true"}
    while url and len(ids) < max_obj:
        try:
            pag = ctx.http.json(url, params=params)
        except ErroHTTP as e:
            ctx.log.error("[Rijksmuseum] busca: %s", e)
            break
        ids += [i["id"] for i in (pag or {}).get("orderedItems") or [] if i.get("id")]
        url = ((pag or {}).get("next") or {}).get("id")
        params = None
    ids = ids[:max_obj]
    ctx.log.info("[Rijksmuseum] %d pinturas com imagem para consultar", len(ids))

    obras: list[Obra] = []
    with ThreadPoolExecutor(max_workers=int(cfg.get("workers", 4))) as ex:
        malformados = 0
        for d in ex.map(lambda i: _detalhe(ctx, i), ids):
            try:
                obra = _converter(d) if d else None
            except (AttributeError, TypeError, ValueError, KeyError, IndexError) as e:
                malformados += 1
                ctx.log.debug("[Rijksmuseum] registro ignorado (%s): %s", e, (d or {}).get("id"))
                continue
            if obra is None:
                continue
            r = obra.proporcao_estimada()
            if r is not None and r < ctx.proporcao_min:
                continue
            obras.append(obra)
    if malformados:
        ctx.log.warning("[Rijksmuseum] %d registros com formato inesperado foram ignorados",
                        malformados)
    ctx.log.info("[Rijksmuseum] %d horizontais em domínio público", len(obras))
    popularidade.aplicar(ctx.http, obras)
    obras.sort(key=lambda o: o.popularidade, reverse=True)
    yield from obras[:ctx.limite]


def _detalhe(ctx: Contexto, url: str) -> dict | None:
    try:
        return ctx.http.json(url, params={"_profile": "la-framed"},
                             headers={"Accept": "application/ld+json"}, aceitar_404=True)
    except ErroHTTP as e:
        ctx.log.warning("[Rijksmuseum] %s: %s", url, e)
        return None


def _lista(x) -> list:
    """Linked Art às vezes traz objeto, às vezes lista: normaliza para lista de dicts."""
    if x is None:
        return []
    if isinstance(x, dict):
        return [x]
    if isinstance(x, list):
        return [i for i in x if isinstance(i, dict)]
    return []


def _idioma(n: dict) -> str:
    return " ".join(l.get("id", "") for l in n.get("language") or [])


def _texto(nomes: list[dict]) -> str:
    """Prefere inglês, depois holandês, depois o primeiro."""
    nomes = [n for n in nomes if n.get("content")]
    for lang in (INGLES, HOLANDES):
        for n in nomes:
            if lang in _idioma(n):
                return n["content"].strip()
    return nomes[0]["content"].strip() if nomes else ""


def _notacao(item) -> str:
    if not isinstance(item, dict):
        return ""
    notas = item.get("notation") or []
    if isinstance(notas, (str, dict)):
        notas = [notas]
    textos = []
    for n in notas:
        if isinstance(n, str):
            textos.append(("", n))
        elif isinstance(n, dict) and n.get("@value"):
            textos.append((n.get("@language", ""), n["@value"]))
    for lang, valor in textos:
        if lang == "en":
            return valor
    return textos[0][1] if textos else (item.get("_label") or "")


def _imagem(d: dict) -> tuple[str, str]:
    """(url, licença) da imagem principal, só se for domínio público/CC0."""
    for so in _lista(d.get("subject_of")):
        for dig in _lista(so.get("digitally_carried_by")):
            licenca = ""
            for ref in _lista(dig.get("referred_to_by")):
                conteudo = ref.get("content") or ""
                if any(x in conteudo for x in LICENCAS_ABERTAS):
                    licenca = ref.get("_label") or conteudo
            for ap in _lista(dig.get("access_point")):
                url = ap.get("id") or ""
                if "iiif" in url and licenca:
                    return url, licenca
    return "", ""


def _proporcao(d: dict) -> float | None:
    larg, alt = [], []
    for dim in _lista(d.get("dimension")):
        tipo = _notacao((_lista(dim.get("classified_as")) or [{}])[0]).lower()
        try:
            v = float(dim.get("value"))
        except (TypeError, ValueError):
            continue
        externo = any("buitenmaat" in (n.get("content") or "")
                      for n in _lista(dim.get("identified_by")))
        if tipo == "width":
            larg.append((externo, v))
        elif tipo == "height":
            alt.append((externo, v))
    if not larg or not alt:
        return None
    # medida da pintura (sem moldura) quando existir
    w = sorted(larg)[0][1]
    h = sorted(alt)[0][1]
    return w / h if h else None


def _converter(d: dict) -> Obra | None:
    url, licenca = _imagem(d)
    if not url:
        return None
    titulo = _texto([n for n in _lista(d.get("identified_by")) if n.get("type") == "Name"])
    numero = next((n.get("content") for n in _lista(d.get("identified_by"))
                   if n.get("type") == "Identifier" and n.get("content")), "")
    artista, q_artista, ano = "", "", ""
    prod = (_lista(d.get("produced_by")) or [{}])[0]
    for parte in [prod, *_lista(prod.get("part"))]:
        for pessoa in _lista(parte.get("carried_out_by")):
            if not artista:
                artista = _notacao(pessoa)
                q_artista = next((popularidade.qid(e.get("id")) for e in _lista(pessoa.get("equivalent"))
                                  if "wikidata" in (e.get("id") or "")), "")
        ts = (_lista(parte.get("timespan")) or [{}])[0]
        if not ano and ts:
            ano = _texto(_lista(ts.get("identified_by")))
    q_obra = next((popularidade.qid(e.get("id")) for e in _lista(d.get("equivalent"))
                   if "wikidata" in (e.get("id") or "")), "")
    tipo = ", ".join(_notacao(c) for c in _lista(d.get("classified_as")) if _notacao(c))
    return Obra(
        fonte=NOME, museu=MUSEU, id=d.get("id", "").rsplit("/", 1)[-1],
        titulo=titulo, artista=artista or "Desconhecido", ano=ano,
        url_imagem=[url],   # full/max: o servidor limita a ~20 MP
        proporcao=_proporcao(d),
        licenca=licenca,
        link=f"https://www.rijksmuseum.nl/en/collection/{numero}" if numero else d.get("id", ""),
        classificacao=tipo,
        origem="Netherlands",
        wikidata=q_obra, wikidata_artista=q_artista,
    )
