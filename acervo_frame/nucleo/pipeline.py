"""Orquestração: candidatos -> filtro -> deduplicação -> curadoria -> download/corte."""
from __future__ import annotations

import logging
import math
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from tqdm import tqdm

import fontes
from fontes import Contexto
from . import contato, imagem
from .catalogo import Catalogo, ler_recuperar
from .categorias import Classificador
from .filtro import FiltroConteudo
from .http import ClienteHTTP, ErroHTTP
from .modelo import Obra
from .texto import chave_artista, chave_titulo, nome_arquivo

log = logging.getLogger("acervo")


@dataclass
class Candidato:
    obra: Obra
    categoria: str
    artista: str          # chave normalizada
    seculo: int | None


class Acervo:
    def __init__(self, cfg: dict, raiz: Path):
        self.cfg = cfg
        self.raiz = raiz
        self.saida = (raiz / cfg.get("saida", "saida")).resolve()
        self.pasta_acervo = self.saida / "Acervo"
        self.pasta_cache = raiz / ".cache"
        self.pasta_minis = self.pasta_cache / "miniaturas"
        self.pasta_minis.mkdir(parents=True, exist_ok=True)
        self.pasta_acervo.mkdir(parents=True, exist_ok=True)
        self.http = ClienteHTTP(self.pasta_cache / "http",
                                limites=cfg.get("limites_req_por_segundo", {}),
                                limite_padrao=float(cfg.get("padrao_req_por_segundo", 4)),
                                validade_cache_dias=float(cfg.get("validade_cache_dias", 30)),
                                hosts_403_temporario=cfg.get("hosts_403_temporario",
                                                             ["collectionapi.metmuseum.org"]))
        self.filtro = FiltroConteudo.de_arquivo(raiz / "filtros.txt")
        self.recuperar = ler_recuperar(raiz / "recuperar.txt")
        self.classif = Classificador(cfg.get("categorias", []), cfg.get("padrao_categoria", "Outros"))
        self.catalogo = Catalogo(self.saida)
        self.img_cfg = cfg.get("imagem", {})
        self.cur_cfg = cfg.get("curadoria", {})
        self._lock = threading.Lock()
        self._reservas: dict[str, dict] = {}   # obras em processamento (ainda sem arquivo)
        self.estat = Counter()

    # ------------------------------------------------------------ etapa 1
    def coletar(self, nome: str, quantidade: int) -> list[Obra]:
        mod = fontes.carregar(nome)
        fcfg = dict(self.cfg.get("fontes", {}).get(nome, {}))
        limite = max(quantidade * int(self.cur_cfg.get("candidatos_por_vaga", 4)), quantidade + 5)
        ctx = Contexto(http=self.http, cfg=fcfg, limite=limite,
                       proporcao_min=float(self.img_cfg.get("proporcao_minima", 1.25)),
                       largura_min=int(self.img_cfg.get("largura_minima", 1800)),
                       log=logging.getLogger(f"acervo.{nome}"))
        obras = []
        with tqdm(total=limite, desc=f"Consultando {mod.MUSEU[:28]}", unit="obra",
                  leave=False) as barra:
            try:
                for obra in mod.listar_destaques(ctx):
                    obras.append(obra)
                    barra.update(1)
            except ErroHTTP as e:
                log.error("[%s] interrompido: %s", nome, e)
        log.info("[%s] %d candidatos encontrados", mod.MUSEU, len(obras))
        return obras

    # ------------------------------------------------------------ etapa 2
    def triar(self, por_fonte: dict[str, list[Obra]]) -> dict[str, list[Candidato]]:
        """Filtro de conteúdo + deduplicação por artista/título entre museus."""
        melhores: dict[tuple[str, str], Candidato] = {}
        ja_no_catalogo = {(chave_artista(l["artista"]), chave_titulo(l["titulo"]))
                          for l in self.catalogo.linhas.values()}
        ordem_fontes = list(por_fonte)
        for fonte, obras in por_fonte.items():
            for obra in obras:
                if self.catalogo.tem(obra.chave):
                    continue
                if self.catalogo.rejeitada(obra.chave):
                    self.estat["rejeitadas antes"] += 1
                    continue
                r = obra.proporcao_estimada()
                if r is not None and not (float(self.img_cfg.get("proporcao_minima", 1.25)) <= r
                                          <= float(self.img_cfg.get("proporcao_maxima", 3.0))):
                    self.estat["descartadas pelo formato (antes de baixar)"] += 1
                    continue
                motivo = self.filtro.motivo(obra)
                if motivo and obra.chave not in self.recuperar:
                    self.estat["excluídas pelo filtro"] += 1
                    self.catalogo.excluir({
                        "chave": obra.chave, "museu": obra.museu, "artista": obra.artista,
                        "titulo": obra.titulo, "ano": obra.ano, "motivo": motivo,
                        "link": obra.link})
                    continue
                cand = Candidato(obra, self.classif.categoria(obra), chave_artista(obra.artista),
                                 (obra.ano_num // 100 + 1) if obra.ano_num else None)
                chave_dup = (cand.artista, chave_titulo(obra.titulo))
                if chave_dup[1] and chave_dup in ja_no_catalogo:
                    self.estat["duplicatas (já no acervo)"] += 1
                    continue
                if not chave_dup[1]:
                    chave_dup = ("", obra.chave)
                atual = melhores.get(chave_dup)
                if atual is None or _preferir(obra, atual.obra, ordem_fontes):
                    if atual is not None:
                        self.estat["duplicatas entre museus"] += 1
                    melhores[chave_dup] = cand
                else:
                    self.estat["duplicatas entre museus"] += 1
        saida: dict[str, list[Candidato]] = defaultdict(list)
        for c in melhores.values():
            saida[c.obra.fonte].append(c)
        for fonte, lista in saida.items():
            saida[fonte] = _diversificar(lista)
        return saida

    # ------------------------------------------------------------ etapa 3
    def executar(self, quotas: dict[str, int], alvo_total: int) -> None:
        por_fonte = {}
        for nome, q in quotas.items():
            ja = sum(1 for l in self.catalogo.linhas.values() if l["fonte"] == nome)
            if ja >= q:
                log.info("[%s] já tem %d obras (quota %d) — nada a buscar", nome, ja, q)
                continue
            por_fonte[nome] = self.coletar(nome, q - ja)
        candidatos = self.triar(por_fonte)
        self.selecionar_e_processar(candidatos, quotas, alvo_total)
        self.catalogo.salvar()

    def selecionar_e_processar(self, candidatos: dict[str, list[Candidato]],
                               quotas: dict[str, int], alvo_total: int) -> None:
        linhas = self.catalogo.linhas.values()
        cont_fonte = Counter(l["fonte"] for l in linhas)
        cont_artista = Counter(chave_artista(l["artista"]) for l in linhas)
        cont_cat = Counter(l["categoria"] for l in linhas)
        cont_sec = Counter(_seculo(l["ano"]) for l in linhas)
        total = len(self.catalogo.linhas)

        # Limites relativos ao acervo final (meta_total), não só a esta execução.
        base = max(alvo_total, int(self.cfg.get("meta_total", alvo_total)))
        cap_art = max(1, math.ceil(float(self.cur_cfg.get("max_fracao_por_artista", 0.10)) * base))
        cap_cat = max(1, math.ceil(float(self.cur_cfg.get("max_fracao_por_categoria", 0.40)) * base))
        cap_sec = max(1, math.ceil(float(self.cur_cfg.get("max_fracao_por_seculo", 0.50)) * base))
        workers = int(self.img_cfg.get("workers", 4))
        filas = {f: list(c) for f, c in candidatos.items()}
        barra = tqdm(total=max(0, alvo_total - total), desc="Baixando e cortando", unit="obra")

        while total < alvo_total:
            # Escolhe um lote alternando entre as fontes (mistura de museus).
            lote: list[Candidato] = []
            tent_f, tent_a, tent_c, tent_s = Counter(), Counter(), Counter(), Counter()
            progresso = True
            while len(lote) < workers * 2 and progresso and total + len(lote) < alvo_total:
                progresso = False
                for fonte in list(filas):
                    if cont_fonte[fonte] + tent_f[fonte] >= quotas.get(fonte, 0):
                        continue
                    fila = filas[fonte]
                    while fila:
                        c = fila.pop(0)
                        sec = c.seculo
                        motivo = None
                        if c.artista and cont_artista[c.artista] + tent_a[c.artista] >= cap_art \
                                and c.obra.chave not in self.recuperar:
                            motivo = "limite por artista"
                        elif cont_cat[c.categoria] + tent_c[c.categoria] >= cap_cat:
                            motivo = "limite por categoria"
                        elif sec and cont_sec[sec] + tent_s[sec] >= cap_sec:
                            motivo = "limite por século"
                        if motivo:
                            self.estat[f"puladas ({motivo})"] += 1
                            continue
                        lote.append(c)
                        tent_f[fonte] += 1
                        tent_a[c.artista] += 1
                        tent_c[c.categoria] += 1
                        if sec:
                            tent_s[sec] += 1
                        progresso = True
                        break
                    if len(lote) >= workers * 2 or total + len(lote) >= alvo_total:
                        break
            if not lote:
                break

            with ThreadPoolExecutor(max_workers=workers) as ex:
                futuros = {ex.submit(self.processar, c): c for c in lote}
                for fut in as_completed(futuros):
                    c = futuros[fut]
                    try:
                        ok = fut.result()
                    except Exception as e:  # erro inesperado não derruba o lote
                        log.exception("Erro inesperado em %s: %s", c.obra.chave, e)
                        ok = False
                    if ok:
                        total += 1
                        cont_fonte[c.obra.fonte] += 1
                        cont_artista[c.artista] += 1
                        cont_cat[c.categoria] += 1
                        if c.seculo:
                            cont_sec[c.seculo] += 1
                        barra.update(1)
            self.catalogo.salvar()
        barra.close()

        faltando = {f: quotas[f] - cont_fonte[f] for f in quotas if cont_fonte[f] < quotas[f]}
        if faltando and total < alvo_total:
            log.warning("Quotas não preenchidas (faltaram candidatos adequados): %s", faltando)

    # ------------------------------------------------------------ etapa 4
    def processar(self, c: Candidato) -> bool:
        obra = c.obra
        icfg = self.img_cfg
        dados, erro = None, None
        for url in obra.url_imagem:
            try:
                dados = self.http.baixar(url, headers=obra.headers_imagem or None,
                                         tentativas=obra.tentativas_download)
                break
            except ErroHTTP as e:
                erro = e
                log.warning("[%s] %s — %s", obra.museu, obra.titulo[:50], e)
        if dados is None:
            self.estat["falhas de download"] += 1
            # 404/403 são definitivos; falhas temporárias serão tentadas na próxima execução
            if erro and erro.status in (403, 404, 410):
                self.catalogo.rejeitar(obra.chave, str(erro))
            return False
        try:
            img = imagem.abrir(dados)
            if icfg.get("aparar_bordas", True):
                img = imagem.aparar_bordas(img)
            imagem.validar(img, int(icfg.get("largura_minima", 1800)),
                           float(icfg.get("proporcao_minima", 1.25)),
                           float(icfg.get("proporcao_maxima", 3.0)))
        except imagem.ImagemRejeitada as e:
            self.estat["rejeitadas (tamanho/proporção)"] += 1
            self.catalogo.rejeitar(obra.chave, str(e))
            log.debug("Rejeitada %s: %s", obra.chave, e)
            return False
        except Exception as e:
            self.estat["imagens ilegíveis"] += 1
            self.catalogo.rejeitar(obra.chave, f"imagem ilegível: {e}")
            log.warning("Imagem ilegível %s: %s", obra.chave, e)
            return False

        phash = imagem.hash_perceptual(img)
        W, H = img.size
        with self._lock:   # deduplicação por hash perceptual
            limite = int(self.cur_cfg.get("distancia_hash_duplicata", 8))
            for l in [*self.catalogo.linhas.values(), *self._reservas.values()]:
                if l.get("phash") and imagem.distancia_hash(l["phash"], phash) <= limite:
                    if l["chave"] in self._reservas:   # mesma obra chegando ao mesmo tempo
                        self.catalogo.rejeitar(obra.chave, f"duplicata de {l['chave']}")
                        self.estat["duplicatas (hash perceptual)"] += 1
                        return False
                    lw, lh = (int(v) for v in l["resolucao_original"].split("x"))
                    if W * H > lw * lh * 1.1:
                        log.info("Duplicata: trocando %s (%s) pela versão maior de %s",
                                 l["chave"], l["resolucao_original"], obra.museu)
                        self.catalogo.remover(l["chave"], f"duplicata de {obra.chave} (menor)")
                        (self.saida / l["arquivo"]).unlink(missing_ok=True)
                        self.estat["duplicatas trocadas por versão maior"] += 1
                    else:
                        self.catalogo.rejeitar(obra.chave, f"duplicata de {l['chave']}")
                        self.estat["duplicatas (hash perceptual)"] += 1
                        return False
            # reserva o nome do arquivo
            nome = nome_arquivo(obra.artista, obra.titulo, obra.ano_num, obra.chave)
            usados = self.catalogo.arquivos_em_uso() | {r["arquivo"].lower()
                                                         for r in self._reservas.values()}
            rel = f"Acervo/{c.categoria}/{nome}"
            n = 2
            while rel.lower() in usados:
                rel = f"Acervo/{c.categoria}/{nome[:-4]} - {n}.jpg"
                n += 1
            linha = {
                "museu": obra.museu, "fonte": obra.fonte, "artista": obra.artista,
                "titulo": obra.titulo, "ano": obra.ano, "categoria": c.categoria,
                "arquivo": rel, "link": obra.link, "licenca": obra.licenca,
                "resolucao_original": f"{W}x{H}", "metodo_corte": "", "chave": obra.chave,
                "phash": phash,
            }
            self._reservas[obra.chave] = linha

        try:
            corte = imagem.escolher_corte(img, usar_rostos=bool(icfg.get("detectar_rostos", True)))
            final = imagem.recortar_e_redimensionar(
                img, corte.caixa, (int(icfg.get("largura", 3840)), int(icfg.get("altura", 2160))))
            destino = self.saida / rel
            destino.parent.mkdir(parents=True, exist_ok=True)
            tmp = destino.with_suffix(".tmp")
            tmp.write_bytes(imagem.jpeg_bytes(final, int(icfg.get("qualidade_jpeg", 92))))
            tmp.replace(destino)
            imagem.miniatura_revisao(img, corte).save(
                self.pasta_minis / (obra.chave.replace(":", "_") + ".jpg"), "JPEG", quality=85)
        finally:
            with self._lock:
                self._reservas.pop(obra.chave, None)
        linha["metodo_corte"] = corte.metodo + (f" ({corte.cabecas_cortadas} cabeça(s) cortada(s))"
                                                if corte.cabecas_cortadas else "")
        with self._lock:
            self.catalogo.adicionar(linha)
        if corte.cabecas_cortadas:
            log.warning("Atenção: %s — %d cabeça(s) não couberam no corte",
                        obra.titulo[:60], corte.cabecas_cortadas)
        log.debug("OK %s -> %s", obra.chave, rel)
        return True

    # ------------------------------------------------------------ relatórios
    def folha_contato(self) -> list[Path]:
        itens = sorted(self.catalogo.linhas.values(), key=lambda l: (l["categoria"], l["arquivo"]))
        return contato.gerar(itens, self.pasta_minis, self.saida / "contact_sheet.jpg")

    def resumo(self) -> str:
        linhas = list(self.catalogo.linhas.values())
        def bloco(titulo, cont):
            itens = ", ".join(f"{k}: {v}" for k, v in cont.most_common())
            return f"  {titulo}: {itens or '-'}"
        art = Counter(l["artista"] or "Desconhecido" for l in linhas)
        partes = [
            f"Acervo: {len(linhas)} obras em {self.pasta_acervo}",
            bloco("Por museu", Counter(l["museu"] for l in linhas)),
            bloco("Por categoria", Counter(l["categoria"] for l in linhas)),
            bloco("Por século", Counter(f"séc. {_seculo(l['ano'])}" if _seculo(l["ano"]) else "s/ data"
                                        for l in linhas)),
            "  Artistas mais frequentes: " + ", ".join(f"{k} ({v})" for k, v in art.most_common(8)),
            bloco("Nesta execução", self.estat),
            f"  Requisições: {self.http.contagem['rede']} na rede, {self.http.contagem['cache']} do cache, "
            f"{self.http.contagem['erros']} com erro",
        ]
        return "\n".join(partes)


def _diversificar(lista: list[Candidato], penalidade: float = 0.12) -> list[Candidato]:
    """Ordena por mérito, mas cada nova obra do mesmo artista perde um pouco de
    prioridade, para o acervo não vir em blocos de um só pintor."""
    def merito(c: Candidato) -> float:
        px = (c.obra.largura or 0) * (c.obra.altura or 0)
        return (1.0 if c.obra.destaque else 0.0) + c.obra.popularidade + min(px / 50e6, 0.05)
    ordenada = sorted(lista, key=merito, reverse=True)
    vistos: Counter = Counter()
    pontuada = []
    for c in ordenada:
        pontuada.append((merito(c) - penalidade * vistos[c.artista], c))
        vistos[c.artista] += 1
    pontuada.sort(key=lambda t: t[0], reverse=True)
    return [c for _, c in pontuada]


def _seculo(ano_txt: str) -> int | None:
    from .modelo import extrair_ano
    a = extrair_ano(ano_txt)
    return a // 100 + 1 if a else None


def _preferir(nova: Obra, atual: Obra, ordem_fontes: list[str]) -> bool:
    """Entre duas versões da mesma obra, prefere a de maior resolução conhecida."""
    pn = (nova.largura or 0) * (nova.altura or 0)
    pa = (atual.largura or 0) * (atual.altura or 0)
    if pn and pa and pn != pa:
        return pn > pa
    if nova.destaque != atual.destaque:
        return nova.destaque
    return ordem_fontes.index(nova.fonte) < ordem_fontes.index(atual.fonte) \
        if nova.fonte in ordem_fontes and atual.fonte in ordem_fontes else False
