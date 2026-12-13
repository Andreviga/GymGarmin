from nucleo.categorias import Classificador
from nucleo.filtro import FiltroConteudo
from nucleo.modelo import Obra, extrair_ano
from nucleo.texto import chave_artista, chave_titulo, nome_arquivo


def obra(**kw):
    base = dict(fonte="t", museu="M", id="1", titulo="", artista="", ano="", url_imagem=[])
    base.update(kw)
    return Obra(**base)


def test_filtro_palavra_inteira_e_plural():
    f = FiltroConteudo(["war", "nude", "dead game", "battle"])
    assert f.motivo(obra(titulo="Warwick Castle")) is None
    assert f.motivo(obra(titulo="Seated Nude")) == "'nude' em título"
    assert f.motivo(obra(titulo="Still Life with Dead Game")) is not None
    assert "tags" in f.motivo(obra(titulo="Field", tags=["Battles", "Horses"]))
    assert f.motivo(obra(titulo="Water Lilies")) is None


def test_filtro_acentos_e_arquivo(tmp_path):
    arq = tmp_path / "f.txt"
    arq.write_text("# comentário\nnaufrágio\n\nnøgen  # dinamarquês\n", encoding="utf-8")
    f = FiltroConteudo.de_arquivo(arq)
    assert f.motivo(obra(titulo="O Naufragio")) is not None
    assert f.motivo(obra(titulo="Nøgen kvinde")) is not None
    assert f.motivo(obra(titulo="Dodo")) is None


def test_nome_arquivo_seguro():
    n = nome_arquivo("Claude Monet", 'Impression: soleil levant / "Le Havre"?', 1872, "x")
    assert n == "Claude Monet - Impression soleil levant Le Havre (1872).jpg"
    assert nome_arquivo("Hokusai 葛飾北斎", "富嶽三十六景", None, "met:45434") == \
        "Hokusai - met 45434.jpg"
    assert nome_arquivo("", "", None, "") == "Desconhecido - Sem titulo.jpg"


def test_chaves_de_duplicata():
    assert chave_artista("Monet, Claude") == chave_artista("Claude Monet (French, 1840–1926)")
    assert chave_titulo("The Water Lily Pond") == chave_titulo("Water Lily Pond")
    assert extrair_ano("c. 1875–76") == 1875
    assert extrair_ano("sem data") is None


def test_classificador_ordem():
    c = Classificador([
        {"nome": "Japonês", "prioridade": True, "artistas": ["hokusai"], "palavras": ["ukiyo-e"]},
        {"nome": "Impressionismo", "prioridade": True, "artistas": ["monet"]},
        {"nome": "Mar", "palavras": ["seascape", "harbor", "boats"]},
        {"nome": "Paisagens", "palavras": ["landscape", "mountains", "waterfalls"]},
    ])
    assert c.categoria(obra(artista="Katsushika Hokusai", titulo="The Great Wave")) == "Japonês"
    assert c.categoria(obra(artista="Claude Monet", titulo="Harbor at Le Havre")) == "Impressionismo"
    assert c.categoria(obra(artista="X", titulo="Harbor at Dawn")) == "Mar"
    assert c.categoria(obra(artista="X", titulo="Portrait", estilos=["Landscapes"])) == "Paisagens"
    assert c.categoria(obra(artista="X", titulo="Portrait of a Man")) == "Outros"
    # mais evidência de paisagem do que de mar
    assert c.categoria(obra(artista="Church", titulo="View of Cotopaxi",
                            tags=["landscapes", "mountains", "boats", "waterfalls"])) == "Paisagens"


def test_excecoes_do_filtro():
    f = FiltroConteudo(["dead", "!dead tree", "!dead beech"])
    assert f.motivo(obra(titulo="Waterfall with a Dead Beech Tree")) is None
    assert f.motivo(obra(titulo="The Dead Christ")) is not None
