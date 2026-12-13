"""Wikimedia Commons — complemento por categorias (ex.: paisagens brasileiras do séc. XIX).

API: https://commons.wikimedia.org/w/api.php (MediaWiki). A licença de cada
arquivo é conferida pela própria API (extmetadata): só entram domínio público
e CC0. Popularidade = quantas páginas da Wikipédia usam o arquivo (globalusage).
Requisições em série, com User-Agent descritivo (política da Wikimedia).
"""
from __future__ import annotations

import html
import re
from typing import Iterator

from nucleo.http import ErroHTTP
from nucleo.modelo import Obra
from fontes import Contexto

NOME = "wikimedia"
MUSEU = "Wikimedia Commons"
API = "https://commons.wikimedia.org/w/api.php"
LICENCAS_OK = ("public domain", "pd", "cc0", "cc-zero", "pdm")
EXTENSOES = (".jpg", ".jpeg", ".png", ".tif", ".tiff")


def _cabecalhos(ctx: Contexto) -> dict:
    contato = (ctx.cfg.get("contato") or "").strip()
    ua = "acervo-frame/1.0 (colecao pessoal de arte, uso nao comercial"
    return {"User-Agent": ua + (f"; {contato})" if contato else ")")}


def listar_destaques(ctx: Contexto) -> Iterator[Obra]:
    cfg = ctx.cfg
    vistos: set[str] = set()
    obras: list[Obra] = []
    for item in cfg.get("categorias", []):
        if isinstance(item, str):
            item = {"nome": item}
        nome = item["nome"] if item["nome"].startswith("Category:") else f"Category:{item['nome']}"
        prof = int(item.get("profundidade", cfg.get("profundidade", 1)))
        origem = item.get("origem", "")
        n_antes = len(obras)
        for arquivo in _arquivos(ctx, nome, prof, set()):
            if arquivo["title"] in vistos:
                continue
            vistos.add(arquivo["title"])
            obra = _converter(arquivo, nome, origem, ctx)
            if obra:
                obras.append(obra)
        ctx.log.info("[Commons] %s: %d obras aptas", nome, len(obras) - n_antes)
    obras.sort(key=lambda o: o.popularidade, reverse=True)
    yield from obras[:ctx.limite]


def _consultar(ctx: Contexto, params: dict) -> Iterator[dict]:
    params = {"action": "query", "format": "json", "formatversion": 2, **params}
    cont: dict = {}
    while True:
        try:
            resp = ctx.http.json(API, params={**params, **cont}, headers=_cabecalhos(ctx))
        except ErroHTTP as e:
            ctx.log.error("[Commons] %s", e)
            return
        yield resp or {}
        cont = (resp or {}).get("continue") or {}
        if not cont:
            return


def _arquivos(ctx: Contexto, categoria: str, profundidade: int, visitadas: set) -> Iterator[dict]:
    """Arquivos da categoria. Com profundidade > 0 usa a busca `deepcat:` do Commons,
    que percorre as subcategorias no servidor (poucas requisições)."""
    largura = int(ctx.cfg.get("largura_download", 3840))
    nome = categoria.split(":", 1)[-1]
    operador = "deepcat" if profundidade > 0 else "incategory"
    for resp in _consultar(ctx, {
            "generator": "search", "gsrsearch": f'{operador}:"{nome}" filetype:bitmap',
            "gsrnamespace": 6, "gsrlimit": 50, "prop": "imageinfo|globalusage",
            "iiprop": "url|size|mime|extmetadata", "iiurlwidth": largura,
            "iiextmetadatafilter": "LicenseShortName|License|Artist|ObjectName|DateTimeOriginal|"
                                   "Categories",
            "gulimit": 500, "guprop": "namespace"}):
        for p in (resp.get("query") or {}).get("pages") or []:
            if p.get("imageinfo"):
                yield p


LARGURAS_PADRAO = (3840, 1920)   # tamanhos de miniatura padronizados da Wikimedia


