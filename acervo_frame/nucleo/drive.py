"""Envio ao Google Drive: via rclone ou via pasta do Google Drive para computador."""
from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

log = logging.getLogger("acervo.drive")


class ErroDrive(Exception):
    pass


def enviar(cfg: dict, pasta_acervo: Path, remover: list[str]) -> list[str]:
    """Envia só arquivos novos. Devolve a lista de remoções que ficaram pendentes."""
    modo = cfg.get("modo", "rclone")
    destino = cfg.get("pasta", "The Frame/Acervo")
    if modo == "rclone":
        return _rclone(cfg.get("remoto", "gdrive"), destino, pasta_acervo, remover)
    if modo == "pasta":
        base = Path(cfg.get("pasta_local", ""))
        if not cfg.get("pasta_local") or not base.exists():
            raise ErroDrive(f"drive.pasta_local não encontrada: {base} (ex.: G:/Meu Drive)")
        return _pasta(base / destino, pasta_acervo, remover)
    raise ErroDrive(f"drive.modo desconhecido: {modo!r} (use 'rclone' ou 'pasta')")


def _rclone(remoto: str, destino: str, origem: Path, remover: list[str]) -> list[str]:
    exe = shutil.which("rclone")
    if not exe:
        raise ErroDrive("rclone não encontrado. Instale (winget install Rclone.Rclone) e "
                        "configure o remoto conforme o README, ou use drive.modo: pasta.")
    remotos = subprocess.run([exe, "listremotes"], capture_output=True, text=True).stdout
    if f"{remoto}:" not in remotos.split():
        raise ErroDrive(f"Remoto '{remoto}:' não configurado no rclone. Rode 'rclone config' "
                        "(passo a passo no README).")
    alvo = f"{remoto}:{destino}"
    pendentes = []
    for rel in remover:
        r = subprocess.run([exe, "deletefile", f"{alvo}/{rel}"], capture_output=True, text=True)
        if r.returncode != 0 and "not found" not in (r.stderr or "").lower():
            log.warning("Não consegui apagar %s no Drive: %s", rel, r.stderr.strip())
            pendentes.append(rel)
    cmd = [exe, "copy", str(origem), alvo, "--ignore-existing", "--transfers", "4",
           "--progress", "--stats-one-line", "--include", "*.jpg"]
    log.info("Enviando para %s …", alvo)
    r = subprocess.run(cmd)
    if r.returncode != 0:
        raise ErroDrive(f"rclone terminou com código {r.returncode}")
    log.info("Envio ao Drive concluído.")
    return pendentes


def _pasta(destino: Path, origem: Path, remover: list[str]) -> list[str]:
    for rel in remover:
        (destino / rel).unlink(missing_ok=True)
    novos = 0
    for arq in origem.rglob("*.jpg"):
        alvo = destino / arq.relative_to(origem)
        if not alvo.exists():
            alvo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(arq, alvo)
            novos += 1
    log.info("%d arquivo(s) novo(s) copiados para %s", novos, destino)
    return []
