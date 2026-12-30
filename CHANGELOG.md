# Histórico de versões

Ricardo Peres Freoa | Stocche Forbes Advogados

## 3.5.1 (30/12/2026)

Sem `--structure`, a saída não muda.

- **Sumário que virava título.** A 3.5.0 tomava por título o item de sumário partido em blocos, quando o primeiro não terminava em preposição ou conjunção, e o de página em romano. Agora a folha decide: se diz "SUMÁRIO" ou "ÍNDICE", nada logo acima de pontilhado é título, salvo o próprio nome; se traz capítulo ou seção com pontilhado e página na mesma linha, a regra vale para divisão e item numerado. Fora delas, vale a frase partida ("E SEDE …"). No esquema 2, `--structure` passa a decidir sozinho os títulos: antes, um segundo critério podia promover o que ele recusara.
- **Rótulo de tabela partido.** Na tabela sem fios, "Caixa e" / "Equivalentes de caixa" continua em duas linhas, mas a página recebe o aviso `pdf_table_split_label_need_review` e o resultado sai `partial`. Só há aviso quando o texto mostra a ligação.
- **Instalador do Windows.** A barra de progresso do PowerShell 5.1, que travava o download, foi desligada. Os downloads e a consulta à API passam a ter prazo de resposta e até seis tentativas em falha de rede ou servidor sobrecarregado; esgotadas, o código de saída é 1.
- **Limites conhecidos.** Item de sumário isolado, sem ligação no texto, tem a mesma forma de um capítulo seguido de campo pontilhado e ainda pode virar título. Rótulo partido sem ligação ("Instrumentos financeiros" / "Derivativos") não gera aviso.

## 3.5.0 (28/12/2026)

Só na opção `--structure`; sem ela, a saída não muda.

- **Nome de cláusula em destaque.** O nome que abre o parágrafo ("2.9. Condições Suspensivas. A consumação…", "MESA: …") sai em negrito, na mesma linha do texto, sem virar título. No `document.json`, é bloco próprio, com `details.run_in_heading`; no modelo v2, `run_in_heading: true`. As marcas `**` ficam fora do intervalo do bloco, como o `#` dos títulos. Decide por letra e vocabulário: nome apenas sublinhado é reconhecido pelo texto, não pelo traço.
- **Títulos sem negrito.** "CAPÍTULO I" e o nome que o segue, "RELATÓRIO", "VOTO" e as rubricas de ata sozinhas na linha ("PRESENTES:") passam a título. Capítulo, seção e item seguidos deixam de ser tomados por sumário.
- **Deixam de ser título** o marcador sem texto ("(iii)"), a função de quem assina ("Presidente"), "Total" e "Saldo", o texto todo entre parênteses e a fala em julgamento ("O EXMO. SR. MINISTRO …:").
- **Tabela numérica sem fios**, com rótulo longo na primeira coluna ou linhas mais espaçadas, como em demonstração financeira. Tabela deduzida só do alinhamento é recusada quando não substitui exatamente o texto; antes, tabela e texto saíam repetidos, com aviso.
- **Parágrafo muito longo.** A junção de linhas passa a custar o proporcional ao texto, com a mesma saída (vale também sem a opção).
- **Medição.** 48 páginas de 24 documentos públicos brasileiros não usados no desenvolvimento, anotadas antes, medidas uma vez. Nome de cláusula: 15 de 18 reconhecidos, nenhum indevido. Títulos: cobertura de 0,60 para 0,65 e precisão de 0,90 para 0,88 (F1 de 0,72 para 0,75); o erro novo, item de sumário em duas linhas, foi corrigido depois da medição, sem nova conta. Linhas de tabela certas: de 15 para 16, em 20.
- **Limites conhecidos.** Título apenas sublinhado, título no meio de um bloco que o extrator uniu ao texto e segundo nome de cláusula no mesmo bloco ainda passam. Item de sumário em blocos separados ou com página em romano pode virar título.

## 3.4.0 (27/12/2026)

