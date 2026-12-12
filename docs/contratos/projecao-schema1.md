# Contrato da projeção `--schema 1` (3.x)

Ricardo Peres Freoa | Stocche Forbes Advogados · 8/11/2026, revisto em 23/11/2026 · A congelar na E0 da 3.0.0 (hash no diário).

## 1. Objeto

`traslado convert --schema 1` gera, a partir do modelo v2, os artefatos do contrato anterior (`document.md`, `document.json`, `document-layout.json`, `manifest.json`, `chunks/chunks.jsonl`, `chunks/NNNN.md`, `LEIA-AVISOS.txt`), em toda a série 3.x. É o único caminho pelo qual a Biblioteca recebe saída da 3.x até a campanha promover cada lote.

Em produção, `--schema 1` usa o motor `classic` até a promoção por lote (plano §4.4): o que a Biblioteca recebe só muda obra a obra, sob gate.

`document.md`, `chunks/chunks.jsonl`, `chunks/NNNN.md`, `document-layout.json` e `LEIA-AVISOS.txt` derivam só do modelo v2 (demonstração da E0, pré-registro §12.3). Com o motor `classic`, `document.json` v1 continua emitido do `Document` do próprio `classic`, como na 2.x: `page.metrics`, `page.native_text` e `block.details` não têm representação no v2, e a Biblioteca não os lê. Motor que não produza `Document` v1 emite `document.json` v1 a partir do v2, sem esses campos, e registra a ausência em `schema1-perdas.json`.

## 2. Critério de identidade (gate da E2)

Sobre o motor `classic`, na amostra congelada: `document.md` **byte a byte idêntico** à 2.0 e `chunks.jsonl` idêntico salvo os campos neutralizados declarados: `document.json.converter_version`, `duration_seconds`, `options.tesseract`, `options.tessdata`; `manifest.json.converter` e os `sha256`/`bytes` decorrentes. Linha de base: a amostra C0 (`C:\Traslado\wt30\metricas\c0\c0-v200-resumo.json`, 80 obras) reconvertida pela 2.0.3 instalada em 23/11/2026 (`C:\Traslado\wt30\metricas\p0\p0-v203-resumo.json`), que sucede a 2.0.2 (pré-registro §11.4); a extração não mudou de 2.0.0 a 2.0.3 nesse caminho, e a reconversão confirma ou desmente isso antes da primeira candidata. Se a 2.0.3 divergir da 2.0.0 na amostra, vale a 2.0.3 (produção), e a divergência vai ao diário com as obras por identificador.

## 3. Invariantes que a Biblioteca exige (levantados por varredura do código)

| Invariante | Consequência de violar |
|---|---|
| `document.md[char_start:char_end] == text`, fatia literal, em pontos de código, sobre os bytes do arquivo com quebra LF | obra `chunks-divergentes`, inapta |
| `index` inteiro, não booleano, único, e linha k com `index` = k | quebra do caminho rápido da busca |
| `text`, `char_start`, `char_end` presentes; `pages`, `blocks`, `bbox` lidos tolerantemente | |
| Em chunk com `pages`, `blocks` presente, com `page`, `char_start`, `char_end`, `bbox` lido por posição | sem `blocks`, a paginação da obra zera sem erro |
| `document.md` não vazio; bytes e `chunks.jsonl` compõem a `geracao` | regravar sem re-selar `fonte.json` torna a obra inapta |
| Chunk acima do limite sem justificativa de tabela atômica | bloqueia publicação e reindexação |
| `chunks/NNNN.md`, 4 dígitos | caminho em resultados de busca |
| `current.json.module` em `traslado` ou `freoa_v6`; `freoa_v6` como módulo de reserva | `conversor()` recusa |
| CLI: `-I -m <módulo> convert <src> -o <out> --mode auto --chunks --language --job-timeout --config`; códigos 0 ok, 3 parcial; saída em `<out>/<subpasta>/document.md` | fila falha |
| `LEIA-AVISOS.txt`, linhas `Documento: <categoria>` e `<rótulo> (N páginas): n, n` | triagem degrada |
| Pacote-sombra `freoa_v6` e aliases `freoa-md` | ficam até a 3.1 (plano §4.4; varredura C0.11) |

## 4. Regras da projeção

1. Só chunks contíguos. Composto no v2 é **dividido** em contíguos ou o conteúdo sai em chunk contíguo do intervalo envelope; o caso entra no relatório de perdas. Nunca emite `spans`.
2. `schema_version: 1` em `chunks.jsonl`, `manifest.json` e `document.json`. Campos v2 não entram.
3. A cada chunk, verifica `text` × intervalo × `chunk_id`. Divergência é erro de integridade e aborta a conversão, sem saída parcial publicada.
4. Página impressa não entra no esquema 1: a Biblioteca continua com seu próprio mapa.
5. Relatório de perdas por documento, `schema1-perdas.json`, fora do pacote da Biblioteca: seções, relações, notas, âncoras, `generated`, `removed`, fragmentos, rótulos de página e campos de `document.json` sem representação em v1, contados por tipo. Sem texto de obra.
6. Bloco com `fragments` (emenda D2): em `chunks[].blocks` e em `document-layout.json`, cada fragmento vira uma entrada própria, com a página e a caixa do fragmento e o intervalo do Markdown obtido do `render_map` (`source_start`/`source_end` × `text_start`/`text_end`); o intervalo de caracteres gerados pela junção fica com o fragmento anterior. O `classic` não emite fragmentos; a regra vale para motor que os emita.
7. Campos da emenda mkd (adendo de 10/12/2026): `quality_signals.source_encoding`, `image_orientation`, `text` e `encoding_mismatch` e `block.direction` não se projetam em `--schema 1`. Com o `classic`, o `document.json` v1 continua emitido do `Document` do próprio `classic`. Os avisos de K4, K5 e K6 (`native_text_illegible_suspect`, `private_use_glyphs`, `encoding_mismatch_suspect`, `detached_diacritics_suspect`) existem só no v2 e não entram no `Document` do `classic`, no `document.md` nem no `chunks.jsonl` (pré-registro §14.7, item 7).

## 5. Compatibilidade com `biblio-estrutura-1` (r15)

O adaptador `traslado-3` lê `sections` com `char_start`/`char_end` contra `representation.markdown_sha256`. Se esse hash diferir do `md_sha256` do `document.md` publicado, usa `projections.schema1.intervals` para projetar; sem isso, a fonte fica `disponivel: false` (`representacao-divergente`). O comando versionado de leitura é `traslado inspect --schema 2 --sections`. Nenhuma divergência da 3.0 ao contrato r15 nesta data. O artefato v2 da campanha carrega `representation` e, quando a Biblioteca seguir em v1 para a obra, `projections.schema1`.

## 6. Testes de contrato (E2) e de recuperação (E8)

Separados: contrato (identidade, invariantes da §3) e recuperação (por passagem).
