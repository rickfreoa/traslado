# E8: interface web local (opção D) e recuo Tk (opção A)

Ricardo Peres Freoa | Stocche Forbes Advogados. 12/12/2026.

## 1. Decisão e alcance

A decisão de 11/12/2026 (documento `parada-disco-e-interface-20261211.md`, §3) fixou que a interface nova seria uma página local servida pela biblioteca padrão e aberta no navegador do sistema. Ela não traz Chromium embarcado nem dependência Python nova. A interface Tk continua sendo o recuo obrigatório até a página passar no E2E de instalação nos quatro sistemas. Por isso, esta etapa:

- acrescenta o comando `traslado web`, marcado como experimental, enquanto `traslado gui` e os atalhos continuam abrindo a interface Tk;
- não muda motor, contratos, formatos de saída nem a CLI de conversão;
- não acrescenta dependência: `pyproject.toml` continua com `dependencies = []`;
- não cria ponto de entrada instalado nem altera atalho. A troca de padrão depende do gate do §5 e vem em versão posterior.

## 2. Arquitetura

- `src/traslado/uicore.py` reúne o que as duas interfaces têm em comum e não depende de Tk: rótulos de estado, leitura do TOML `[conversion]`, texto de capacidades e leitura limitada da prévia (128 KB). A `gui.py` passou a importá-lo e manteve os mesmos nomes.
- `src/traslado/webui.py` contém o servidor (`ThreadingHTTPServer`) em `127.0.0.1`, numa porta efêmera, com uma sessão por processo. Converte pelo mesmo caminho da interface Tk (`inspect`, `discover`, `execute`), numa thread própria, um trabalho por vez, com cancelamento cooperativo.
- A página está em `assets/webui.html`, `webui.css` e `webui.js`, sem biblioteca externa, sem script inline e sem fonte, ícone ou imagem de outra origem.
- **Janela:** o servidor abre a página em modo de aplicativo (`--app`) do Edge, do Chrome ou do Chromium, se algum estiver instalado; sem eles, usa o navegador padrão.
- **Encerramento:** o servidor termina quando a página pede, ou depois de 150 s sem contato com ela. O prazo supera o intervalo de um minuto a que os navegadores reduzem os timers de janelas ocultas. Antes do primeiro contato, a tolerância é de 180 s.

## 3. Modelo de ameaça e defesas

O adversário é qualquer página aberta no mesmo computador que tente usar o servidor para ler a lista de pastas do usuário, disparar uma conversão ou abrir pastas. São três vias de ataque: requisição forjada de outro site (CSRF), DNS rebinding e leitura cruzada. Outros processos do mesmo usuário ficam fora do modelo, porque já têm acesso aos mesmos arquivos.

| Defesa | Regra | Resposta |
|---|---|---|
| Escuta | só `127.0.0.1`, porta efêmera | não aplicável |
| Host | exatamente `127.0.0.1:<porta>`, inclusive para a página estática; `localhost` também é recusado | 421 |
| Token | 256 bits por sessão (`secrets`). Chega à página pelo fragmento da URL, que não vai ao servidor, e sai da barra de endereço na primeira execução do script. Toda chamada à API exige o cabeçalho `X-Traslado-Token`, comparado em tempo constante | 401 |
| Origem | `Origin`, quando presente, deve ser igual à própria origem | 403 |
| Sec-Fetch-Site | na API, só `same-origin`; na navegação inicial, também `none` | 403 |
| Corpo | POST só com `application/json`, até 64 KB e objeto JSON | 415, 413, 400 |
| Opções | só os sete campos da interface. Nenhum caminho de executável, kit avançado ou limite de recurso entra pela API | 422 |
| Cabeçalhos | CSP `default-src 'none'`, `script-src 'self'`, `style-src 'self'`, `frame-ancestors 'none'`, `form-action 'none'`, sem `unsafe-inline` nem `unsafe-eval`; `nosniff`; `no-referrer`; `no-store`; COOP e CORP `same-origin`; `X-Frame-Options: DENY`; nenhum cabeçalho CORS | não aplicável |
| Prévia | texto do `document.md`, que só entra por `textContent` dentro de `<pre>`; nenhum HTML do documento é interpretado | não aplicável |