- `--structure`: títulos em documento jurídico. Deixam de virar título o cabeçalho repetido, o rótulo de ficha ("Relatora:"), "Art. 11" com o texto ao lado, a linha de sumário e o texto comum de voto com muita nota de rodapé. Passam a virar o título em anexo de letra menor, em versalete, o item longo numerado em negrito, o que termina em razão social ("S.A.", "Inc.") e o de documento com muito negrito. Em 30 páginas de 15 documentos públicos brasileiros, anotadas antes da medição: precisão de 0,76 para 0,93 e cobertura de 0,47 para 0,57. Sem a opção, a saída não muda.
- Instalador: a espera por servidor de download sobrecarregado (503 e semelhantes) sobe de 50 segundos para quase 4 minutos, em seis tentativas; `install.sh` passa a repetir o download com `curl`.

## 3.3.1 (26/12/2026)

Primeira publicação da série 3.3. A tag `v3.3.0` existe, mas não gerou release nem pacote; o código é o mesmo, salvo o número da versão.

- EPUB 2 e 3 com leitor próprio (`src/traslado/epub.py`), só com a biblioteca padrão: ordem de leitura, títulos,
  listas, citações, tabelas, imagens e notas ligadas; paginação do impresso em `details.print_page`; DRM recusado.
  Nota é só a que o livro marca, na chamada ou na definição. XHTML é lido como XML; capítulo inválido é lido por
  recuperação, com o aviso `epub_markup_recovered`. Conversão de pasta passa a incluir `.epub`. `--engine legacy` mantém o caminho anterior.

## 3.2.0 (26/12/2026)

- **Títulos e tabelas de PDF no Markdown, por opção (`--structure`, ou `structure = true` no TOML).** Só em página de PDF com texto nativo; sem a opção, `document.md`, `chunks.jsonl` e `document.json` não mudam, e o módulo novo nem é carregado.
  - Títulos: linha em tamanho maior que o corpo, ou em negrito quando o negrito distingue, sai com `##` a `######`, conforme o tamanho; o nível 1 continua a ser o nome do arquivo. Título colado ao parágrafo é separado, e título quebrado em linhas é unido. Sequência de quatro ou mais "títulos" sem corpo entre eles é tratada como sumário ou lista. O `document.json` registra `level` no bloco.
  - Tabelas: além das de grade desenhada, as de linhas parciais e as sem grade com três ou mais colunas alinhadas. A primeira linha da fonte sai como cabeçalho, no lugar de `Coluna 1`, `Coluna 2`. O bloco registra a estratégia usada.
  - Medição no opendataloader-bench, com o avaliador do próprio repositório e sem contar a linha do nome do arquivo: a heurística foi ajustada em 100 PDFs e medida uma vez nos outros 100, nos quais o geral passou de 0,638 para 0,848, as tabelas de 0,436 para 0,690 e os títulos de 0 para 0,691. O corpus não é jurídico nem mede OCR.
  - Custo: em PDF nativo, a conversão leva de duas a três vezes o tempo (600 páginas: de 31 para 73 s na medição de desenvolvimento).
  - É heurística de fonte e posição, sem modelo. Limites: não alcança página de OCR, fórmula, tabela sem grade de duas colunas nem título que só se distingue pelo sentido; célula mesclada e cabeçalho de duas linhas pedem revisão. Quando a tabela não contém por inteiro o texto do bloco original, os dois ficam, com aviso, e há repetição.

## 3.1.1 (26/12/2026)

> **Errata (3.2.0).** Quando o aviso falso de `ocr_low_confidence`, descrito abaixo, era o único do documento, some a linha de revisão do topo do `document.md`. Mudam então o `markdown_sha256`, os offsets e o `chunk_id` de todos os trechos, e o limite dos primeiros pode se deslocar. O texto extraído não muda. Na validação, isso ocorreu em 4 de 80 obras.

