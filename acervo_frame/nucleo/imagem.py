"""Processamento de imagem: validação, corte inteligente 16:9 e gravação em sRGB.

Corte inteligente
-----------------
1. Reduz a imagem para análise (~640 px).
2. Mapa de importância = saliência (OpenCV: resíduo espectral + granulação fina;
   se o módulo de saliência não existir, usa uma implementação própria em numpy).
3. Rostos (Haar frontal e de perfil) viram retângulos de "cabeça" ampliados
   (cabelo, chapéu, queixo) com peso alto.
4. A janela 16:9 desliza no único eixo que sobra. Entre as posições que contêm
   todas as cabeças, escolhe a de maior importância (com leve preferência pelo
   centro). Se não couberem todas, maximiza o número de cabeças inteiras.
5. Sem saliência útil: corte central.
"""
from __future__ import annotations

import io
import logging
import threading
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageCms, ImageDraw, ImageOps

log = logging.getLogger("acervo.imagem")
Image.MAX_IMAGE_PIXELS = 400_000_000

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

_SRGB = ImageCms.createProfile("sRGB")
_SRGB_BYTES = ImageCms.ImageCmsProfile(_SRGB).tobytes()


class ImagemRejeitada(Exception):
    pass


@dataclass
class ResultadoCorte:
    caixa: tuple[int, int, int, int]          # (x0, y0, x1, y1) na imagem original
    metodo: str                               # "saliencia+rostos", "saliencia", "centro", "sem corte"
    rostos: list[tuple[int, int, int, int]]   # caixas de cabeça, coordenadas originais
    cabecas_cortadas: int = 0


def abrir(dados: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(dados))
    img.load()
    img = ImageOps.exif_transpose(img)
    return para_srgb(img)


def para_srgb(img: Image.Image) -> Image.Image:
    icc = img.info.get("icc_profile")
    if img.mode in ("I;16", "I;16B", "I;16L", "I"):
        arr = np.asarray(img, dtype=np.float32)
        arr = (arr / max(arr.max(), 1) * 255).clip(0, 255).astype(np.uint8)
        img = Image.fromarray(arr, "L")
    if img.mode in ("P", "PA", "LA", "RGBA"):
        img = img.convert("RGBA")
        fundo = Image.new("RGB", img.size, (255, 255, 255))
        fundo.paste(img, mask=img.split()[-1])
        img = fundo
    if icc:
        try:
            origem = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            modo_saida = "RGB"
            img = ImageCms.profileToProfile(img, origem, _SRGB, outputMode=modo_saida,
                                            renderingIntent=ImageCms.Intent.PERCEPTUAL)
        except Exception as e:  # perfil corrompido: segue sem converter
            log.debug("Perfil ICC ignorado: %s", e)
    if img.mode != "RGB":
        img = img.convert("RGB")
    img.info.pop("icc_profile", None)
    return img


def validar(img: Image.Image, largura_min: int, proporcao_min: float,
            proporcao_max: float) -> None:
    w, h = img.size
    if w < largura_min:
        raise ImagemRejeitada(f"largura {w}px < {largura_min}px")
    r = w / h
    if r < proporcao_min:
        raise ImagemRejeitada(f"proporção {r:.2f} < {proporcao_min}")
    if r > proporcao_max:
        raise ImagemRejeitada(f"proporção {r:.2f} > {proporcao_max} (panorâmica demais)")


