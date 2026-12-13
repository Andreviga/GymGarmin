# Configura o envio ao Google Drive para o workflow "Acervo The Frame".
#
# Uso (PowerShell, sem precisar baixar o repositorio):
#   irm https://raw.githubusercontent.com/Andreviga/GymGarmin/HEAD/acervo_frame/configurar_nuvem.ps1 | iex
#
# O que faz:
#   1. instala o rclone, se faltar;
#   2. cria o remoto "gdrive" com acesso so aos arquivos que o rclone criar
#      (abre o navegador para voce entrar na conta Google);
#   3. guarda a configuracao no secret RCLONE_CONF do GitHub: sozinho, se o
#      GitHub CLI estiver instalado e logado; senao copia para a area de
#      transferencia e abre a pagina do secret para voce colar.

# "Continue": no Windows PowerShell 5.1, "Stop" transforma qualquer linha em
# stderr de programas externos (rclone, gh) em erro fatal. Os erros reais sao
# conferidos pelo $LASTEXITCODE.
$ErrorActionPreference = "Continue"
$Repositorio = "Andreviga/GymGarmin"
$Remoto = "gdrive"
$Workflow = "acervo-the-frame.yml"

function Passo($texto) { Write-Host ""; Write-Host "==> $texto" -ForegroundColor Cyan }

function Atualizar-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}

function Achar-Rclone {
    $cmd = Get-Command rclone -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $local = Join-Path $env:LOCALAPPDATA "rclone\rclone.exe"
    if (Test-Path $local) { return $local }
    return $null
}

function Instalar-Rclone {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        winget install --id Rclone.Rclone -e --silent --accept-package-agreements --accept-source-agreements | Out-Host
        Atualizar-Path
        $exe = Achar-Rclone
        if ($exe) { return $exe }
    }
    # Sem winget (ou se falhou): baixa o zip oficial para a pasta do usuario.
    $zip = Join-Path $env:TEMP "rclone.zip"
    $tmp = Join-Path $env:TEMP "rclone-extraido"
    Invoke-WebRequest "https://downloads.rclone.org/rclone-current-windows-amd64.zip" -OutFile $zip -UseBasicParsing -ErrorAction Stop
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive $zip -DestinationPath $tmp -ErrorAction Stop
    $destino = Join-Path $env:LOCALAPPDATA "rclone"
    New-Item -ItemType Directory -Force -Path $destino | Out-Null
    Get-ChildItem $tmp -Recurse -Filter rclone.exe | Select-Object -First 1 |
        Copy-Item -Destination (Join-Path $destino "rclone.exe") -Force
    Remove-Item $zip, $tmp -Recurse -Force
    return (Join-Path $destino "rclone.exe")
}

try {
    Passo "1/3 rclone"
    $rclone = Achar-Rclone
    if (-not $rclone) {
        Write-Host "Instalando o rclone..."
        $rclone = Instalar-Rclone
    }
    Write-Host "Usando $rclone"

    Passo "2/3 Acesso ao Google Drive"
    $remotos = & $rclone listremotes
    if ($remotos -contains "${Remoto}:") {
        Write-Host "O remoto '$Remoto' ja existe; testando o acesso..."
    } else {
        Write-Host "Vai abrir o navegador: entre na sua conta Google e clique em Permitir."
        Write-Host "(O acesso vale so para os arquivos que o proprio rclone criar no seu Drive.)"
        & $rclone config create $Remoto drive scope=drive.file config_is_local=true | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "O rclone nao conseguiu criar o remoto." }
    }
    & $rclone lsd "${Remoto}:" --max-depth 1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "O rclone nao acessou o Drive. Rode 'rclone config reconnect ${Remoto}:' e depois este script de novo."
    }
    Write-Host "Acesso ao Drive OK." -ForegroundColor Green

    $conf = (& $rclone config show $Remoto | Out-String).Trim()
    if (-not $conf.StartsWith("[$Remoto]")) { $conf = "[$Remoto]`n$conf" }

    Passo "3/3 Secret RCLONE_CONF no GitHub"
    $gh = Get-Command gh -ErrorAction SilentlyContinue
    $gravado = $false
    if ($gh) {
        & gh auth status *> $null
        if ($LASTEXITCODE -eq 0) {
            $conf | & gh secret set RCLONE_CONF --repo $Repositorio
            if ($LASTEXITCODE -eq 0) { $gravado = $true }
        }
    }

    if ($gravado) {
        Write-Host "Secret gravado pelo GitHub CLI." -ForegroundColor Green
        $resp = Read-Host "Disparar agora o workflow no modo teste? (s/n)"
        if ($resp -match '^[sS]') {
            & gh workflow run $Workflow --repo $Repositorio -f modo=teste
            Write-Host "Disparado. Acompanhe em https://github.com/$Repositorio/actions"
        }
    } else {
        Set-Clipboard -Value $conf
        Write-Host "A configuracao foi copiada para a area de transferencia." -ForegroundColor Green
        Write-Host "Na pagina que vai abrir:"
        Write-Host "  Name:   RCLONE_CONF"
        Write-Host "  Secret: Ctrl+V"
        Write-Host "  e clique em 'Add secret'."
        Start-Process "https://github.com/$Repositorio/settings/secrets/actions/new"
        Write-Host ""
        Write-Host "Depois: https://github.com/$Repositorio/actions/workflows/$Workflow -> Run workflow -> teste"
    }
    Write-Host ""
    Write-Host "Pronto. Nao cole essa configuracao em nenhum outro lugar: ela da acesso ao seu Drive." -ForegroundColor Yellow
}
catch {
    Write-Host ""
    Write-Host "Erro: $($_.Exception.Message)" -ForegroundColor Red
}