def _urls_imagem(ii: dict, largura: int) -> list[str]:
    """Miniatura padrão grande primeiro (recomendada pela Wikimedia), depois o original
    e, por último, a miniatura de 1920 px."""
    original = ii.get("url") or ""
    thumb = ii.get("thumburl") or ""
    urls = []
    if thumb and thumb != original:
        urls.append(thumb)
    if original:
        urls.append(original)
    w = ii.get("width") or 0
    m = re.match(r"(https://upload\.wikimedia\.org/wikipedia/commons)/(\w/\w\w)/([^?]+)", original)
    if m and m.group(3).lower().endswith((".jpg", ".jpeg", ".png")):
        for lp in LARGURAS_PADRAO:
            if lp < w and lp < largura + 1:
                urls.append(f"{m.group(1)}/thumb/{m.group(2)}/{m.group(3)}/{lp}px-{m.group(3)}")
                break
    return list(dict.fromkeys(urls))


def _limpar(valor: str) -> str:
    texto = re.sub(r"<[^>]+>", " ", valor or "")
    return re.sub(r"\s+", " ", html.unescape(texto)).strip()


def limpar_titulo(texto: str) -> str:
    """Tira as marcações QuickStatements que o Commons embute nos metadados.

    'Dutch: X Brazilian Landscape title QS:P1476,en:"Brazilian Landscape"' -> 'Brazilian Landscape'
    """
    for padrao in (r'QS:P1476,en:"([^"]+)"', r'QS:Len,"([^"]+)"', r'QS:Lpt(?:-br)?,"([^"]+)"',
                   r'QS:P1476,\w+:"([^"]+)"', r'QS:L\w+,"([^"]+)"'):
        m = re.search(padrao, texto)
        if m:
            return m.group(1).strip()
    return re.split(r"\s+(?:title|label)\s+QS:", texto)[0].strip()


def limpar_data(texto: str) -> str:
    base = re.split(r"\s+date\s+QS:", texto)[0].strip()
    if not re.search(r"\d{3,4}", base):
        m = re.search(r"\+(\d{4})-", texto)
        base = m.group(1) if m else base
    return base


def licenca_aberta(meta: dict) -> str:
    curta = _limpar((meta.get("LicenseShortName") or {}).get("value", ""))
    codigo = _limpar((meta.get("License") or {}).get("value", "")).lower()
    if codigo.startswith("pd") or codigo in ("cc0", "cc-zero") or \
            curta.lower().startswith(LICENCAS_OK):
        return curta or codigo
    return ""


def _converter(p: dict, categoria: str, origem: str, ctx: Contexto) -> Obra | None:
    ii = p["imageinfo"][0]
    if not p["title"].lower().endswith(EXTENSOES):
        return None
    w, h = ii.get("width") or 0, ii.get("height") or 0
    if w < ctx.largura_min or not h or w / h < ctx.proporcao_min:
        return None
    meta = ii.get("extmetadata") or {}
    licenca = licenca_aberta(meta)
    if not licenca:
        return None
    titulo = limpar_titulo(_limpar((meta.get("ObjectName") or {}).get("value", ""))) or \
        re.sub(r"\.\w+$", "", p["title"].split(":", 1)[-1])
    artista = _limpar((meta.get("Artist") or {}).get("value", ""))
    artista = re.split(r"\s{2,}|\s-\s|\(|\bDate\b", artista)[0].strip() or "Desconhecido"
    ano = limpar_data(_limpar((meta.get("DateTimeOriginal") or {}).get("value", "")))
    usos = sum(1 for u in p.get("globalusage") or [] if str(u.get("ns", "0")) == "0")
    cats = _limpar((meta.get("Categories") or {}).get("value", "")).split("|")
    nome_cat = categoria.split(":", 1)[-1].replace("_", " ")
    urls = _urls_imagem(ii, int(ctx.cfg.get("largura_download", 3840)))
    return Obra(
        fonte=NOME, museu=MUSEU, id=str(p.get("pageid")),
        titulo=titulo[:200], artista=artista[:80], ano=ano[:40],
        url_imagem=urls,
        largura=w, altura=h,
        licenca=licenca,
        link=ii.get("descriptionurl") or "",
        tags=[nome_cat, *[c for c in cats if c][:30]],
        classificacao="painting",
        origem=origem,
        popularidade=min(1.0, usos / 20),
        destaque=usos >= 5,
        headers_imagem=_cabecalhos(ctx),
        tentativas_download=2,     # a Wikimedia limita downloads: não insistir, usar a alternativa
    )
