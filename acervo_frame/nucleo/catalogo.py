"""Catálogo (catalogo.csv), relatório de excluídas e estado da execução."""
from __future__ import annotations

import csv
import json
import threading
from pathlib import Path

COLUNAS = ["museu", "fonte", "artista", "titulo", "ano", "categoria", "arquivo",
           "link", "licenca", "resolucao_original", "metodo_corte", "chave", "phash"]
COLUNAS_EXCLUIDAS = ["chave", "museu", "artista", "titulo", "ano", "motivo", "link"]
SEP = ";"   # o Excel em português abre CSV separado por ponto e vírgula


def _ler_csv(caminho: Path) -> list[dict]:
    if not caminho.exists():
        return []
    with caminho.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=SEP))


def _gravar_csv(caminho: Path, colunas: list[str], linhas: list[dict]) -> None:
    tmp = caminho.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=colunas, delimiter=SEP, extrasaction="ignore")
        w.writeheader()
        w.writerows(linhas)
    tmp.replace(caminho)


class Catalogo:
    def __init__(self, pasta_saida: Path):
        self.pasta = Path(pasta_saida)
        self.pasta.mkdir(parents=True, exist_ok=True)
        self.arq = self.pasta / "catalogo.csv"
        self.arq_excl = self.pasta / "excluidas.csv"
        self.arq_estado = self.pasta / "estado.json"
        self.lock = threading.RLock()
        self.linhas: dict[str, dict] = {l["chave"]: l for l in _ler_csv(self.arq)}
        self.excluidas: dict[str, dict] = {l["chave"]: l for l in _ler_csv(self.arq_excl)}
        self.estado = {"rejeitadas": {}, "remover_no_drive": []}
        if self.arq_estado.exists():
            self.estado.update(json.loads(self.arq_estado.read_text(encoding="utf-8")))
        self._remover_arquivos_sumidos()

    def _remover_arquivos_sumidos(self) -> None:
        """Se você apagou uma imagem da pasta, ela sai do catálogo (e não volta)."""
        for chave, l in list(self.linhas.items()):
            if not (self.pasta / l["arquivo"]).exists():
                del self.linhas[chave]
                self.estado["rejeitadas"][chave] = "apagada manualmente da pasta de saída"

    # -- consultas
    def tem(self, chave: str) -> bool:
        return chave in self.linhas

    def rejeitada(self, chave: str) -> str | None:
        return self.estado["rejeitadas"].get(chave)

    def arquivos_em_uso(self) -> set[str]:
        return {l["arquivo"].lower() for l in self.linhas.values()}

    # -- alterações
    def adicionar(self, linha: dict) -> None:
        with self.lock:
            self.linhas[linha["chave"]] = linha
            self.excluidas.pop(linha["chave"], None)

    def remover(self, chave: str, motivo: str) -> dict | None:
        with self.lock:
            linha = self.linhas.pop(chave, None)
            if linha:
                self.estado["rejeitadas"][chave] = motivo
                self.estado["remover_no_drive"].append(linha["arquivo"])
            return linha

    def rejeitar(self, chave: str, motivo: str) -> None:
        with self.lock:
            self.estado["rejeitadas"][chave] = motivo

    def excluir(self, linha: dict) -> None:
        with self.lock:
            self.excluidas[linha["chave"]] = linha

    def salvar(self) -> None:
        with self.lock:
            ordenadas = sorted(self.linhas.values(), key=lambda l: (l["categoria"], l["arquivo"]))
            _gravar_csv(self.arq, COLUNAS, ordenadas)
            _gravar_csv(self.arq_excl, COLUNAS_EXCLUIDAS,
                        sorted(self.excluidas.values(), key=lambda l: l["motivo"]))
            tmp = self.arq_estado.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.estado, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.arq_estado)


def ler_recuperar(caminho: Path) -> set[str]:
    """Chaves (coluna 'chave' de excluidas.csv) que você quer incluir mesmo assim."""
    if not caminho.exists():
        return set()
    chaves = set()
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.split("#", 1)[0].strip()
        if linha:
            chaves.add(linha)
    return chaves