def aparar_bordas(img: Image.Image, max_fracao: float = 0.08, tolerancia: float = 8.0) -> Image.Image:
    """Remove faixas de fundo nas bordas (preto/branco/cinza neutro da fotografia).

    Uma linha/coluna é "borda" se for quase uniforme, sem cor (cinza neutro) e
    escura, clara ou extremamente lisa. Assim um céu azul ou um campo nunca é
    aparado. Remove no máximo `max_fracao` de cada lado.
    """
    esc = min(1.0, 800 / max(img.size))
    peq = img.resize((max(1, round(img.width * esc)), max(1, round(img.height * esc))),
                     Image.BILINEAR) if esc < 1 else img
    rgb = np.asarray(peq.convert("RGB"), dtype=np.float32)
    h, w = rgb.shape[:2]

    def eh_borda(linha: np.ndarray, ref: float) -> bool:   # linha: (n, 3)
        lum = linha.mean(axis=1)
        if lum.std() > tolerancia or abs(float(lum.mean()) - ref) > 2 * tolerancia:
            return False
        croma = float(np.abs(linha - linha.mean(axis=1, keepdims=True)).mean())
        if croma > 6:                       # tem cor: é pintura, não fundo
            return False
        m = float(lum.mean())
        return m < 45 or m > 215 or lum.std() < 2.5

    def contar(linhas: np.ndarray, limite: int) -> int:
        ref = float(linhas[0].mean())
        n = 0
        for linha in linhas[:limite]:
            if not eh_borda(linha, ref):
                break
            n += 1
        return n

    lim_v, lim_h = int(h * max_fracao), int(w * max_fracao)
    topo = contar(rgb, lim_v)
    base = contar(rgb[::-1], lim_v)
    esq = contar(rgb.transpose(1, 0, 2), lim_h)
    dir_ = contar(rgb.transpose(1, 0, 2)[::-1], lim_h)
    if not any((topo, base, esq, dir_)):
        return img
    m = lambda n: n + 1 if n else 0   # +1 px para não sobrar fio da borda
    caixa = (round(m(esq) / esc), round(m(topo) / esc),
             round((w - m(dir_)) / esc), round((h - m(base)) / esc))
    return img.crop(caixa)


# ---------------------------------------------------------------- saliência
def _residuo_espectral(cinza: np.ndarray) -> np.ndarray:
    """Saliência por resíduo espectral (Hou & Zhang 2007), só numpy."""
    pequeno = np.asarray(Image.fromarray(cinza).resize((64, 64), Image.BILINEAR),
                         dtype=np.float32)
    f = np.fft.fft2(pequeno)
    log_amp = np.log(np.abs(f) + 1e-8)
    fase = np.angle(f)
    k = np.ones((3, 3), np.float32) / 9
    media = _convolver(log_amp, k)
    sal = np.abs(np.fft.ifft2(np.exp(log_amp - media + 1j * fase))) ** 2
    sal = np.asarray(Image.fromarray(sal.astype(np.float32)).resize(
        (cinza.shape[1], cinza.shape[0]), Image.BILINEAR))
    return sal


def _convolver(a: np.ndarray, k: np.ndarray) -> np.ndarray:
    p = np.pad(a, 1, mode="wrap")
    out = np.zeros_like(a)
    for dy in range(3):
        for dx in range(3):
            out += k[dy, dx] * p[dy:dy + a.shape[0], dx:dx + a.shape[1]]
    return out


def _normalizar(m: np.ndarray) -> np.ndarray:
    m = m.astype(np.float32)
    mn, mx = float(m.min()), float(m.max())
    return (m - mn) / (mx - mn) if mx - mn > 1e-9 else np.zeros_like(m)


def mapa_saliencia(rgb: np.ndarray) -> np.ndarray:
    cinza = np.asarray(Image.fromarray(rgb).convert("L"))
    mapas = []
    if cv2 is not None and hasattr(cv2, "saliency"):
        bgr = rgb[:, :, ::-1].copy()
        for criar in (cv2.saliency.StaticSaliencySpectralResidual_create,
                      cv2.saliency.StaticSaliencyFineGrained_create):
            try:
                ok, m = criar().computeSaliency(bgr)
                if ok:
                    mapas.append(_normalizar(m))
            except cv2.error as e:
                log.debug("Saliência OpenCV falhou: %s", e)
    if not mapas:
        mapas.append(_normalizar(_residuo_espectral(cinza)))
    m = sum(mapas) / len(mapas)
    if cv2 is not None:
        sigma = max(rgb.shape[:2]) / 40
        m = cv2.GaussianBlur(m, (0, 0), sigma)
    return _normalizar(m)