O cabeçalho personalizado não passa sem preflight CORS, e o servidor não responde a preflight (`OPTIONS` devolve 405). Por isso, uma página de outra origem não consegue enviar uma requisição que o servidor aceite, mesmo que conheça a porta.

## 4. Acessibilidade e desenho

O alvo é WCAG 2.1 AA. A página é de uso operacional (completar uma tarefa), e as referências de desenho foram lidas e fixadas por commit, sem instalação nem execução de script: `pbakaus/impeccable` `d5d8b75`, `Leonxlnx/taste-skill` `952435f`, `dickwu/apple-design-skill` `244c446`. Delas vieram:

- fonte do sistema e cores semânticas, com claro e escuro definidos pelo sistema operacional, sem chave própria;
- um único botão de destaque por tela, com rótulos que começam por verbo e caixa de frase;
- estado nunca indicado só pela cor: o selo do resultado leva símbolo e texto;
- alvos de 44 px, foco visível de 3 px, movimento reduzido respeitado e modo de alto contraste do Windows (`forced-colors`);
- rótulo visível em todo campo, dica ligada por `aria-describedby`, andamento em `role=status`, erro de sessão em `role=alert` e diálogo nativo (`<dialog>`) com foco no primeiro item e saída por Esc;
- contraste conferido por `scripts/contraste_webui.py`, que exige 4,5:1 para texto (1.4.3) e 3:1 para limite de campo e indicador de foco (1.4.11), nos dois esquemas.

**Recuo A (Tk).** A passada se limitou a acessibilidade e estados:

- borda dos campos com 4,1:1 contra o fundo (antes, cerca de 1,4:1);
- foco na cor de acento;
- botão principal desabilitado legível, com 6,1:1 (antes, branco sobre `#BDBDBD`, 1,9:1);
- estados de hover e pressionado.

Fonte e espaçamento não mudaram, porque a geometria da janela é coberta pelos testes de DPI (`test_gui_rc6`) e pelo E2E.

## 5. Gate da E8 e estado em 12/12/2026

| Critério | Estado | Evidência |
|---|---|---|
| Segurança do servidor: sem token, Host estranho, origem cruzada, outro site, tipo e corpo, todos recusados | verde | `tests/test_webui_e8.py`, 15 testes; sabotagem de 11 defesas, uma por vez, todas acusadas pela suíte |
| WCAG 2.1 AA (automático) | verde | axe-core 4.14.1 no Chromium, com as regras WCAG 2.0 e 2.1 A e AA e as boas práticas, em claro e escuro, a 1280 px e a 390 px, mais o diálogo aberto: 0 violação. Controle positivo: o axe acusa rótulo removido e contraste rebaixado. Console sem erro, inclusive de CSP |
| Contraste (1.4.3 e 1.4.11) | verde | `scripts/contraste_webui.py`: 50 pares, 0 falha |
| Conversão pela página | verde | Chromium: arquivo convertido pela interface, selo "Concluído", prévia com o texto literal e nenhum HTML interpretado |
| WCAG manual: leitor de tela (NVDA ou VoiceOver), zoom a 200%, só teclado | pendente | depende de máquina com leitor de tela |
| E2E de instalação nos quatro sistemas, com D e com A | pendente | depende da CI e dos runners de E2E; a página só vira padrão depois disso |

## 6. Limites declarados

- Sem navegador Chromium instalado, a página abre numa aba comum do navegador padrão, com a barra de endereço visível.
- O seletor de arquivos é do próprio servidor, porque a página não tem acesso ao diálogo nativo do sistema. Ele lista pastas e só os formatos suportados, sem itens ocultos nem links simbólicos, até 2.000 entradas por pasta.
- Recarregar a página encerra a visão dos resultados anteriores: o servidor continua, mas a página nova só lê eventos posteriores à sua abertura. Os arquivos convertidos permanecem na pasta de saída.
