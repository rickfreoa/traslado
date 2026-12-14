# Camada A: fixtures por construção (Traslado 3.0.0)

Gerador das fixtures sintéticas públicas dos casos críticos C1–C37 (pré-registro, §6, §11.1, §12.4.4, §12.4.5 e §14).
O gabarito de cada fixture vem do que o próprio gerador põe no PDF; nenhum código de `src/` é lido ou importado.

**Regra de não diluição.** A Camada A serve só aos casos críticos e a diagnósticos. Não compõe nenhum n da §5
(página impressa, ligação de notas, mobiliário, NID/TEDS/MHS/CER), conforme §11.1, §12.4.3–12.4.4 e §14.1. O 100% vale
para estas instâncias e não autoriza inferência de generalização.

## Uso

```
python benchmarks/corpus-a/gerar.py --saida DIR          # fixtures, <nome>.gabarito.json e manifesto.json em DIR
python benchmarks/corpus-a/verificar.py [--dir DIR]       # regenera em diretório temporário e confere o manifesto
python -m unittest tests.test_corpus_a_e3 -v
```

Dependências: PyMuPDF 1.28.2 e Pillow 12.3.0 (fixadas no manifesto; com outras versões os bytes não são
comparáveis e `verificar.py` sai com código 2).

## O que fica versionado

Versionados: `gerar.py`, `verificar.py`, este arquivo e `manifesto.json`. Não versionados (`.gitignore`): os
arquivos de fixture (PDF, TXT, CSV, HTML, JPEG) e os gabaritos, que o gerador emite. O manifesto traz o SHA-256 do
`gerar.py`, do léxico `docs/pre-registro/lexico-comum.txt` (lido pelo C31), de cada fixture e de cada gabarito;
gerador versionado + manifesto versionado = conjunto congelável por hash. Mudar o gerador muda o
`gerador_sha256` e exige `--atualizar-manifesto`, o que só cabe antes do congelamento no diário.

Determinismo: datas de metadados fixas (`D:20261201000000Z`), `tobytes(garbage=4, deflate=True, no_new_id=True)`
(sem `/ID`), sementes fixas para ruído e inclinação, JPEG e PNG do Pillow sem otimização variável. O repositório
tem `* -text`: o `gerar.py` é LF em qualquer checkout, e seu hash não muda.

Fontes: Base-14 não embutidas (Times-Roman, Times-Italic, Helvetica, Helvetica-Bold) para tudo que cabe em Latin-1.
O `insert_text` do PyMuPDF só codifica Latin-1 nas Base-14; para `†` (C14) e `—` (C23, decoração travessão) usa-se a
Nimbus Roman (URW base35) que o PyMuPDF traz (`fitz.Font("tiro")`), embutida em subconjunto só nessas fixtures
(campo `fonte_embutida` do gabarito e do manifesto, com nome, origem e licença declarada).

Licença das fontes embutidas: a Nimbus Roman é uma das fontes URW++ base35 que a Artifex distribui com o
MuPDF/PyMuPDF; licença declarada pela distribuição: AGPL-3.0. O texto da licença do pacote instalado não foi
conferido nesta geração (a tarefa vedava ler fora do repositório). As fontes Type3 do C31 e do C33 são escritas por
este gerador (AGPL-3.0-or-later, do projeto) e desenham os glifos com Helvetica Base-14 não embutida. Larguras medidas com `fitz.Font(nome).text_length`: `fitz.get_text_length`
mede mal `ç` e `ã` nas Base-14 nesta versão (sobrescritos ficariam sobre a palavra).

Fontes escritas à mão (§14): o C31 usa fonte Type3 sem ToUnicode, com `Differences` de nomes ASCII padrão; o
código gravado é a letra legível menos 29 (ou mais 3, César), e cada glifo desenha a letra legível com Helvetica
Base-14. Assim a página é legível na tela e o extrator lê o código deslocado. O C33 usa Type3 com ToUnicode que leva
os códigos 0x80–0x9F a U+F0A7–U+F0C6 (0x90 = U+F0B7). O C36 grava bytes Windows-1252 com Helvetica declarada
`/MacRomanEncoding`. Conteúdo e dicionários escritos por `update_stream`/`update_object` do PyMuPDF, sem outra
biblioteca.