_local = threading.local()


def _cascatas():
    """Um conjunto de classificadores por thread (o CascadeClassifier não é thread-safe)."""
    cascatas = getattr(_local, "cascatas", None)
    if cascatas is None:
        cascatas = []
        if cv2 is not None:
            for nome in ("haarcascade_frontalface_default.xml", "haarcascade_profileface.xml"):
                c = cv2.CascadeClassifier(cv2.data.haarcascades + nome)
                if not c.empty():
                    cascatas.append(c)
        _local.cascatas = cascatas
    return cascatas


def detectar_cabecas(rgb: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Caixas de cabeça (rosto ampliado) em coordenadas da imagem de análise."""
    if cv2 is None:
        return []
    cinza = cv2.equalizeHist(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
    h, w = cinza.shape
    minimo = max(12, int(min(h, w) * 0.035))
    caixas = []
    for c in _cascatas():
        for img, espelho in ((cinza, False), (cv2.flip(cinza, 1), True)):
            for (x, y, fw, fh) in c.detectMultiScale(img, scaleFactor=1.1, minNeighbors=6,
                                                      minSize=(minimo, minimo)):
                if espelho:
                    x = w - x - fw
                caixas.append((x, y, fw, fh))
    cabecas = []
    for (x, y, fw, fh) in caixas:
        x0 = max(0, int(x - 0.35 * fw))
        x1 = min(w, int(x + 1.35 * fw))
        y0 = max(0, int(y - 0.7 * fh))      # cabelo, chapéu
        y1 = min(h, int(y + 1.35 * fh))     # queixo, pescoço
        cabecas.append((x0, y0, x1, y1))
    return _unir_sobrepostas(cabecas)


def _unir_sobrepostas(caixas):
    caixas = sorted(caixas)
    unidas: list[list[int]] = []
    for c in caixas:
        for u in unidas:
            if c[0] < u[2] and c[2] > u[0] and c[1] < u[3] and c[3] > u[1]:
                u[0], u[1] = min(u[0], c[0]), min(u[1], c[1])
                u[2], u[3] = max(u[2], c[2]), max(u[3], c[3])
                break
        else:
            unidas.append(list(c))
    return [tuple(u) for u in unidas]


def escolher_corte(img: Image.Image, proporcao_alvo: float = 16 / 9,
                   usar_rostos: bool = True, peso_centro: float = 0.15) -> ResultadoCorte:
    W, H = img.size
    r = W / H
    if abs(r - proporcao_alvo) < 0.005:
        return ResultadoCorte((0, 0, W, H), "sem corte", [])

    escala = 640 / max(W, H)
    analise = img.resize((max(1, round(W * escala)), max(1, round(H * escala))),
                         Image.BILINEAR) if escala < 1 else img
    escala = analise.size[0] / W
    rgb = np.asarray(analise.convert("RGB"))
    h, w = rgb.shape[:2]

    try:
        importancia = mapa_saliencia(rgb)
    except Exception as e:  # nunca deixar a análise derrubar o lote
        log.warning("Saliência indisponível (%s); usando corte central", e)
        importancia = None

    cabecas = []
    if usar_rostos:
        try:
            cabecas = detectar_cabecas(rgb)
        except Exception as e:
            log.warning("Detecção de rostos falhou (%s); seguindo só com saliência", e)
    metodo = "saliencia" if importancia is not None else "centro"
    contraste = float(np.asarray(analise.convert("L"), dtype=np.float32).std())
    if importancia is None or contraste < 3 or float(importancia.std()) < 0.02:
        importancia = np.zeros((h, w), np.float32)
        metodo = "centro"
    if cabecas:
        importancia = importancia.copy()
        for (x0, y0, x1, y1) in cabecas:
            importancia[y0:y1, x0:x1] += 3.0
        metodo = "saliencia+rostos" if metodo != "centro" else "rostos"

    corta_altura = r < proporcao_alvo
    if corta_altura:
        janela = min(h, round(w / proporcao_alvo))
        perfil = importancia.sum(axis=1)
        intervalos = [(c[1], c[3]) for c in cabecas]
        tamanho = h
    else:
        janela = min(w, round(h * proporcao_alvo))
        perfil = importancia.sum(axis=0)
        intervalos = [(c[0], c[2]) for c in cabecas]
        tamanho = w

    pos = _melhor_posicao(perfil, janela, tamanho, intervalos, peso_centro)
    cortadas = sum(1 for (a, b) in intervalos if a < pos or b > pos + janela)

    # Converte para coordenadas originais mantendo exatamente 16:9.
    if corta_altura:
        alt = round(W / proporcao_alvo)
        y0 = min(max(0, round(pos / escala)), H - alt)
        caixa = (0, y0, W, y0 + alt)
    else:
        larg = round(H * proporcao_alvo)
        x0 = min(max(0, round(pos / escala)), W - larg)
        caixa = (x0, 0, x0 + larg, H)
    rostos = [tuple(round(v / escala) for v in c) for c in cabecas]
    return ResultadoCorte(caixa, metodo, rostos, cortadas)


def _melhor_posicao(perfil: np.ndarray, janela: int, tamanho: int,
                    intervalos: list[tuple[int, int]], peso_centro: float) -> int:
    folga = tamanho - janela
    if folga <= 0:
        return 0
    centro = folga / 2
    acum = np.concatenate([[0.0], np.cumsum(perfil)])
    total = float(acum[-1]) or 1.0
    melhor, melhor_chave = round(centro), None
    for p in range(folga + 1):
        inteiras = sum(1 for (a, b) in intervalos if a >= p and b <= p + janela)
        massa = (acum[p + janela] - acum[p]) / total
        bonus_centro = peso_centro * (1 - abs(p - centro) / max(centro, 1))
        chave = (inteiras, massa + bonus_centro)
        if melhor_chave is None or chave > melhor_chave:
            melhor, melhor_chave = p, chave
    return melhor


# ---------------------------------------------------------------- saída
def recortar_e_redimensionar(img: Image.Image, caixa, tamanho=(3840, 2160)) -> Image.Image:
    return img.crop(caixa).resize(tamanho, Image.LANCZOS, reducing_gap=3.0)


def jpeg_bytes(img: Image.Image, qualidade: int = 92) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=qualidade, optimize=True, icc_profile=_SRGB_BYTES)
    return buf.getvalue()


def miniatura_revisao(img: Image.Image, corte: ResultadoCorte, largura: int = 480) -> Image.Image:
    """Miniatura do original com o corte (vermelho) e as cabeças (amarelo)."""
    W, H = img.size
    esc = largura / W
    mini = img.resize((largura, max(1, round(H * esc))), Image.BILINEAR).convert("RGB")
    # escurece o que fica de fora
    sombra = Image.new("L", mini.size, 110)
    x0, y0, x1, y1 = (round(v * esc) for v in corte.caixa)
    ImageDraw.Draw(sombra).rectangle((x0, y0, x1, y1), fill=0)
    mini = Image.composite(Image.new("RGB", mini.size, (0, 0, 0)), mini, sombra)
    d = ImageDraw.Draw(mini)
    d.rectangle((x0, y0, x1 - 1, y1 - 1), outline=(230, 40, 40), width=3)
    for (a, b, c, e) in corte.rostos:
        d.rectangle(tuple(round(v * esc) for v in (a, b, c, e)), outline=(255, 210, 0), width=2)
    return mini


def hash_perceptual(img: Image.Image) -> str:
    import imagehash
    return str(imagehash.phash(img.convert("RGB"), hash_size=8))


def distancia_hash(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")