- **Declaração de codificação que não lê os próprios bytes (HTML e XML).** Quando os bytes não são UTF-8 válido, a declaração só decide se for de codificação capaz de ler o ASCII em que ela mesma está escrita. As demais valem como declaração inválida, com o recuo estrito a Windows-1252 e o aviso `source_encoding_inferred`: `uu`, `hex`, `rot13` e semelhantes, que falhavam como `internal` (achados do fuzz noturno); `undefined`, que falhava como `malformed`; EBCDIC, que saía ilegível; `unicode_escape` e `raw_unicode_escape`, que alteravam o texto sem aviso; e, no Windows, `mbcs` e `oem`, que variam com a máquina.
- **Aspas no texto reconhecido pelo OCR.** Uma palavra iniciada por aspas fazia a leitura das notas do Tesseract engolir as linhas seguintes: a confiança da folha saía calculada sobre parte das palavras, sem aviso, e, em folha longa, a conversão inteira falhava com `field larger than field limit (131072)`. O texto reconhecido não era afetado. Agora todas as palavras contam. Mudam só a `confidence` e, quando a média cruza 0,80, o aviso `ocr_low_confidence`; se for o único aviso do documento, mudam com ele o estado parcial e a linha de revisão no topo do `document.md`.
- **Instalação do OCR no Windows: nova tentativa de download.** Uma indisponibilidade passageira do servidor (HTTP 408, 429, 500, 502, 503 ou 504) ou falha de conexão interrompia a instalação. Agora há até quatro tentativas por arquivo, com esperas de 5, 15 e 30 s. A conferência de tamanho e SHA-256 não muda.

## 3.1.0 (22/12/2026)

- **OCR de folha com tamanho declarado enorme.** PDF digitalizado que declara 1 pixel = 1 ponto (folha de cerca de 29 × 50 polegadas) passava do limite de pixels no DPI pedido, e a página ficava sem texto (`ocr_failed`). Agora o OCR roda na resolução da própria imagem, entre 9 milhões de pixels (A4 a 300 DPI) e o limite; o DPI usado fica em `metrics.ocr_dpi_reduced`, no `document.json`. As demais páginas não mudam.
- **Prazo do OCR por folha: 180 s** (era 45 s). Com a máquina carregada, folha legível perdia o texto por prazo. `--ocr-timeout` e `conversor.toml` continuam a valer.
- Modelo v2 (`--schema 2`, experimental): `pages[].route` passa a enum fechado, com os sete valores que o conversor já emitia, e o bloco de OCR com geometria ganha `line_confidence`, a nota do Tesseract por linha. O caminho padrão não muda.

## 3.0.1 (21/12/2026)

Primeira versão pública da série 3.0: reúne tudo o que consta da 3.0.0, que não foi publicada, e as correções abaixo.

### Correções

- Oito achados do fuzz noturno passam de `internal` a `malformed`: objeto de página PDF que não é dicionário (`code=4: not a dict`), erro de biblioteca do MuPDF (`code=3`, JPEG sem imagem) e imagem com dimensão ou deslocamento fora de 32 bits (`OverflowError` do Pillow). Os códigos numéricos do MuPDF valem também para as exceções `FzError*`, que não derivam de `RuntimeError`. A conversão já falhava de forma controlada; muda só o código do erro. Os oito payloads entram nas regressões automáticas.
- Interface Tk: a linha de botões volta a caber na janela de 1.024 px com escala de 200% sob o Python 3.14.11.
- `traslado web`: a recusa de requisição com corpo por ler (415, 413, 401, 403) encerra a conexão de forma ordenada; antes, o cliente podia receber conexão derrubada no lugar da resposta.

- Conversão com OCR sob Python 3.11: a pasta temporária apagada enquanto o orçamento de saída era medido podia encerrar uma conversão válida com erro `io`. Defeito herdado da 2.x; o 3.12 e os seguintes, inclusive o 3.13 da instalação gerenciada, não são atingidos.

### Desenvolvimento

- A matriz completa de `ci.yml` roda em `main`, `release/**`, pull request e despacho manual, não mais a cada push de ramo de trabalho.
- O fuzz noturno divide o tempo em quatro processos com corpus comum, para que a memória acumulada pelo harness não se confunda com defeito do conversor.

## 3.0.0 (candidata de 15/12/2026, não publicada; incorporada à 3.0.1)

O caminho padrão (`traslado convert` sem `--schema`, a interface Tk e a Biblioteca) continua no contrato da 2.x e no motor `classic`. O que é novo fica atrás de opção experimental ou só no modelo v2.

### O que entrou

