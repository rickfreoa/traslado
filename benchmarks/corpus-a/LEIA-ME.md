# Camada A: fixtures por construção (Traslado 3.0.0)

Gerador das fixtures sintéticas públicas dos casos críticos C1–C26 (pré-registro, §6, §11.1, §12.4.4 e §12.4.5).
O gabarito de cada fixture vem do que o próprio gerador põe no PDF; nenhum código de `src/` é lido ou importado.

**Regra de não diluição.** A Camada A serve só aos casos críticos e a diagnósticos. Não compõe nenhum n da §5
(página impressa, ligação de notas, mobiliário, NID/TEDS/MHS/CER), conforme §11.1 e §12.4.3–12.4.4. O 100% vale
para estas instâncias e não autoriza inferência de generalização.

## Uso

```
python benchmarks/corpus-a/gerar.py --saida DIR          # PDFs, <nome>.gabarito.json e manifesto.json em DIR
python benchmarks/corpus-a/verificar.py [--dir DIR]       # regenera em diretório temporário e confere o manifesto
python -m unittest tests.test_corpus_a_e3 -v
```

Dependências: PyMuPDF 1.28.2 e Pillow 12.3.0 (fixadas no manifesto; com outras versões os bytes não são
comparáveis e `verificar.py` sai com código 2).

## O que fica versionado

Versionados: `gerar.py`, `verificar.py`, este arquivo e `manifesto.json`. Não versionados (`.gitignore`): os PDFs
e os gabaritos, que o gerador emite. O manifesto traz o SHA-256 do `gerar.py`, de cada PDF e de cada gabarito;
gerador versionado + manifesto versionado = conjunto congelável por hash. Mudar o gerador muda o
`gerador_sha256` e exige `--atualizar-manifesto`, o que só cabe antes do congelamento no diário.

Determinismo: datas de metadados fixas (`D:20261201000000Z`), `tobytes(garbage=4, deflate=True, no_new_id=True)`
(sem `/ID`), sementes fixas para ruído e inclinação, JPEG e PNG do Pillow sem otimização variável. O repositório
tem `* -text`: o `gerar.py` é LF em qualquer checkout, e seu hash não muda.

Fontes: Base-14 não embutidas (Times-Roman, Times-Italic, Helvetica, Helvetica-Bold) para tudo que cabe em Latin-1.
O `insert_text` do PyMuPDF só codifica Latin-1 nas Base-14; para `†` (C14) e `—` (C23, decoração travessão) usa-se a
Nimbus Roman (URW base35) que o PyMuPDF traz (`fitz.Font("tiro")`), embutida em subconjunto só nessas fixtures
(campo `fonte_embutida` do gabarito). Larguras medidas com `fitz.Font(nome).text_length`: `fitz.get_text_length`
mede mal `ç` e `ã` nas Base-14 nesta versão (sobrescritos ficariam sobre a palavra).

Texto: todo sintético, de tema societário, escrito para estas fixtures (nenhuma obra protegida).

## Gabarito

Um `<nome>.gabarito.json` por fixture: `casos`, `instancia`, `paginas`, `camada_de_texto`, `gate` (alcance do
100%, §12.1.5 e §13.1) e `itens`. Cada item tem `id` estável (`<fixture>:<prefixo><n>`), `tipo`, `gate` (falso =
só diagnóstico) e `regra` em prosa. Termos do contrato v2 (`modelo-v2.schema.json`). Chave ausente = campo não
restringido. Textos são exatos (NFC, como postos no PDF); `contexto_esq` são os 20 caracteres imediatamente à
esquerda da chamada ou do trecho, na mesma linha; `inicio` de nota são até 40 caracteres do texto da nota, sem a
marca, na primeira linha.

Tipos: `ligacao` (chamada com página, contexto e `mark` esperado → nota por página, marca e início; estados
aceitos), `ligacao_proibida`, `ancora_proibida` (C15), `rotulo_pagina` (`declared`/`observed` esperados,
`state_aceitos`/`state_proibidos`, `divergence: "nao_nulo"`), `sem_deslocamento`, `papel` (`role` esperado ou
`roles_proibidos`), `titulos_md`, `texto_presente`, `celula_mesclada`, `paginas`, `pagina_vazia`,
`palavra_integra` (forma exigida no `document.md` e formas proibidas), `juncao` (fragmentos, hífen em `removed`,
trecho unido esperado), `alternativas` e `continuacao_nota` (duas saídas aceitas, A e B, com a condição),
`fronteira`, `ordem`, `nao_fundido`, `cardinalidade`, `nota`, `sem_ligacao`, `texto_md_contagem`,
`pagina_escaneada`, `conversao`, `sem_confirmed`, `repeticao_ocr`, `texto_renderizado` (diagnóstico de CER).