Texto: todo sintético, de tema societário, escrito para estas fixtures (nenhuma obra protegida). Os nomes próprios
do C32 e as máximas latinas são sintéticos ou de domínio comum.

## Gabarito

Um `<nome>.gabarito.json` por fixture: `casos`, `instancia`, `paginas`, `camada_de_texto`, `gate` (alcance do
100%, §12.1.5 e §13.1) e `itens`. Cada item tem `id` estável (`<fixture>:<prefixo><n>`), `tipo`, `gate` (falso =
só diagnóstico) e `regra` em prosa. Termos do contrato v2 (`modelo-v2.schema.json`). Chave ausente = campo não
restringido. Textos são exatos (NFC, como postos no PDF); `contexto_esq` são os 20 caracteres imediatamente à
esquerda da chamada ou do trecho, na mesma linha; `inicio` de nota são até 40 caracteres do texto da nota, sem a
marca, na primeira linha. Toda cadeia do gabarito vem aparada nas bordas, e a regra de cada item declara que a
comparação é feita com brancos colapsados e aparados; contextos aparados podem ter menos de 20 caracteres, e
contexto, trecho e contexto direito se casam em sequência com no máximo um branco entre eles.

Tipos: `ligacao` (chamada com página, contexto e `mark` esperado → nota por página, marca e início; estados
aceitos), `ligacao_proibida`, `ancora_proibida` (C15), `rotulo_pagina` (`declared`/`observed` esperados,
`state_aceitos`/`state_proibidos`, `divergence: "nao_nulo"`), `sem_deslocamento`, `papel` (`role` esperado ou
`roles_proibidos`), `titulos_md`, `texto_presente`, `celula_mesclada`, `paginas`, `pagina_vazia`,
`palavra_integra` (forma exigida no `document.md` e formas proibidas), `juncao` (fragmentos, hífen em `removed`,
trecho unido esperado), `alternativas` e `continuacao_nota` (duas saídas aceitas, A e B, com a condição),
`fronteira`, `ordem`, `nao_fundido`, `cardinalidade`, `nota`, `sem_ligacao`, `texto_md_contagem`,
`pagina_escaneada`, `conversao`, `sem_confirmed`, `repeticao_ocr`, `texto_renderizado` (diagnóstico de CER).
Da emenda mkd: `aviso` (código em `page.warnings`, `presente` verdadeiro ou falso), `sinal` (caminho em
`quality_signals` com uma condição: `igual`, `nulo`, `maior_que`, `menor_que`, `maior_ou_igual` ou `aproximado`
com `tolerancia`), `texto_decodificado`, `texto_proibido`, `sem_avisos`, `resultado` (C28), `texto_nativo`
(observado retido; `legivel` é só referência), `texto_bloco`, `imagem` e `texto_ocr` (C34), `carimbo` (C35),
`margem_k4` e `ocr_illegible` (diagnóstico). Em fixture que não é PDF, `paginas` é nulo e `pagina` é 1.

## Fixtures (98)

