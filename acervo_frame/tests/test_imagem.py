import io

import numpy as np
from PIL import Image

from nucleo import imagem
from tests.falso_http import imagem_jpeg


def test_corte_segue_o_assunto_vertical():
    # 2000x1600 (1.25): sobra altura; disco brilhante perto do topo
    img = imagem.abrir(imagem_jpeg(2000, 1600, disco=(1000, 260, 180)))
    c = imagem.escolher_corte(img, usar_rostos=False)
    x0, y0, x1, y1 = c.caixa
    assert (x1 - x0, y1 - y0) == (2000, 1125)
    assert y0 <= 260 - 180 and y1 >= 260 + 180, c.caixa
    assert c.metodo.startswith("saliencia")


def test_corte_panoramico_horizontal():
    img = imagem.abrir(imagem_jpeg(3000, 1000, disco=(2600, 500, 200)))
    c = imagem.escolher_corte(img, usar_rostos=False)
    x0, y0, x1, y1 = c.caixa
    assert y1 - y0 == 1000 and abs((x1 - x0) / 1000 - 16 / 9) < 0.01
    assert x1 >= 2800


def test_imagem_uniforme_usa_centro():
    img = Image.new("RGB", (2000, 1500), (120, 120, 120))
    c = imagem.escolher_corte(img, usar_rostos=False)
    assert c.metodo == "centro"
    assert c.caixa[1] == round((1500 - 1125) / 2)


def test_melhor_posicao_respeita_cabecas():
    perfil = np.zeros(100)
    perfil[80:100] = 10          # muita saliência embaixo...
    # ...mas uma cabeça no topo (linhas 5-30) e janela de 60: tem que caber a cabeça
    pos = imagem._melhor_posicao(perfil, 60, 100, [(5, 30)], 0.15)
    assert pos <= 5
    # sem cabeça, vai para a saliência
    assert imagem._melhor_posicao(perfil, 60, 100, [], 0.15) == 40


def test_validacao_e_saida_4k():
    img = imagem.abrir(imagem_jpeg(1700, 1000))
    try:
        imagem.validar(img, 1800, 1.25, 3.0)
        assert False
    except imagem.ImagemRejeitada as e:
        assert "largura" in str(e)
    img = imagem.abrir(imagem_jpeg(2400, 2000))
    try:
        imagem.validar(img, 1800, 1.25, 3.0)
        assert False
    except imagem.ImagemRejeitada as e:
        assert "proporção" in str(e)
    img = imagem.abrir(imagem_jpeg(2400, 1600))
    c = imagem.escolher_corte(img)
    final = imagem.recortar_e_redimensionar(img, c.caixa)
    dados = imagem.jpeg_bytes(final)
    reaberta = Image.open(io.BytesIO(dados))
    assert reaberta.size == (3840, 2160) and reaberta.mode == "RGB"
    assert reaberta.info.get("icc_profile")      # sRGB embutido


def test_cmyk_e_png_com_alpha_viram_rgb():
    buf = io.BytesIO()
    Image.new("CMYK", (100, 80), (0, 50, 100, 0)).save(buf, "JPEG")
    assert imagem.abrir(buf.getvalue()).mode == "RGB"
    buf = io.BytesIO()
    Image.new("RGBA", (100, 80), (10, 20, 30, 0)).save(buf, "PNG")
    assert imagem.abrir(buf.getvalue()).getpixel((5, 5)) == (255, 255, 255)


def test_hash_perceptual_detecta_mesma_obra_em_outro_tamanho():
    a = imagem.abrir(imagem_jpeg(2400, 1600, disco=(800, 600, 300), semente=3))
    b = a.resize((1900, 1267))
    c = imagem.abrir(imagem_jpeg(2400, 1600, cor=(150, 40, 40), disco=(1800, 1200, 200), semente=9))
    ha, hb, hc = (imagem.hash_perceptual(x) for x in (a, b, c))
    assert imagem.distancia_hash(ha, hb) <= 4
    assert imagem.distancia_hash(ha, hc) > 8


def test_aparar_bordas_pretas():
    from PIL import ImageDraw
    base = imagem.abrir(imagem_jpeg(2000, 1200, disco=(1000, 600, 200)))
    moldura = Image.new("RGB", (2000, 1400), (5, 5, 5))
    moldura.paste(base.resize((2000, 1200)), (0, 100))
    aparada = imagem.aparar_bordas(moldura)
    assert abs(aparada.height - 1200) <= 10 and aparada.width >= 1990
    # imagem sem borda continua intacta
    assert imagem.aparar_bordas(base).size == base.size