## Fixtures (47)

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
| c15-neg-* (16) | C15 | um negativo por fixture, em forma achatada, com nota de mesmo número presente e ligada a chamada legítima. |
| c16-chamada-repetida | C16 | chamada 1 duas vezes para a nota 1: duas `footnote_link` (n:1). |
| c17-nota-varios-paragrafos | C17 | nota 1 com dois parágrafos: uma nota. |
| c18-nota-continua-sem-numero | C18 | continuação sem número acima da nota 2 da folha 2; formas A e B aceitas. |
| c19-nota-reclassificada-corpo | C19 | itens numerados em corpo 8 sem chamada; marca e ordem preservadas. |
| c20-entre-paginas / c20-entre-colunas | C20 | `administra-`/`ção` entre folhas (fólios no meio) e `socie-`/`dade` entre colunas. |
| c21-paragrafo-interrompido-figura | C21 | parágrafo cortado por imagem e legenda; forma A (`object_position` + `anchored_in`) ou B (`continuation` `candidate`). |
| c22-formula-display | C22 | fórmula centrada entre dois trechos; fronteira de bloco dos dois lados. |
| c23-folio-p / -pagina / -travessao | C23 | `p. 12`, `Página 12`, `— 12 —` (12–14): `observed` com o número. |
| c24-pagelabels-ausente / -coincidente / -divergente | C24 | `declared` nulo; igual ao fólio; D1 contra fólios 21–23 (`divergent`). |
| c25-mobiliario-x-repetido | C25 | cabeçalho e rodapé repetidos (`furniture`) × frase substantiva repetida no corpo (`body`, 4 vezes no Markdown). |
| c26-repeticao-ocr | C26 | folha-imagem com uma linha repetida 28 vezes; aviso, bloco fora do `render_map`, no máximo 1 ocorrência no Markdown. |

## Contagem do C15 (16 negativos)

O §11.1 lista, separados por vírgula, 14 itens: art., arts., inc. IV, § 1º, par., al., fls., cf., v., vol., p., pp.,
n., "ordinais 1º/2ª". Lidos os ordinais como dois (1º e 2ª), são 15. O §12.4.4 exige 16. A 16ª instância
(`c15-neg-inc`) desdobra "inc. IV" em dois perigos distintos: o algarismo romano depois da abreviatura (`inc. IV`,
risco de `mark.form roman`) e a abreviatura colada a algarismo arábico (`inc.4`, mesmo padrão de `art.12`). Esta
leitura é do gerador, não do texto pré-registrado; a revisão cega deve confirmá-la ou indicar outra.

Cada negativo está colado ao número quando a abreviatura o admite (`art.12`, `fls.12`, `pp.12-15`), que é a forma
mais próxima de `palavra.12`; `inc. IV`, `§ 1º`, `1º` e `2ª` ficam como listados. Em cada fixture negativa há uma
nota de mesmo número no rodapé, ligada a uma chamada achatada legítima (`doutrina.N`, item `Laux`), para que o
negativo seja tentador.

## Limites e aproximações

- **C9** não garante falha do layout por construção: o motor não foi lido. A página patológica (vetores densos) é
  a aposta; o gabarito exige a conversão sem perda e, se houver falha ou abstenção, aviso e `fallback_reason`.
- **C26**: o código do aviso não é fixado pelo contrato v2; o gabarito exige aviso de repetição e as condições de
  `render_map` e Markdown. A repetição está na imagem (não é alucinação de OCR); é a forma que se constrói sem motor.
- **C3/C24 coincidente**: `state_aceitos: ["confirmed"]` presume que, em nascido digital com `declared` = fólio, a
  saída esperada do caso é `confirmed`; o contrato condiciona `confirmed` ao gate do estrato.
- **C8/C26** dependem do OCR; o texto renderizado vai como diagnóstico (CER), não como gate.
- **C7**: a junção silábica (`socie-`/`dade`) é só diagnóstico; o gate de junção com hífen removido é o C20.
- **C19**: o caso é condicional (se reclassificada); o gabarito exige marca e ordem no Markdown e nenhuma ligação.
- **C27–C37 (§14)**: fora deste entregável. O §14.1 manda que entrem neste gerador e neste manifesto antes de
  qualquer código de módulo da E3; ficam pendentes e o congelamento deste manifesto não os cobre.
