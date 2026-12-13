"""Cliente HTTP falso: responde a partir de um dicionário de rotas."""
import io

from PIL import Image, ImageDraw

from nucleo.http import ErroHTTP


def imagem_jpeg(w, h, cor=(60, 90, 140), disco=None, semente=0):
    img = Image.new("RGB", (w, h), cor)
    d = ImageDraw.Draw(img)
    # textura leve para a saliência não ser zero
    for i in range(0, w, 97):
        d.line((i, 0, i + h // 3, h), fill=(cor[0] + 10, cor[1] + 10, cor[2] + 10), width=3)
    if disco:
        x, y, r = disco
        d.ellipse((x - r, y - r, x + r, y + r), fill=(250, 220, 40))
    d.rectangle((semente * 37 % w, 10, semente * 37 % w + 80, 90), fill=(200, 30, 30))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


class HTTPFalso:
    def __init__(self, rotas_json=None, rotas_bin=None):
        self.rotas_json = rotas_json or {}
        self.rotas_bin = rotas_bin or {}
        self.chamadas = []
        self.contagem = {"rede": 0, "cache": 0, "erros": 0}

    def json(self, url, params=None, headers=None, usar_cache=True, aceitar_404=False):
        self.chamadas.append((url, params, headers))
        for chave, resp in self.rotas_json.items():
            if callable(chave):
                if chave(url, params):
                    return resp(url, params) if callable(resp) else resp
            elif url == chave:
                return resp(url, params) if callable(resp) else resp
        if aceitar_404:
            return None
        raise ErroHTTP(url, 404, "Not Found")

    def baixar(self, url, headers=None, max_bytes=0, tentativas=0):
        self.chamadas.append((url, None, headers))
        if url in self.rotas_bin:
            v = self.rotas_bin[url]
            if isinstance(v, Exception):
                raise v
            return v
        raise ErroHTTP(url, 404, "Not Found")