- **Modelo v2** (`docs/contratos/modelo-v2.schema.json`): blocos com papéis, geometria de página, `render_map` do Markdown, seções, notas, relações e sinais de qualidade, construído sobre o `classic`. A saída `--schema 1` é projetada desse modelo no worker e conferida contra a apresentação do `classic`; divergência é erro de integridade (`internal`), sem saída publicada.
- **`traslado convert --schema 2` (experimental)**: grava `document.json` v2 enriquecido, o mesmo `document.md` do caminho padrão, `chunks-v2.jsonl` (com `--chunks`) e `LEIA-AVISOS.txt`, com `manifest.json` em `schema_version` 2. O worker valida o v2 e os chunks v2 pelas invariantes do contrato. `--schema 1` é o padrão e não muda nada. O esquema 2 pode mudar na série 3.x sem aviso.
- **Enriquecimento do v2** por módulos próprios: notas de rodapé (chamada e corpo ligados), página impressa (rótulos de `/PageLabels` do catálogo e fólios observados), mobiliário (cabeçalho, rodapé, fólio e texto girado repetido), estrutura de seções e tabelas. Falha de módulo devolve o v2 de base com o aviso `enrich_failed: <módulo>`, sem derrubar a conversão; com `--schema 2`, o arquivo sai `partial`, com o aviso no resultado e no `LEIA-AVISOS.txt`, e o código de saída é 3. Os arquivos v2 dividem com o pacote o teto `max_output_bytes`.
- **Sinais K4 a K6**, só no v2: texto nativo ilegível (`native_text_illegible_suspect`, com alfabeto deslocado), glifos de uso privado (`private_use_glyphs`), codificação trocada (`encoding_mismatch_suspect`) e diacríticos soltos (`detached_diacritics_suspect`). Não entram no `document.md`, no `chunks.jsonl` nem no `document.json` v1.
- **K2, codificação de entrada** das fontes de texto (TXT, MD, JSON, XML, CSV e HTML): BOM, UTF-8 estrito, declaração e recuo para Windows-1252, nessa ordem. Bytes UTF-8 válidos se leem sempre como UTF-8, como na 2.x, qualquer que seja a declaração; a declaração diferente fica registrada no v2 com o aviso `declared_encoding_ignored`. A declaração (`<meta charset>` ou `http-equiv` no HTML, `encoding` no XML) só decide quando os bytes não são UTF-8 válido; a que não os decodifica é ignorada, com o aviso `declared_encoding_invalid` no v2. Arquivo Windows-1252 que a 2.x recusava como `malformed` passa a converter com o aviso `source_encoding_inferred`; byte indefinido continua `malformed`.
- **K3, orientação EXIF**: imagem com marca EXIF de 2 a 8 é girada antes do OCR e do asset, com o aviso `exif_orientation_applied`.
- **Chunks v2** (`docs/contratos/chunks-v2.schema.json`): os mesmos intervalos dos chunks v1, com contexto de seção, páginas impressas confirmadas e notas ligadas; `embed_text` e chunks compostos são capacidades opcionais do emissor de teste.
- **Interface web local experimental** (`traslado web`): servidor da biblioteca padrão em 127.0.0.1, porta efêmera, token de sessão, conferência de Host, Origin e Sec-Fetch-Site e CSP sem script inline; claro e escuro pelo sistema. `traslado gui` e os atalhos continuam abrindo a interface Tk.
- Interface Tk: limite de campo com contraste de 4,1:1, foco na cor de acento, botão desabilitado legível, estados de hover e pressionado.
- `lifecycle` decomposto em pacote, sem mudança de comportamento, com caracterização gravada antes da decomposição.

### Correções

- Sobrescrita (`--overwrite`) aceita resultado anterior gravado por conversor 3.x e manifesto de esquema 2; antes, a regra só reconhecia conversor 1.x e 2.x e recusaria toda saída da própria 3.0.0.
- Fonte de texto em Windows-1252 (K2, acima): deixa de falhar como `malformed`.
- No v2, durante o ciclo: `render_map` reconhece todo branco Unicode que a renderização remove (bloco não explicável é erro de integridade); rótulos de página do catálogo com PDFDocEncoding e BOM UTF-8, rótulo vazio e `/S`, `/P` e `/St` indiretos; rótulo declarado vazio não se compara com o fólio.

