# Acervo para a Samsung The Frame

Monta um acervo de obras de arte em **domínio público / CC0** para o Modo Arte da
The Frame 43" (4K, 16:9). Ele busca os destaques de museus, descarta obras
verticais, corta em **3840×2160** sem cortar cabeças nem o assunto principal,
filtra conteúdo impróprio para a sala, organiza por estilo e envia para o
Google Drive, na pasta **The Frame/Acervo**.

> **Sem instalar nada:** dá para rodar tudo na nuvem pelo GitHub Actions, com um
> botão no GitHub (inclusive pelo app do celular). Veja
> [Rodar na nuvem](#rodar-na-nuvem-github-actions). As instruções abaixo são para
> rodar no próprio notebook.

## Instalação (Windows, uma vez só)

1. Instale o **Python 3.12+** em <https://www.python.org/downloads/> e marque
   *"Add python.exe to PATH"*.
2. Abra o **PowerShell** na pasta `acervo_frame` e rode:

   ```powershell
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. Configure o envio ao Google Drive. Há duas opções (veja abaixo); a mais simples é o **rclone**.

## Uso

```powershell
.venv\Scripts\activate
python acervo.py --teste         # 1ª vez: 10 obras por fonte, para conferir corte e filtro
python acervo.py                 # lote completo (meta em config.yaml, padrão 400)
```

Depois de cada execução, confira:

| Arquivo | Para quê |
|---|---|
| `saida/contact_sheet.jpg` | Miniaturas de tudo. O **retângulo vermelho** é o corte que vai para a TV e os **amarelos** são os rostos protegidos. |
| `saida/catalogo.csv` | Museu, artista, título, ano, categoria, link, licença e resolução original. Abre no Excel. |
| `saida/excluidas.csv` | Obras barradas pelo filtro, com o motivo. |
| `saida/acervo.log` | Log detalhado. Erros de rede aparecem com o status HTTP. |
| `saida/Acervo/<Categoria>/` | As imagens prontas: `Artista - Título (ano).jpg`. |

Outros comandos:

```powershell
python acervo.py --fontes artic,met     # só algumas fontes
python acervo.py --quantidade 30        # +30 obras por fonte nesta execução
python acervo.py --listar               # só consulta as APIs e mostra o que viria (não baixa)
python acervo.py --sem-enviar           # não envia ao Drive no final
python acervo.py --enviar               # só envia ao Drive
python acervo.py --folha                # só refaz a folha de contato
```

**A primeira execução completa demora** (de 30 a 60 minutos): o Met não tem mais
busca, então o programa consulta obra por obra (~15 por segundo), e o Rijksmuseum
tem ~5 mil registros. Tudo fica em cache por 30 dias, e as execuções seguintes
levam poucos minutos.

O programa **retoma de onde parou**. O que já existe é pulado e as consultas às
APIs ficam em cache (`.cache/`), então pode interromper com Ctrl+C e rodar de
novo. Para tirar uma obra de que não gostou, apague o arquivo em `saida/Acervo`:
ela sai do catálogo e não volta.

## Google Drive

### Opção A: rclone (recomendado)

1. Instale: `winget install Rclone.Rclone` e feche e reabra o PowerShell.
2. Rode `rclone config` e responda:
   - `n` (novo remoto), nome: **gdrive**
   - Storage: **drive** (Google Drive)
   - `client_id` e `client_secret`: Enter (deixe em branco)
   - scope: **1** (acesso completo)
   - `service_account_file`: Enter. *Edit advanced config?* `n`. *Use web browser?* `y`
   - O navegador abre: entre na sua conta Google e autorize.
   - *Shared Drive?* `n`. Depois `y` para confirmar e `q` para sair.
3. Teste: `rclone lsd gdrive:` lista suas pastas.

O programa usa `rclone copy --ignore-existing`, ou seja, **só envia arquivos
novos**. Se uma obra foi trocada por uma versão maior de outro museu, a antiga
é apagada também no Drive.

### Opção B: pasta do Google Drive para computador

Se você usa o app *Google Drive para computador*, troque no `config.yaml`:

```yaml
drive:
  modo: pasta
  pasta_local: "G:/Meu Drive"     # a letra/caminho do seu Drive
```

### Da pasta para a TV

No celular, abra o Google Drive, entre em **The Frame/Acervo/<categoria>**,
baixe as imagens e envie para a TV pelo **SmartThings** (Modo Arte → Adicionar
suas fotos).

## Rodar na nuvem (GitHub Actions)

O repositório traz o workflow `.github/workflows/acervo-the-frame.yml`. Ele
instala tudo num servidor do GitHub, monta o acervo e envia ao seu Drive.
Repositório público não paga nada; cada execução pode durar até 5 horas.

**Configuração (uma vez só, 2 minutos):**

No Windows, abra o **PowerShell** e cole esta linha:

```powershell
irm https://raw.githubusercontent.com/Andreviga/GymGarmin/HEAD/acervo_frame/configurar_nuvem.ps1 | iex
```

O script `configurar_nuvem.ps1`:
1. instala o rclone, se faltar;
2. abre o navegador para você entrar na conta Google e clicar em **Permitir**.
   O acesso vale só para os arquivos que o próprio rclone criar no seu Drive
   (escopo `drive.file`), não para o resto;
3. copia a configuração e abre a página do GitHub para criar o secret: em
   **Name** digite `RCLONE_CONF`, em **Secret** aperte **Ctrl+V** e clique em
   **Add secret**. Se o GitHub CLI (`gh`) estiver instalado e logado, o script
   grava o secret sozinho e já oferece disparar o teste.

O secret fica criptografado e não aparece no código nem nos logs. Se a pasta
"The Frame" já existir no seu Drive, apague-a antes: o rclone cria a dele.

<details><summary>Fazer à mão, sem o script</summary>

1. `winget install Rclone.Rclone`
2. `rclone config create gdrive drive scope=drive.file` (abre o navegador)
3. `rclone config show gdrive` e copie o que aparecer
4. No GitHub: **Settings → Secrets and variables → Actions → New repository
   secret**, nome `RCLONE_CONF`, valor colado.
</details>

**Uso:**

- No GitHub, vá em **Actions → Acervo The Frame → Run workflow**, escolha
  `teste` (10 obras por fonte a cada execução) ou `completo`, e clique em **Run**.
- Ao terminar, no seu Drive:
  - `The Frame/Acervo/<categoria>/` tem as imagens prontas para a TV;
  - `The Frame/Controle/` tem `contact_sheet.jpg`, `catalogo.csv`, `excluidas.csv` e o log.
- **Para tirar uma obra, apague a imagem no Drive** (até pelo celular). Na
  próxima execução ela é registrada como rejeitada, não volta, e o programa
  completa a quota com outra.
- O Drive é a memória entre execuções; o cache das consultas fica no próprio GitHub.

Os servidores do GitHub usam IPs compartilhados, e alguns museus limitam esse
tipo de IP: o Met com 403, a Wikimedia com 429, e às vezes o Art Institute. O
programa espera e segue em frente. Se uma quota não fechar, rode de novo mais tarde.

## Configuração (`config.yaml`)

- `meta_total`: tamanho do acervo (300 a 500 é um bom número).
- `fontes.<museu>.ativo / quantidade`: liga e desliga cada museu e define sua quota.
- `imagem.proporcao_minima`: 1.25 por padrão; mais alto deixa menos corte.
- `curadoria`: no máximo ~10% do acervo para um mesmo artista e no máximo 40%
  numa categoria ou 50% num século. Duplicatas entre museus são removidas por
  artista + título e por hash perceptual da imagem, e fica a versão de maior resolução.
- `categorias`: palavras, artistas e origens de cada pasta. Estilos com
  `prioridade: true` (Japonês, Natureza-morta, Impressionismo) vencem; entre os
  assuntos (Mar, Cidades, Paisagens) vence o que tiver mais evidência no título e nas tags.
  Há um exemplo comentado de pasta **Brasil**.

## Filtro de conteúdo

- `filtros.txt`: uma palavra ou expressão por linha (nudez, guerra, morte, caça…),
  em várias línguas. Vale palavra inteira, sem diferença de acento ou plural.
  Linhas com `!` são exceções (ex.: `!dead tree` deixa passar "paisagem com árvore morta").
- Para **recuperar** uma obra excluída, copie a coluna `chave` de
  `saida/excluidas.csv` para `recuperar.txt` e rode de novo.
- O filtro olha título, tags e assuntos dos museus e, quando há, o que a obra
  retrata segundo o Wikidata. Nenhum filtro por palavras é perfeito: dê uma olhada
  na folha de contato antes de mandar para a TV.

## Fontes

Todas são APIs oficiais, IIIF ou datasets publicados. Só entram obras em domínio
público ou CC0, com a licença conferida obra a obra.

| Fonte | Como | Destaques | Situação (dez/2026) |
|---|---|---|---|
| Art Institute of Chicago | API + IIIF (header `AIC-User-Agent`) | `is_boosted` | ✅ testado |
| Metropolitan Museum | `/objects` + `/objects/{id}` (o `/search` responde 410) | `isHighlight` | ✅ testado (acima de ~15 req/s o Met responde 403; o programa espera e tenta de novo) |
| Cleveland Museum of Art | Open Access API | `is_highlight` | ✅ testado |
| National Gallery of Art (EUA) | dataset no GitHub + IIIF | popularidade no Wikidata | ✅ testado |
| Rijksmuseum | Data Services (Linked Art) + IIIF, sem chave | popularidade no Wikidata | ✅ testado |
| Wikimedia Commons | categorias (paisagens brasileiras do séc. XIX etc.), licença lida pela API | uso em páginas da Wikipédia | ✅ testado (usa as miniaturas padrão de 3840/1920 px, como a Wikimedia pede; se aparecer HTTP 429, preencha `contato` em `fontes.wikimedia`) |
| SMK (Dinamarca) | API aberta, sem chave | — | ⚠️ implementado, mas não consegui testar daqui. Ligue em `config.yaml` (`smk: ativo: true`) e teste |

Avaliadas e deixadas de fora por ora: **Harvard** (exige chave e proíbe guardar
imagens), **Europeana** e **Smithsonian** (exigem chave; a busca de teste do
Smithsonian não trouxe resultados), **Paris Musées** (exige token de conta),
**Brasiliana Iconográfica** (sem API aberta; as paisagens brasileiras vêm do
Commons), **Mia** (imagens abertas só com 800 px) e **LACMA** (API desativada).
Nationalmuseum (Suécia), Belvedere e outros museus europeus aparecem no Commons.
Para incluir mais, acrescente categorias em `fontes.wikimedia.categorias`.

## Para quem for mexer no código

- Cada fonte é um módulo em `fontes/<museu>.py` com `listar_destaques(ctx)`, que
  devolve obras padronizadas (`nucleo/modelo.py`).
- `nucleo/imagem.py`: aparo de bordas, corte por saliência (OpenCV) + rostos (Haar)
  e saída sRGB.
- `nucleo/pipeline.py`: filtro, deduplicação, equilíbrio, download e catálogo.
- Testes: `pip install pytest` e depois `python -m pytest tests`.
