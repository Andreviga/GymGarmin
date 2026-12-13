"""Fontes de obras. Cada módulo expõe:

    NOME: str               identificador curto (usado no config.yaml)
    MUSEU: str              nome legível
    listar_destaques(ctx) -> Iterator[Obra]

`listar_destaques` devolve obras já padronizadas, em domínio público/CC0, com
imagem, priorizando os destaques do museu. Não baixa imagens.
"""
from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass, field

from nucleo.http import ClienteHTTP

DISPONIVEIS = ["artic", "met", "cleveland", "nga", "rijksmuseum", "wikimedia", "smk"]


@dataclass
class Contexto:
    http: ClienteHTTP
    cfg: dict                         # bloco da fonte no config.yaml
    limite: int                       # máximo de candidatos a devolver
    proporcao_min: float = 1.25
    largura_min: int = 1800
    log: logging.Logger = field(default_factory=lambda: logging.getLogger("acervo.fonte"))


def carregar(nome: str):
    if nome not in DISPONIVEIS:
        raise ValueError(f"Fonte desconhecida: {nome}. Disponíveis: {', '.join(DISPONIVEIS)}")
    return importlib.import_module(f"fontes.{nome}")
