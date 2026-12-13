"""Cliente HTTP: limite de requisições por host, novas tentativas e cache em disco.

Erros de rede nunca passam em silêncio: cada falha é registrada no log com o
status HTTP (ou o tipo de erro de conexão) e a URL.
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests

log = logging.getLogger("acervo.http")

USER_AGENT = "acervo-frame/1.0 (colecao pessoal de arte em dominio publico)"
RETENTAVEIS = {429, 500, 502, 503, 504}


class ErroHTTP(Exception):
    def __init__(self, url: str, status: int | None, detalhe: str = ""):
        self.url = url
        self.status = status
        self.detalhe = detalhe
        rotulo = f"HTTP {status}" if status else "falha de conexão"
        super().__init__(f"{rotulo} em {url}" + (f" ({detalhe})" if detalhe else ""))


class LimitadorHost:
    """Garante um intervalo mínimo entre requisições ao mesmo host (thread-safe)."""

    def __init__(self, por_segundo: float):
        self.intervalo = 1.0 / por_segundo if por_segundo > 0 else 0.0
        self._prox = 0.0
        self._lock = threading.Lock()

    def pausar(self, segundos: float) -> None:
        """Faz todas as threads deste host esperarem (ex.: depois de um 429/403)."""
        with self._lock:
            self._prox = max(self._prox, time.monotonic() + segundos)

    def esperar(self) -> None:
        if not self.intervalo:
            return
        with self._lock:
            agora = time.monotonic()
            alvo = max(self._prox, agora)
            self._prox = alvo + self.intervalo
        if alvo > agora:
            time.sleep(alvo - agora)


class ClienteHTTP:
    def __init__(self, pasta_cache: Path, limites: dict[str, float] | None = None,
                 limite_padrao: float = 5.0, validade_cache_dias: float = 30,
                 timeout: float = 30, tentativas: int = 4,
                 hosts_403_temporario: list[str] | None = None):
        self.pasta_cache = Path(pasta_cache)
        self.pasta_cache.mkdir(parents=True, exist_ok=True)
        self.limites_cfg = limites or {}
        self.limite_padrao = limite_padrao
        self.validade = validade_cache_dias * 86400
        self.timeout = timeout
        self.tentativas = tentativas
        # hosts que respondem 403 quando estamos rápidos demais (o Met faz isso)
        self.hosts_403 = set(hosts_403_temporario or [])
        self._limitadores: dict[str, LimitadorHost] = {}
        self._lock = threading.Lock()
        self._local = threading.local()
        self.contagem = {"rede": 0, "cache": 0, "erros": 0}

    # -- infraestrutura -------------------------------------------------
    def _sessao(self) -> requests.Session:
        s = getattr(self._local, "sessao", None)
        if s is None:
            s = requests.Session()
            s.headers["User-Agent"] = USER_AGENT
            adaptador = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16)
            s.mount("https://", adaptador)
            s.mount("http://", adaptador)
            self._local.sessao = s
        return s

    def _limitador(self, host: str) -> LimitadorHost:
        with self._lock:
            if host not in self._limitadores:
                taxa = self.limite_padrao
                for padrao, valor in self.limites_cfg.items():
                    if host == padrao or host.endswith("." + padrao):
                        taxa = float(valor)
                        break
                self._limitadores[host] = LimitadorHost(taxa)
            return self._limitadores[host]

    def _arquivo_cache(self, url: str, params: dict | None) -> Path:
        chave = url + ("?" + json.dumps(params, sort_keys=True) if params else "")
        h = hashlib.sha1(chave.encode()).hexdigest()
        host = urlsplit(url).hostname or "local"
        return self.pasta_cache / host / h[:2] / f"{h}.json"

    # -- requisições ----------------------------------------------------
    def requisitar(self, url: str, params: dict | None = None,
                   headers: dict | None = None, stream: bool = False,
                   aceitar_404: bool = False, tentativas: int = 0) -> requests.Response | None:
        host = urlsplit(url).hostname or ""
        ultimo: ErroHTTP | None = None
        tentativas = tentativas or self.tentativas
        for tentativa in range(1, tentativas + 1):
            self._limitador(host).esperar()
            try:
                r = self._sessao().get(url, params=params, headers=headers,
                                       timeout=self.timeout, stream=stream)
            except requests.RequestException as e:
                ultimo = ErroHTTP(url, None, type(e).__name__)
                log.warning("Tentativa %d/%d: %s", tentativa, tentativas, ultimo)
            else:
                self.contagem["rede"] += 1
                if r.status_code < 400:
                    return r
                if r.status_code == 404 and aceitar_404:
                    return None
                ultimo = ErroHTTP(r.url, r.status_code, r.reason or "")
                temporario = r.status_code in RETENTAVEIS or \
                    (r.status_code == 403 and host in self.hosts_403)
                if not temporario:
                    break
                log.debug("Tentativa %d/%d: %s", tentativa, tentativas, ultimo)
                if tentativa == tentativas:
                    break
                espera = r.headers.get("Retry-After")
                pausa = min(int(espera), 120) if espera and espera.isdigit() else \
                    min(60, 2 ** (tentativa + 1) + random.random())
                self._limitador(host).pausar(pausa)
                continue
            time.sleep(min(60, 2 ** tentativa + random.random()))
        self.contagem["erros"] += 1
        assert ultimo is not None
        raise ultimo

    def json(self, url: str, params: dict | None = None, headers: dict | None = None,
             usar_cache: bool = True, aceitar_404: bool = False):
        """GET que devolve JSON, com cache em disco (inclusive de 404)."""
        arq = self._arquivo_cache(url, params)
        if usar_cache and arq.exists() and time.time() - arq.stat().st_mtime < self.validade:
            try:
                dado = json.loads(arq.read_text(encoding="utf-8"))
                self.contagem["cache"] += 1
                return dado.get("corpo")
            except (json.JSONDecodeError, OSError):
                pass
        r = self.requisitar(url, params=params, headers=headers, aceitar_404=aceitar_404)
        try:
            corpo = r.json() if r is not None else None
        except ValueError as e:
            raise ErroHTTP(url, r.status_code, "resposta não é JSON") from e
        if usar_cache:
            arq.parent.mkdir(parents=True, exist_ok=True)
            tmp = arq.with_suffix(".tmp")
            tmp.write_text(json.dumps({"url": url, "params": params, "corpo": corpo}),
                           encoding="utf-8")
            tmp.replace(arq)
        return corpo

    def baixar(self, url: str, headers: dict | None = None,
               max_bytes: int = 150 * 1024 * 1024, tentativas: int = 0) -> bytes:
        r = self.requisitar(url, headers=headers, stream=True, tentativas=tentativas)
        assert r is not None
        partes, total = [], 0
        for bloco in r.iter_content(1024 * 256):
            total += len(bloco)
            if total > max_bytes:
                r.close()
                raise ErroHTTP(url, r.status_code, f"arquivo maior que {max_bytes // 2**20} MB")
            partes.append(bloco)
        return b"".join(partes)

    def arquivo(self, url: str, destino: Path, validade_dias: float | None = None) -> Path:
        """Baixa um arquivo grande (ex.: CSV de dataset) direto para o disco, com cache."""
        destino = Path(destino)
        validade = (validade_dias * 86400) if validade_dias is not None else self.validade
        if destino.exists() and time.time() - destino.stat().st_mtime < validade:
            return destino
        destino.parent.mkdir(parents=True, exist_ok=True)
        log.info("Baixando dataset %s …", url)
        r = self.requisitar(url, stream=True)
        assert r is not None
        tmp = destino.with_suffix(destino.suffix + ".parcial")
        with tmp.open("wb") as f:
            for bloco in r.iter_content(1024 * 1024):
                f.write(bloco)
        tmp.replace(destino)
        return destino