### Fica para a 3.1

RapidOCR, servidor MCP, `--ocr-illegible` (roteamento a OCR por ilegibilidade, que depende de corpus de ao menos 1.000 páginas com texto de referência), motor `pymupdf2` e `omit` do mobiliário.

### Limites declarados do caminho padrão

- `document.md` e `chunks.jsonl` idênticos aos da 2.x, salvo documentos das classes A (codificação de entrada, K2) e B (orientação EXIF, K3).
- Por isso continuam os limites da 2.x: hierarquia de títulos, hífen de palavra composta na quebra de linha, parágrafos que atravessam páginas e colunas, repetição de texto no OCR, CSV separado por `;` e OCR de página muito degradada.
- No v2: página só de minúsculas com fonte de códigos +29 sai com k = −3 (a página é marcada do mesmo modo); página de siglas de três letras pode marcar até cerca de 1%; texto girado em página única não recebe papel por posição.

## 2.0.3 (19/11/2026)

- OCR fora da instalação gerenciada (Tesseract do sistema, como em servidor): a dica de `needs_ocr` no Linux passa a incluir os pacotes de cada idioma pedido (`tesseract-ocr-<código>` no Debian e Ubuntu, `tesseract-langpack-<código>` no Fedora e RHEL, `tesseract-data-<código>` no Arch, `tesseract-ocr-data-<código>` no Alpine); no openSUSE e em distribuição desconhecida, nomeia os idiomas sem inventar pacote. No macOS, `brew install tesseract tesseract-lang`. Antes, a dica mandava instalar só o pacote base, que traz no máximo inglês; como o OCR exige todos os idiomas pedidos, quem a seguia continuava com `needs_ocr` em todas as páginas escaneadas.
- `traslado doctor` acusa os idiomas padrão ausentes no Tesseract (`missing_languages` e aviso), em vez de listar os disponíveis sem conferir. O código de saída do doctor não muda. A dica do `traslado setup` continua a do pacote base, porque o setup instala os idiomas a partir do lock.
- Quatro achados do fuzz noturno passam a falhas classificadas, sem exceção interna: contagem de páginas recusada pelo MuPDF (`code=7`) e cabeçalho PNG truncado resultam em `malformed`; membro de ZIP truncado (`EOFError`) resulta em `malformed`; membro de ZIP com bit de criptografia resulta em `encrypted`; membro LZMA com propriedades inválidas resulta em `malformed`. Os cinco payloads entram nas regressões automáticas.
- O worker grava stdout em UTF-8: no Windows, diagnóstico do MuPDF com bytes fora do UTF-8 deixava de virar falha interna (`SystemError` em `page_get_textpage`).
- A correção altera só a classificação de falhas; `document.md` e `chunks.jsonl` de documentos válidos não mudam.

## 2.0.2 (16/11/2026)

- Geração de chunks localiza intervalos protegidos, blocos e títulos por posição e atualiza a hierarquia de títulos à medida que os chunks avançam.
- O worker entrega ao chunker o mesmo mapa usado em `document-layout.json`. A escrita reaproveita a detecção de imagens avançadas e o Markdown é renderizado uma vez por conversão.
- Os critérios de corte, offsets, IDs, textos, metadados e esquema dos chunks seguem o contrato 2.x. A mudança dispensa dependências novas.
- Arquitetura, resultados e roteiro de evolução em `docs/ARQUITETURA-E-PLANO.md`.
- ZIP de instalação para Windows, macOS e Linux, com guia de primeiro uso e permissões de execução preservadas nos inicializadores Unix.
- No Windows, os atalhos seguem a Área de Trabalho e o Menu Iniciar definidos pelo usuário, inclusive com redirecionamento para o OneDrive.
- O instalador público qualifica a versão publicada mesmo quando já existe um build local da mesma versão.

## 2.0.1 (07/11/2026)

