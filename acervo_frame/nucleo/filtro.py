"""Filtro de conteúdo para sala de estar, baseado em palavras-chave editáveis."""
from __future__ import annotations

import re
from pathlib import Path

from .modelo import Obra
from .texto import normalizar


class FiltroConteudo:
    def __init__(self, termos: list[str]):
        self.termos = []
        excecoes = [normalizar(t[1:]) for t in termos if t.startswith("!")]
        termos = [t for t in termos if not t.startswith("!")]
        self._excecoes = re.compile(r"\b(" + "|".join(
            re.escape(e).replace(r"\ ", r"\s+") for e in excecoes if e) + r")\b") \
            if any(excecoes) else None
        for termo in termos:
            n = normalizar(termo)
            if n and n not in self.termos:
                self.termos.append(n)
        # Palavras inteiras; plural simples ("battles") também casa.
        partes = [re.escape(t).replace(r"\ ", r"\s+") + r"(?:s|es)?" for t in self.termos]
        self._re = re.compile(r"\b(" + "|".join(partes) + r")\b") if partes else None

    @classmethod
    def de_arquivo(cls, caminho: Path) -> "FiltroConteudo":
        termos = []
        if Path(caminho).exists():
            for linha in Path(caminho).read_text(encoding="utf-8").splitlines():
                linha = linha.split("#", 1)[0].strip()
                if linha:
                    termos.append(linha)
        return cls(termos)

    def motivo(self, obra: Obra) -> str | None:
        """Devolve o motivo da exclusão, ou None se a obra é adequada."""
        if not self._re:
            return None
        campos = {"título": obra.titulo, "classificação": obra.classificacao,
                  "tags": " | ".join(obra.tags), "estilo": " | ".join(obra.estilos)}
        for nome, valor in campos.items():
            texto = normalizar(valor)
            if self._excecoes:
                texto = self._excecoes.sub(" ", texto)
            m = self._re.search(texto)
            if m:
                return f"'{m.group(1)}' em {nome}"
        return None
