"""Monta um acervo de obras em domínio público para o Modo Arte da Samsung The Frame.

Uso rápido:
    python acervo.py --teste            # 10 obras por fonte, para validar corte e filtro
    python acervo.py                    # lote completo conforme config.yaml
    python acervo.py --fontes artic     # só uma fonte
    python acervo.py --listar           # só consulta as APIs e mostra candidatos
    python acervo.py --enviar           # só envia ao Google Drive o que já foi baixado
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))

import yaml  # noqa: E402

import fontes  # noqa: E402
from nucleo import drive  # noqa: E402
from nucleo.pipeline import Acervo  # noqa: E402


def configurar_log(pasta: Path, detalhado: bool) -> None:
    pasta.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S")
    tela = logging.StreamHandler()
    tela.setLevel(logging.DEBUG if detalhado else logging.INFO)
    tela.setFormatter(fmt)
    arq = logging.FileHandler(pasta / "acervo.log", encoding="utf-8")
    arq.setLevel(logging.DEBUG)
    arq.setFormatter(fmt)
    raiz = logging.getLogger()
    raiz.setLevel(logging.DEBUG)
    raiz.handlers[:] = [tela, arq]
    for ruidoso in ("urllib3", "PIL"):
        logging.getLogger(ruidoso).setLevel(logging.WARNING)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--config", default=str(RAIZ / "config.yaml"))
    p.add_argument("--teste", action="store_true", help="baixa só 10 obras por fonte")
    p.add_argument("--quantidade", type=int, help="obras por fonte nesta execução")
    p.add_argument("--fontes", help="lista separada por vírgula (padrão: as ativas no config)")
    p.add_argument("--listar", action="store_true", help="só lista candidatos, sem baixar")
    p.add_argument("--enviar", action="store_true", help="só envia ao Drive")
    p.add_argument("--sem-enviar", action="store_true", help="não envia ao Drive no final")
    p.add_argument("--folha", action="store_true", help="só regenera a folha de contato")
    p.add_argument("-v", "--detalhado", action="store_true", help="log detalhado na tela")
    a = p.parse_args(argv)

    cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))
    acervo = Acervo(cfg, RAIZ)
    configurar_log(acervo.saida, a.detalhado)
    log = logging.getLogger("acervo")

    if a.enviar:
        return enviar(cfg, acervo, log)
    if a.folha:
        for f in acervo.folha_contato():
            log.info("Folha de contato: %s", f)
        return 0

    fcfg = cfg.get("fontes", {})
    nomes = [n.strip() for n in a.fontes.split(",")] if a.fontes else \
        [n for n in fontes.DISPONIVEIS if fcfg.get(n, {}).get("ativo")]
    for n in nomes:
        fontes.carregar(n)   # valida nomes cedo

    meta = int(cfg.get("meta_total", 400))
    if a.teste or a.quantidade:
        q = a.quantidade or 10
        # quota acumulada: o que já existe da fonte + q novas
        quotas = {n: q + sum(1 for l in acervo.catalogo.linhas.values() if l["fonte"] == n)
                  for n in nomes}
        alvo = len(acervo.catalogo.linhas) + q * len(nomes)
    else:
        quotas = {n: int(fcfg.get(n, {}).get("quantidade", 100)) for n in nomes}
        alvo = min(meta, sum(quotas.values()) + sum(
            1 for l in acervo.catalogo.linhas.values() if l["fonte"] not in quotas))

    if a.listar:
        for n in nomes:
            obras = acervo.coletar(n, a.quantidade or 10)
            print(f"\n== {fontes.carregar(n).MUSEU}: {len(obras)} candidatos")
            for o in obras:
                r = o.proporcao_estimada()
                motivo = acervo.filtro.motivo(o)
                print(f"  {'EXCLUÍDA ' + motivo if motivo else 'ok':<30} "
                      f"[{acervo.classif.categoria(o):<14}] {o.artista[:28]:<28} | {o.titulo[:60]}"
                      f" ({o.ano}) {'%.2f' % r if r else ''}")
        return 0

    log.info("Fontes: %s | quotas: %s | meta desta execução: %d obras", ", ".join(nomes), quotas, alvo)
    try:
        acervo.executar(quotas, alvo)
    except KeyboardInterrupt:
        log.warning("Interrompido. O progresso foi salvo; rode de novo para continuar.")
        acervo.catalogo.salvar()
        return 130
    folhas = acervo.folha_contato()
    log.info("\n%s", acervo.resumo())
    for f in folhas:
        log.info("Folha de contato: %s", f)
    log.info("Catálogo: %s | Excluídas pelo filtro: %s", acervo.catalogo.arq, acervo.catalogo.arq_excl)

    if not a.sem_enviar and cfg.get("drive", {}).get("ativo"):
        return enviar(cfg, acervo, log)
    return 0


def enviar(cfg: dict, acervo: Acervo, log: logging.Logger) -> int:
    pend = [r[len("Acervo/"):] if r.startswith("Acervo/") else r
            for r in acervo.catalogo.estado.get("remover_no_drive", [])]
    try:
        restantes = drive.enviar(cfg.get("drive", {}), acervo.pasta_acervo, pend)
    except drive.ErroDrive as e:
        log.error("Google Drive: %s", e)
        return 2
    acervo.catalogo.estado["remover_no_drive"] = [f"Acervo/{r}" for r in restantes]
    acervo.catalogo.salvar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