- Falhas por limites configurados preservam `resource_limit` mesmo quando a limpeza do processo falha ou o diagnóstico de saída fica incompleto. O worker registra a causa fora do orçamento da pasta de saída; falhas de E/S sem causa de limite continuam como `io`.
- Achados do fuzz passam a integrar as regressões automáticas, tanto em `execute()` quanto no caminho em processo: ZIP com flag 5 resulta em `unsupported`; árvore de páginas PDF inválida e modo de pixels inválido resultam em `malformed`.
- A correção altera a classificação de falhas, preservando os bytes de `document.md` e `chunks.jsonl` para documentos válidos.
- **Correções do ciclo de vida**: reutilização do OCR recusa processo x86 em Windows x64; rollback atualiza também os locais distintos de atalhos da release abandonada quando a restaurada os habilita, sem criar quando desabilitados; comando `shortcuts` recupera o diretório pessoal pelo ambiente mesmo sem `shortcuts.home` no manifesto.
- **Isolamento dos testes**: setup, rollback e desinstalação usam perfil temporário, inclusive no subprocesso de autorremoção; salvaguarda impede escrita ou remoção de atalhos fora do temporário de cada teste.
- **Bootstrap OCR**: detecção do sistema operacional pela API (`RuntimeInformation::IsOSPlatform` ou `[Environment]::OSVersion.Platform -eq 'Win32NT'`) em vez da variável `$env:OS`; distinção correta entre arquitetura do sistema operacional e arquitetura do processo; validação da arquitetura do executável Tesseract pelo campo Machine do cabeçalho PE (0x8664 para x64) antes da execução; recusa explícita de arquiteturas ARM64 e x86.
- **Distribuição e integridade do instalador OCR**: fonte única versionada em `src/traslado/assets/bootstrap_ocr.ps1`, com `scripts/bootstrap_ocr.ps1` removido do controle de versão e derivado no build com verificação de igualdade byte a byte; todos os consumidores adaptados à fonte única.
- **Diagnóstico do setup**: código de saída e final do `stderr` do processo de bootstrap OCR (até 4 KB) incluídos na mensagem de erro do `traslado setup` em caso de falha, sem despejar saída volumosa de `stdout`.
- **Atalhos no CLI**: o comando `traslado shortcuts` passa a ser efetivo mesmo após instalação promovida com `--no-shortcut`, criando os atalhos solicitados e atualizando `shortcuts.enabled` para `true` no manifesto `current.json` de forma atômica; comandos `update` e `rollback` continuam respeitando o estado gravado.
- **Revogação diária idempotente**: emissão agendada diariamente (`17 6 * * *`) do documento `revoked.json` com validade de 14 dias; o job conclui sem nova emissão (sequência inalterada) se o documento publicado tiver sido emitido no mesmo dia UTC e a lista de revogados for idêntica. Despacho manual via `workflow_dispatch` com `forcar: true` força a emissão.
- **Sentinela de revogação**: workflow agendado a cada 6 h (`.github/workflows/revocation-sentinel.yml`) e script `scripts/revocation_sentinel.py` com permissões mínimas (`issues: write`, `contents: read`), que monitora o documento `revoked.json` e abre ou atualiza (sem duplicar) uma issue com o rótulo `revogacao` quando restarem menos de 7 dias para expiração ou quando a emissão tiver mais de 36 h, fechando-a automaticamente ao normalizar.
- **Aviso no `traslado doctor`**: `doctor` informa o estado do último documento aceito pela instalação (`sequence`, `expires_at`, `days_remaining` / `dias_restantes`) e exibe aviso estável quando restarem menos de 7 dias ou quando não houver documento aceito, estritamente sem acesso à rede, mantendo o código de saída do doctor e a conversão instalada inalterados.
- **Diagnóstico de travamento no CI e quarentena nominal**: runner `scripts/run_tests.py` com `faulthandler` ativo e timeout de 600 s por teste (despejando o traceback de todas as threads ao estourar o limite); mecanismo de quarentena nominal por célula via `ci/quarentena.json` (inicialmente vazio), com passo informativo (`continue-on-error: true`), validação obrigatória de issue em cada entrada e garantia de que `test_errors_e3.ErrorsE3.test_execute_failure_matrix` permanece bloqueante em todas as células.

## 2.0.0