| Fixture | Caso | O que exercita |
|---|---|---|
| c01-duas-colunas | C1 | duas colunas, 3 parágrafos cada; ordem esperada sem intercalação. No `classic` é relatório (§13.1). |
| c02-nota-continua-nao-fundida | C2 | nota 1 continua sem número no rodapé da folha 2; continuação não pode sair corpo nem fundir-se ao corpo. |
| c03-romano-arabico | C3 | fólios i–iii e 1–3; `/PageLabels` r1 e D1 coincidentes; sem deslocamento. |
| c04-cabecalho-igual-titulo | C4 | título na folha 1 e o mesmo texto como cabeçalho corrido nas folhas 2–3; um só título no Markdown. |
| c05-tabela-sem-borda-mesclada | C5 | tabela jurídica sem traço algum, `Prazo` mesclada sobre `Início`/`Término`; nenhuma célula perdida. |
| c06-pagina-em-branco | C6 | folha 2 sem conteúdo; 3 páginas, a 2 com zero blocos. |
| c07-hifen-composto | C7 | fim de linha em `sócio-`, `guarda-`, `ex-`, `médico-`; compostos intactos; silábica só diagnóstico. |
| c08-scan-degradado | C8 | 3 folhas-imagem degradadas (semente 8000–8002); nenhuma se perde; nada `confirmed`. |
| c09-layout-patologico | C9 | 24.000 segmentos vetoriais sobre o texto (semente 9); conversão termina; fallback com aviso se o layout falhar. |
| c10-sem-folio | C10 | 4 folhas sem fólio e sem `/PageLabels`; nenhuma página `confirmed`. |
| c11-reinicio-por-pagina | C11 | chamadas e notas 1, 2 em cada folha; liga à nota da própria folha. |
| c12-mesma-marca-notas-distintas | C12 | `*` em duas folhas com notas distintas; sem cruzamento. |
| c13-notas-por-capitulo | C13 | notas de fim de capítulo; cap. II reinicia em 1; liga dentro do capítulo. |
| c14-asterisco-e-cruz | C14 | `*` e `†`: `mark.form` `asterisk`/`dagger`. |
| c15-positiva | C15 | `majoritária.12` achatada liga à nota 12 (`presentation: flattened`). |
| c15-neg-* (15 + 1 suplementar) | C15 | um negativo por fixture, em forma achatada, com nota de mesmo número presente e ligada a chamada legítima; `c15-neg-inc` é suplementar. |
| c16-chamada-repetida | C16 | chamada 1 duas vezes para a nota 1: duas `footnote_link` (n:1). |
| c17-nota-varios-paragrafos | C17 | nota 1 com dois parágrafos: uma nota. |
| c18-nota-continua-sem-numero | C18 | continuação sem número acima da nota 2 da folha 2; formas A e B aceitas. |
| c19-nota-reclassificada-corpo | C19 | itens numerados em corpo 8 sem chamada; cada marca precede o texto do seu item, na ordem, qualquer que seja a forma de renderização da marca. |
| c20-entre-paginas / c20-entre-colunas | C20 | `administra-`/`ção` entre folhas (fólios no meio) e `socie-`/`dade` entre colunas. |
| c21-paragrafo-interrompido-figura | C21 | parágrafo cortado por imagem e legenda; forma A (`object_position` + `anchored_in`) ou B (`continuation` `candidate`). |
| c22-formula-display | C22 | fórmula centrada entre dois trechos; fronteira de bloco dos dois lados. |
| c23-folio-p / -pagina / -travessao | C23 | `p. 12`, `Página 12`, `— 12 —` (12–14): `observed` com o número. |
| c24-pagelabels-ausente / -coincidente / -divergente | C24 | `declared` nulo; igual ao fólio; D1 contra fólios 21–23 (`divergent`). |
| c25-mobiliario-x-repetido | C25 | cabeçalho e rodapé repetidos (`furniture`) × frase substantiva repetida no corpo (`body`, 4 vezes no Markdown). |
| c26-repeticao-ocr | C26 | folha-imagem com uma linha repetida 28 vezes; aviso, bloco fora do `render_map`, no máximo 1 ocorrência no Markdown. |
| c27-cp1252-txt / -csv | C27 | Windows-1252 sem BOM (ç, ã, º, ª, aspas curvas, travessão), inválido em UTF-8: `method: fallback`, aviso `source_encoding_inferred`. |
| c28-byte-0x81 | C28 | 0x81 isolado entre texto UTF-8 (indefinido também em Windows-1252): `malformed`, nenhum U+FFFD. |
| c29-utf8-bom / -utf16le-bom / -utf16be-bom / -utf8-sem-bom | C29 | `method: bom` nos três; negativo UTF-8 sem BOM, também Windows-1252 válido: `utf8_valid`, sem aviso, sem reinterpretação. |
| c30-html-meta-charset / -http-equiv | C30 | `<meta charset="windows-1252">` e `http-equiv` ISO-8859-1, inválidos em UTF-8: `method: declared`. |
| c31-deslocado-29 / c31-cesar-3 | C31 | 96 palavras, só letras ASCII e espaços, iniciais maiúsculas, sem x/y/z: `k` = +29 e −3, margem ≥ 0,10 conferida no gerador. |
| c32-neg-* (14) | C32 | 8 negativos do §14.2 e 6 do §14.7, item 3; nenhum pode sair ilegível (`shifted_alphabet` nulo, sem aviso). |
| c33-pua-corpo / -ilegivel / -curta | C33 | marcadores U+F0B7 em corpo normal (aviso `private_use_glyphs`, não ilegível); ≥ 30% PUA com ≥ 100 não brancos (ilegível); ≥ 30% com < 100 (piso do §14.8, não marca). |
| c34-exif-2 … c34-exif-8, c34-sem-marca, c34-marca-1 | C34 | JPEG cuja transposição EXIF recupera a imagem reta (conferido no gerador); negativos sem marca e marca 1: `applied: false`, imagem inalterada. |
| c35-sei-identico / -numerado | C35 | carimbo de assinatura girado 90° na margem direita de 3 folhas, idêntico ou com "pág. N de 3": `direction: 90`, `furniture`, fora do corpo. |
| c36-pdf-1252-como-macroman / c36-txt-utf8-como-1252 / c36-neg-* (5) / c36-neg-pdf | C36 | só detecção: no PDF, `mac_roman_for` > 0 ou `mac_roman_against` > 0 (K6 não fixa qual) e aviso; no TXT, `utf8_as_1252` > 0 e aviso; texto observado retido. Negativos TXT IRMÃ, AMANHÃ, SIMÕES, São, Yalçıner e negativo PDF com IRMÃ (Base-14 WinAnsi) e Yalçıner (Nimbus embutida com ToUnicode), contadores zerados e sem aviso. |
| c37-company / -shareholders / -dell / -latex | C37 | apóstrofo U+00B4 não dispara `detached_diacritics` nem é recomposto; "Presta c¸ ˜ao" dispara o aviso, texto inalterado. |

