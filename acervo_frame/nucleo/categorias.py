"""Classificação simples por estilo/assunto, configurável no config.yaml.

- Categorias com `prioridade: true` (estilos, como Japonês ou Impressionismo)
  vencem assim que casam, na ordem do config.
- Nas demais (assuntos), vence a que somar mais evidência:
  título vale 3, artista/departamento 5, cada tag/estilo 1. Empate: ordem do config.
"""
from __future__ import annotations

import re

from .modelo import Obra
from .texto import normalizar


class Classificador:
    def __init__(self, categorias: list[dict], padrao: str = "Outros"):
        self.padrao = padrao
        self.regras = []
        for cat in categorias:
            self.regras.append({
                "nome": cat["nome"],
                "prioridade": bool(cat.get("prioridade")),
                "palavras": _regex(cat.get("palavras", [])),
                "artistas": _regex(cat.get("artistas", [])),
                "departamentos": _regex(cat.get("departamentos", [])),
            })

    @property
    def nomes(self) -> list[str]:
        nomes = [r["nome"] for r in self.regras]
        return nomes + ([self.padrao] if self.padrao not in nomes else [])

    def _pontos(self, regra: dict, obra: Obra) -> int:
        pontos = 0
        if regra["artistas"] and regra["artistas"].search(normalizar(obra.artista)):
            pontos += 5
        lugar = normalizar(f"{obra.departamento} | {obra.origem}")
        if regra["departamentos"] and regra["departamentos"].search(lugar):
            pontos += 5
        p = regra["palavras"]
        if p:
            if p.search(normalizar(obra.titulo)):
                pontos += 3
            if p.search(lugar) or p.search(normalizar(obra.classificacao)):
                pontos += 2
            pontos += sum(1 for t in {normalizar(x) for x in (*obra.tags, *obra.estilos)}
                          if t and p.search(t))
        return pontos

    def categoria(self, obra: Obra) -> str:
        melhor, melhor_pts = self.padrao, 0
        for regra in self.regras:
            pts = self._pontos(regra, obra)
            if pts and regra["prioridade"]:
                return regra["nome"]
            if pts > melhor_pts:
                melhor, melhor_pts = regra["nome"], pts
        return melhor


def _regex(termos: list[str]):
    termos = [normalizar(t) for t in termos if normalizar(t)]
    if not termos:
        return None
    partes = [re.escape(t).replace(r"\ ", r"\s+") + r"(?:s|es)?" for t in termos]
    return re.compile(r"\b(" + "|".join(partes) + r")\b")
