"""Modelo padronizado de obra, comum a todas as fontes."""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Obra:
    fonte: str                      # identificador do módulo (ex.: "artic")
    museu: str                      # nome legível do museu
    id: str                         # id da obra na fonte
    titulo: str
    artista: str
    ano: str                        # texto da data como o museu publica ("c. 1875")
    url_imagem: list[str]           # candidatos, do maior para o menor
    largura: int | None = None      # pixels da imagem original, se a fonte informa
    altura: int | None = None
    proporcao: float | None = None  # largura/altura (pode vir de medidas físicas)
    licenca: str = ""
    link: str = ""
    tags: list[str] = field(default_factory=list)
    estilos: list[str] = field(default_factory=list)
    classificacao: str = ""
    departamento: str = ""
    origem: str = ""                # cultura / país / lugar de origem
    destaque: bool = False
    popularidade: float = 0.0       # 0..1, usado no ranking
    wikidata: str = ""              # Q-id da obra (para medir popularidade)
    wikidata_artista: str = ""      # Q-id do artista
    headers_imagem: dict[str, str] = field(default_factory=dict)
    tentativas_download: int = 0    # 0 = padrão do cliente HTTP

    @property
    def chave(self) -> str:
        return f"{self.fonte}:{self.id}"

    @property
    def ano_num(self) -> int | None:
        return extrair_ano(self.ano)

    def texto_filtro(self) -> str:
        """Tudo que o filtro de conteúdo deve examinar."""
        partes = [self.titulo, self.classificacao, *self.tags, *self.estilos]
        return " | ".join(p for p in partes if p)

    def texto_categoria(self) -> str:
        partes = [self.titulo, self.classificacao, self.departamento, self.origem,
                  *self.tags, *self.estilos]
        return " | ".join(p for p in partes if p)

    def proporcao_estimada(self) -> float | None:
        if self.largura and self.altura:
            return self.largura / self.altura
        return self.proporcao


def extrair_ano(texto: str | None) -> int | None:
    """Primeiro ano de 3 ou 4 dígitos no texto ("c. 1875–76" -> 1875)."""
    if not texto:
        return None
    m = re.search(r"(?<!\d)(\d{4})(?!\d)", texto)
    if m:
        return int(m.group(1))
    m = re.search(r"(?<!\d)(\d{3})(?!\d)", texto)
    if m:
        return int(m.group(1))
    return None
