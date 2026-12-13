import types

import fontes
from nucleo.modelo import Obra
from nucleo.pipeline import Acervo
from tests.falso_http import HTTPFalso, imagem_jpeg

CFG = {
    "meta_total": 6, "saida": "saida",
    "imagem": {"largura_minima": 1800, "proporcao_minima": 1.25, "workers": 2},
    "curadoria": {"max_fracao_por_artista": 0.2, "max_fracao_por_categoria": 1.0,
                  "max_fracao_por_seculo": 1.0, "candidatos_por_vaga": 4},
    "categorias": [{"nome": "Paisagens", "palavras": ["landscape"]}],
    "fontes": {"a": {"quantidade": 4}, "b": {"quantidade": 4}},
}


def obra(fonte, i, artista, titulo, w=2400, h=1600, tags=()):
    return Obra(fonte=fonte, museu=f"Museu {fonte}", id=str(i), titulo=titulo, artista=artista,
                ano="1880", url_imagem=[f"https://img/{fonte}/{i}.jpg"], largura=w, altura=h,
                licenca="CC0", link=f"https://m/{i}", tags=list(tags), destaque=True)


def preparar(tmp_path, monkeypatch, obras_a, obras_b, imagens):
    (tmp_path / "filtros.txt").write_text("battle\n", encoding="utf-8")
    mods = {}
    for nome, obras in (("a", obras_a), ("b", obras_b)):
        mods[nome] = types.SimpleNamespace(NOME=nome, MUSEU=f"Museu {nome}",
                                           listar_destaques=lambda ctx, o=obras: iter(o))
    monkeypatch.setattr(fontes, "carregar", lambda n: mods[n])
    ac = Acervo(CFG, tmp_path)
    ac.http = HTTPFalso(rotas_bin=imagens)
    return ac


def test_pipeline_completo(tmp_path, monkeypatch):
    img = lambda s, w=2400, h=1600, cor=(60, 90, 140): imagem_jpeg(
        w, h, cor=cor, disco=(300 + s * 170, 500, 150), semente=s)
    obras_a = [
        obra("a", 1, "Claude Monet", "Water Lilies", tags=["landscape"]),
        obra("a", 2, "Claude Monet", "Haystacks"),
        obra("a", 3, "Claude Monet", "Poplars"),            # passa do limite por artista
        obra("a", 4, "X", "The Battle of Y"),                # filtro
        obra("a", 5, "Y", "Vertical", w=1600, h=2400),       # formato
    ]
    obras_b = [
        obra("b", 1, "Monet, Claude", "The Water Lilies", w=4000, h=2666),  # mesma obra, maior
        obra("b", 2, "Z", "Harbor", ),
        obra("b", 3, "W", "Pequena"),                         # imagem real pequena demais
    ]
    imagens = {
        "https://img/a/1.jpg": img(1), "https://img/a/2.jpg": img(2, cor=(140, 60, 60)),
        "https://img/a/3.jpg": img(3, cor=(60, 140, 60)),
        "https://img/b/1.jpg": img(1, 4000, 2666),
        "https://img/b/2.jpg": img(5, cor=(120, 120, 30)),
        "https://img/b/3.jpg": img(6, 1200, 800),
    }
    ac = preparar(tmp_path, monkeypatch, obras_a, obras_b, imagens)
    ac.executar({"a": 4, "b": 4}, 6)
    linhas = ac.catalogo.linhas
    assert set(linhas) == {"a:2", "b:1", "b:2"}, linhas.keys()
    assert linhas["b:1"]["categoria"] == "Outros"   # b:1 não tem tag landscape
    assert linhas["b:1"]["resolucao_original"] == "4000x2666"
    assert "a:4" in ac.catalogo.excluidas
    assert "b:3" in ac.catalogo.estado["rejeitadas"]
    assert (tmp_path / "saida" / "Acervo" / "Outros" / "Z - Harbor (1880).jpg").exists()
    assert ac.estat["puladas (limite por artista)"] >= 1
    assert ac.folha_contato()[0].exists()

    # Retomada: nova execução não baixa de novo o que já existe
    ac2 = preparar(tmp_path, monkeypatch, obras_a, obras_b, imagens)
    ac2.executar({"a": 4, "b": 4}, 6)
    baixados = [c[0] for c in ac2.http.chamadas]
    assert "https://img/b/2.jpg" not in baixados and "https://img/a/2.jpg" not in baixados
    assert set(ac2.catalogo.linhas) == set(linhas)


def test_duplicata_por_hash_troca_pela_maior(tmp_path, monkeypatch):
    base = imagem_jpeg(2400, 1600, disco=(800, 600, 300), semente=3)
    maior = imagem_jpeg(4800, 3200, disco=(1600, 1200, 600), semente=3)
    obras_a = [obra("a", 1, "Pintor A", "Titulo diferente")]
    obras_b = [obra("b", 1, "Outro nome", "Outro titulo")]
    ac = preparar(tmp_path, monkeypatch, obras_a, [], {"https://img/a/1.jpg": base})
    ac.executar({"a": 4}, 6)
    assert set(ac.catalogo.linhas) == {"a:1"}
    ac2 = preparar(tmp_path, monkeypatch, [], obras_b, {"https://img/b/1.jpg": maior})
    ac2.executar({"b": 4}, 6)
    assert set(ac2.catalogo.linhas) == {"b:1"}
    assert ac2.catalogo.estado["remover_no_drive"] == ["Acervo/Outros/Pintor A - Titulo diferente (1880).jpg"]