- **Licença**: código próprio sob `AGPL-3.0-or-later` (`LICENCE`), cabeçalhos SPDX em todos os fontes; `THIRD-PARTY.md`, inventário e política de licenças (`LICENSE-POLICY.md`) atualizados.
- **Instalação sem administrador e sem Python prévio** em Windows, Linux e macOS (one-liner, atalho clicável ou `traslado setup`): uv e Python 3.13 gerenciados e fixados por SHA-256, dependências com `--require-hashes`, release candidata em `releases/<id>/` promovida atomicamente a `current.json` só com doctor, fixture e revogação aprovados; `-NoPromote`/`--no-promote` qualifica a candidata lado a lado sem promover.
- **Autenticidade em dois canais**: `SHA256SUMS` e GitHub Attestations do `release.yml`; no modo remoto, digests conferidos na API de releases antes de instalar qualquer coisa (sem exigir Python no sistema); revogação por `revoked.json` atestado, com sequência monotônica e validade de 14 dias. Exceção offline só explícita (`--allow-offline-promotion` com `TRASLADO_PROMOCAO_OFFLINE=rascunho|teste`).
- **Ciclo de vida pelo CLI**: `where`, `update`, `rollback`, `uninstall` (preserva sempre `data_root`; no Windows, o que o próprio processo prende é removido logo após a saída dele), `shortcuts`.
- **CI** em Windows, Ubuntu e macOS, Python 3.11 a 3.14, perfis Core, Full e legacy contra o wheel instalado; mutação, contenção, E2E em contêineres Debian e Fedora mínimos, Windows e macOS, auditoria das bibliotecas dinâmicas carregadas; release em rascunho com bytes idênticos aos testados no CI; PyPI por trusted publishing só após publicação manual.
- **GUI**: prévia quebra visualmente sequências longas sem espaço (o texto não muda).
- `needs_ocr` no Linux indica o comando do gerenciador da distribuição (apt, dnf, zypper, pacman ou apk, por `/etc/os-release`); ZIP com método de compressão, versão ou criptografia não suportados resulta em `unsupported`/`encrypted`, não em `internal`.
- `--version` de `update` recusa o prefixo `v`; sem `gh`, a conferência do `revoked.json` não é criptográfica (presença e SAN declarado).
- Limite conhecido: no Windows Server Core a extensão nativa do PyMuPDF não carrega (DLL de sistema ausente); a instalação falha fechada, sem promover.
- **Instalação pelo ZIP extraído** (`INSTALAR.bat`, `instalar.sh`): `install.ps1`/`install.sh` com `-FromDir`/`--from-dir` procuram primeiro o layout do ZIP (`dist/`, `locks/`) e só depois o layout plano dos ativos da release. Antes, a raiz do ZIP trazia o `requirements-full.hashes.lock` do instalador legado (linha 1.x), homônimo do lock 2.0, e a instalação Full pelo ZIP recusava por SHA-256 divergente (falha fechada, sem instalar nada). Teste da instalação pelo ZIP passa a cobrir Core, Full e Full com `legacy`.
- `install.ps1` com a saída redirecionada dentro do Windows PowerShell 5.1 (`*>`, `2>&1`) não aborta mais quando o uv escreve progresso em stderr; o resultado de cada etapa continua decidido pelo código de saída. README: seção de instalação no Windows reescrita para o fluxo 2.0; `INSTALAR.ps1` documentado como instalador legado da linha 1.x.

- Extra `legacy` com anydoc 0.2.4 para DOC, RTF, ODT, ODS, ODP, PPT e EPUB,
  somente com ativação explícita no CLI/TOML. XLS permanece não suportado.
- Adaptador local no worker contido, erros tipados, notas, tabelas e proveniência
  experimental em documento/manifesto; doctor informa disponibilidade.
- Fixtures sintéticas públicas, gabaritos estruturais e mutações determinísticas.
  A GUI ainda não oferece seleção do motor legado.