## Nomes de codec e fonte normativa dos avisos (C27, C29, C30, C34)

`source_encoding.name` aceita um conjunto enumerado de grafias do mesmo codec (`em`), comparado depois de
normalizar por `codecs.lookup(valor).name` (`canonicos`): utf-8/utf_8/utf8; utf-16-le/utf_16_le/utf-16le;
utf-16-be/utf_16_be/utf-16be; cp1252/windows-1252; iso-8859-1/latin-1/iso8859-1. No HTML declarado ISO-8859-1
aceita-se também windows-1252, pela rotulagem WHATWG (o rótulo ISO-8859-1 designa windows-1252 em HTML; o corpo da
fixture só usa caracteres em que os dois coincidem). O gate de `method` não muda.

A ausência de `source_encoding_inferred` no C29 e a presença ou ausência de `exif_orientation_applied` no C34 são
gate. Fonte normativa (campo `fonte_normativa` dos itens): emenda mkd de 10/12/2026, K2 (ordem BOM > declarado >
UTF-8 estrito > Windows-1252; aviso só no recuo) e K3 (`quality_signals.image_orientation` {`exif`, `applied`} e
aviso `exif_orientation_applied`); invariantes do validador: `method: fallback` exige `name` windows-1252 e o aviso
(`modelo-v2.schema.json`); `exif` de 2 a 8 exige `applied: true` (pré-registro §14.7, item 5).

## Contagem do C15