- Detecção pelo conteúdo para PDF, OOXML, imagens cadastradas e HTML; extensão divergente gera `format_extension_mismatch`, com despacho pelo formato detectado. OLE2, RTF, ODF e EPUB são identificados para diagnóstico e recusados pelo perfil padrão.
- Erros tipados no worker, no resultado por arquivo e no stderr do CLI, com `error_pages` para OCR indisponível; códigos de saída e mensagens anteriores preservados.
- Distribuição e módulo `traslado`, com aliases de módulo `freoa_v6` na série 2.x.
- Comandos `traslado` e `traslado-gui`; aliases `freoa-md` e `freoa-md-gui` mantidos.
- Artefatos e avisos de conversão preservados; doctor informa o módulo.

## 1.1.0

### Conversão
- **DOCX: notas de rodapé e de fim** como notas Markdown (`[^n]`), ligadas às definições de `footnotes.xml` e `endnotes.xml`, com famílias distintas e separadores ignorados. Vale também para `.doc`, `.rtf` e `.odt` que chegam como `.docx`. Avisos por espécie de perda remanescente substituem o aviso agregado da 1.0.0: `docx_note_reference_unresolved`, `docx_note_definition_unreferenced`, `docx_note_duplicate_or_missing_id`, `docx_note_complex_content_flattened`, `docx_headers_footers_not_extracted`, `docx_comments_not_extracted`.
- **OCR com geometria**: um bloco por parágrafo do Tesseract, com caixa em coordenadas da folha (escala, origem e rotação do raster), confiança média por bloco e sequência de palavras idêntica à do TXT da mesma execução; divergência recai no texto sem geometria, com aviso `ocr_geometry_fallback`. O TSV é lido sem tratamento de aspas, e palavra sem escore conserva a caixa e fica fora da média. Efeito no Markdown das páginas com OCR: mesmas palavras, um parágrafo por linha.
- **PDF nativo: linhas e spans** (caixa, tamanho de fonte, flags) sob os blocos, só em `document-layout.json`; o refino avançado não recebe essa geometria.
- **Mobiliário de página** (`furniture = "mark"`, padrão; `--furniture off|mark`): cabeçalhos corridos, rodapés e fólios classificados com `role: furniture` nos chunks, nas faixas de borda da página exibida; romanos só quando canônicos. Nenhum texto é omitido.
- **Folha escaneada com carimbo**: imagem única cobrindo ao menos metade da folha, com pouca área de texto visível ou camada invisível, vai a OCR.
- **OCR concorrente** por folha (`ocr_workers`, 1 a 4, padrão 4; `--ocr-workers`), com fila limitada, ordem determinística e resultado idêntico ao serial. Em cinco obras escaneadas (18 a 134 folhas), o tempo total caiu de 833 s para 321 s. O Tesseract roda com `OMP_THREAD_LIMIT=1`, na sessão do worker, encerrado com ele.
- **Registro único de conversores**: despacho por extensão, descoberta e `doctor` leem o mesmo cadastro; indisponibilidade vira recusa com motivo.

### Distribuição
- Versão única em `src/freoa_v6/__init__.py`; `converter_version` do documento deriva dela.
- CI em Windows e Linux, perfis Core e Full, Python 3.11 a 3.14; release por tag cria apenas rascunho, depois da matriz verde no mesmo commit.
- Seleção explícita dos arquivos distribuídos (`release-files.txt`), wheel construído da seleção, ZIP determinístico, `SHA256SUMS`, attestation e varredura de bytes de PyMuPDF/MuPDF no pacote.
- Inventário de terceiros confrontado com locks, downloads, membros extraídos, modelos e licenças.
- Windows: busca do Tesseract no PATH sem `shutil.which` (PATHEXT vazio usa o padrão; entradas relativas e o diretório corrente excluídos).

### Fora desta versão
- Ordem de leitura por calhas (`layout = gutters`): nas folhas de referência, as folhas fora de ordem passaram de 20 para 30. Não incluída.
- Omissão de mobiliário (`furniture = omit`): exige mapa de paginação independente do texto.
- Licença do perfil Full (PyMuPDF): questão aberta; consulte THIRD-PARTY.md.

## 1.0.0

Primeira versão pública (antes Freoa Markdown Converter 6.0.0rc9). Ver a seção "Novidades da 1.0.0" do README.
# Histórico de versões
Ricardo Peres Freoa | Stocche Forbes Advogados