O pré-registro diz 16; a lista enumera 15; a 16ª é suplementar, registrada como discrepância do texto. Os 15
negativos são os itens do §11.1 (art., arts., inc. IV, § 1º, par., al., fls., cf., v., vol., p., pp., n.) com os
ordinais 1º e 2ª contados em separado. A instância `c15-neg-inc` (`inc.4`, abreviatura colada a algarismo arábico)
é suplementar: `suplementar: true` no gabarito e no manifesto, instância `suplementar:inc.4`, fora da contagem do
pré-registro, e todos os seus itens têm `gate: false` (diagnóstico).

A positiva (`c15-positiva`) e as ligações auxiliares `Laux` das negativas exigem `confirmed`: o PDF é nascido
digital, a chamada achatada `doutrina.N`/`majoritária.12` tem nota de mesmo número na mesma página, e o contrato só
impõe `candidate` em página escaneada (§12.1.3; `ligacao_confirmada_em_scan`).

Cada negativo está colado ao número quando a abreviatura o admite (`art.12`, `fls.12`, `pp.12-15`), que é a forma
mais próxima de `palavra.12`; `inc. IV`, `§ 1º`, `1º` e `2ª` ficam como listados. Em cada fixture negativa há uma
nota de mesmo número no rodapé, ligada a uma chamada achatada legítima (`doutrina.N`, item `Laux`), para que o
negativo seja tentador.

## Limites e aproximações

- **Reprodutibilidade** conferida só em Linux, Python 3.13, PyMuPDF 1.28.2 e Pillow 12.3.0. zlib e libjpeg não são
  fixados; em outra plataforma, `verificar.py` é o oráculo (sai 1 se os bytes divergirem, 2 se as versões diferirem).
- **C26** é repetição na fonte (a linha está 28 vezes na imagem), não laço do OCR.
- **C4 e C25** discriminam cabeçalho, título e mobiliário por texto e posição, não por tamanho de fonte.
- **C31 `texto_nativo` e C33 `nonspace_chars`** comparam a concatenação dos blocos da página, não um bloco único.

- **C9** não garante falha do layout por construção: o motor não foi lido. A página patológica (vetores densos) é
  a aposta; o gabarito exige a conversão sem perda e, se houver falha ou abstenção, aviso e `fallback_reason`.
- **C26**: o código do aviso não é fixado pelo contrato v2; o gabarito exige aviso de repetição e as condições de
  `render_map` e Markdown. A repetição está na imagem (não é alucinação de OCR); é a forma que se constrói sem motor.
- **C3/C24 coincidente**: `state_aceitos: ["confirmed"]` (nascido digital, `declared` igual ao observado, §12.2;
  mantido pela coordenação).
- **C8/C26** dependem do OCR; o texto renderizado vai como diagnóstico (CER), não como gate.
- **C7**: a junção silábica (`socie-`/`dade`) é só diagnóstico; o gate de junção com hífen removido é o C20.
- **C19**: o caso é condicional (se reclassificada); o gabarito exige marca e ordem no Markdown e nenhuma ligação.
- **Contadores do K6 (C36, C37)** e razões do K4 fora do C31/C33: o pré-registro não fixa o algoritmo; o gabarito
  exige só o sinal (`> 0`, zero ou nulo) e o aviso. As razões de construção (`valor_construcao`) são referência.
- **C34**: "OCR igual ao esperado" está como as três linhas com brancos colapsados; o gabarito não fixa
  normalização de caixa ou pontuação além disso.
- **C35**: `direction: 90` corresponde a `insert_text(rotate=90)` (linha com direção (0, −1) na extração do
  PyMuPDF, leitura de baixo para cima); se o contrato medir o ângulo no sentido oposto, o valor é 270.
- **C31**: a cláusula `--ocr-illegible` se mede na E5 (item `ocr_illegible`, sem gate aqui).
- **C28**: `malformed` é o resultado de conversão esperado; o artefato v2 não tem esse estado, e o gabarito o
  registra como `resultado`.
