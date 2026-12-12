// SPDX-License-Identifier: AGPL-3.0-or-later
// Interface web local do Traslado. Sem dependências; todo texto vindo do servidor entra por textContent.
"use strict";
(() => {
  const token = location.hash.slice(1);
  history.replaceState(null, "", location.pathname);
  const $ = (id) => document.getElementById(id);
  const el = {
    form: $("formulario"), entrada: $("entrada"), saida: $("saida"), recursivo: $("recursivo"),
    linhaRecursivo: $("linha-recursivo"), rotuloEntrada: $("rotulo-entrada"), dicaEntrada: $("dica-entrada"),
    modo: $("modo"), idiomas: $("idiomas"), chunks: $("chunks"), tamChunk: $("tam-chunk"),
    sobreposicao: $("sobreposicao"), gradeChunks: $("grade-chunks"), previas: $("previas"),
    substituir: $("substituir"), config: $("config"), converter: $("converter"), cancelar: $("cancelar"),
    verificar: $("verificar"), abrirSaida: $("abrir-saida"), estado: $("estado"), progresso: $("progresso"),
    ambiente: $("ambiente"), resultados: $("resultados"), semResultados: $("sem-resultados"),
    previa: $("previa"), detalhe: $("detalhe"), registro: $("registro"), aviso: $("aviso-sessao"),
    nav: $("navegador"), navTitulo: $("t-navegador"), navCaminho: $("nav-caminho"), navLista: $("nav-lista"),
    navErro: $("nav-erro"), navEscolherPasta: $("nav-escolher-pasta"), versao: $("versao"),
  };
  let proximo = 0;
  let ocupado = false;
  let convertendo = false;
  let selecionado = null;
  let pedidoPrevia = 0;
  let falhasSeguidas = 0;
  const LIMITE_REGISTRO = 200000;

  const tipo = () => document.querySelector('input[name="tipo"]:checked').value;

  async function api(caminho, corpo) {
    const opcoes = { headers: { "X-Traslado-Token": token }, cache: "no-store", credentials: "omit" };
    if (corpo !== undefined) {
      opcoes.method = "POST";
      opcoes.headers["Content-Type"] = "application/json";
      opcoes.body = JSON.stringify(corpo);
    }
    const resposta = await fetch(caminho, opcoes);
    let dados = {};
    try { dados = await resposta.json(); } catch (_) { dados = {}; }
    if (!resposta.ok) throw new Error(dados.erro || `Falha ${resposta.status}`);
    return dados;
  }

  function sessaoEncerrada(texto) {
    el.aviso.textContent = texto;
    el.aviso.hidden = false;
    for (const controle of el.form.querySelectorAll("input, select, button")) controle.disabled = true;
  }

  function registrar(texto) {
    el.registro.textContent += texto;
    if (el.registro.textContent.length > LIMITE_REGISTRO) {
      el.registro.textContent = el.registro.textContent.slice(-LIMITE_REGISTRO / 2);
    }
    el.registro.scrollTop = el.registro.scrollHeight;
  }

  function estado(texto) { el.estado.textContent = texto; }

  function aplicarOcupado() {
    for (const controle of el.form.querySelectorAll("input, select, textarea")) controle.disabled = ocupado;
    for (const botao of [el.converter, el.verificar, el.abrirSaida, $("procurar-entrada"), $("procurar-saida")]) {
      botao.disabled = ocupado;
    }
    el.cancelar.disabled = !convertendo;
    el.tamChunk.disabled = el.sobreposicao.disabled = ocupado || !el.chunks.checked;
    el.form.setAttribute("aria-busy", String(ocupado));
  }

  function opcoes() {
    return {
      mode: el.modo.value,
      language: el.idiomas.value.trim(),
      chunks: el.chunks.checked,
      chunk_size_chars: Number(el.tamChunk.value),
      chunk_overlap_chars: Number(el.sobreposicao.value),
      scan_previews: el.previas.checked,
      overwrite: el.substituir.checked,
    };
  }

  function atualizarTipo() {
    const pasta = tipo() === "pasta";
    el.rotuloEntrada.textContent = pasta ? "Pasta de entrada" : "Arquivo de entrada";
    el.linhaRecursivo.hidden = !pasta;
    el.entrada.value = "";
  }

  function limparResultados() {
    el.resultados.replaceChildren();
    el.semResultados.hidden = false;
    selecionado = null;
    el.detalhe.hidden = true;
    el.detalhe.replaceChildren();
    el.previa.textContent = "Aguardando o resultado do arquivo selecionado.";
  }

  function linhaDetalhe(rotulo, valor) {
    const dt = document.createElement("dt");
    dt.textContent = rotulo;
    const dd = document.createElement("dd");
    dd.textContent = valor;
    el.detalhe.append(dt, dd);
  }

  async function selecionar(resultado, botao) {
    for (const outro of el.resultados.querySelectorAll("button")) outro.removeAttribute("aria-current");
    botao.setAttribute("aria-current", "true");
    selecionado = resultado.posicao;
    el.detalhe.replaceChildren();
    linhaDetalhe("Entrada", resultado.fonte);
    linhaDetalhe("Resultado", resultado.rotulo);
    linhaDetalhe("Saída", resultado.saida || "não gerada");
    if (resultado.motivo) linhaDetalhe("Motivo", resultado.motivo);
    el.detalhe.hidden = false;
    const pedido = ++pedidoPrevia;
    el.previa.textContent = `Carregando a prévia de ${resultado.nome}…`;
    try {
      const dados = await api("/api/previa", { posicao: resultado.posicao });
      if (pedido !== pedidoPrevia) return;
      el.previa.textContent = dados.texto === null
        ? `${resultado.nome}\nSem prévia de conversão: ${dados.motivo}`
        : dados.texto + (dados.truncada ? "\n\n[Prévia truncada; consulte document.md.]" : "");
    } catch (erro) {
      if (pedido === pedidoPrevia) el.previa.textContent = `Prévia indisponível: ${erro.message}`;
    }
  }

  function acrescentarResultado(r) {
    el.semResultados.hidden = true;
    const item = document.createElement("li");
    const botao = document.createElement("button");
    botao.type = "button";
    const nome = document.createElement("span");
    nome.className = "nome";
    nome.textContent = r.nome;
    nome.title = r.nome;
    const selo = document.createElement("span");
    selo.className = `selo ${r.estado}`;
    selo.textContent = r.rotulo;
    botao.append(nome, selo);
    botao.addEventListener("click", () => selecionar(r, botao));
    item.append(botao);
    el.resultados.append(item);
    selecionar(r, botao);
  }

  function tratar(ev) {
    switch (ev.tipo) {
      case "ambiente":
        el.ambiente.textContent = ev.texto;
        registrar(`\nAmbiente:\n${ev.texto}\n`);
        break;
      case "inicio":
        registrar(`\n--- Nova conversão ---\nEntrada: ${ev.entrada}\nSaída: ${ev.saida}\nMétodo: ${ev.metodo}; idiomas: ${ev.idiomas}\n`);
        estado("Verificando capacidades antes da conversão…");
        break;
      case "total":
        el.progresso.max = ev.total;
        el.progresso.value = 0;
        break;
      case "arquivo":
        estado(`Arquivo ${ev.indice} de ${ev.total}: ${ev.nome}`);
        registrar(`[${ev.indice}/${ev.total}] ${ev.nome}\n`);
        break;
      case "pagina":
        estado(`Página ${ev.pagina} de ${ev.total}${ev.rota ? " · " + ev.rota : ""}. Cancelar continua disponível.`);
        break;
      case "resultado": {
        registrar(`  ${ev.rotulo}: ${ev.nome}\n`);
        if (ev.motivo) registrar(`  Motivo: ${ev.motivo}\n`);
        if (ev.avisos) {
          registrar(`  Avisos: ${ev.avisos}. Consulte LEIA-AVISOS.txt para as páginas afetadas.\n`);
          for (const a of ev.resumo_avisos) registrar(`    ${a.rotulo}: ${a.quantidade}\n`);
        }
        const rotas = Object.entries(ev.rotas || {});
        if (rotas.length) registrar(`  Métodos por página: ${rotas.map(([k, v]) => `${k}: ${v}`).join("; ")}\n`);
        if (ev.imagens_pagina_inteira) registrar(`  Imagens de página inteira no PDF original: ${ev.imagens_pagina_inteira}. Para exportá-las como prévias, marque Incluir prévias reduzidas.\n`);
        if (ev.saida) registrar(`  Pasta criada: ${ev.saida}\n`);
        if (ev.aviso_limpeza) registrar(`  Aviso de limpeza: ${ev.aviso_limpeza}\n`);
        el.progresso.value = ev.indice;
        acrescentarResultado(ev);
        break;
      }
      case "fim":
        estado(ev.resumo);
        registrar(`\n${ev.resumo}\n`);
        break;
      case "erro":
        estado(`Falhou: ${ev.mensagem}`);
        registrar(`Falhou: ${ev.mensagem}\n`);
        if (convertendo) {
          el.detalhe.hidden = true;
          el.previa.textContent = `Sem prévia de conversão: ${ev.mensagem}`;
        }
        break;
      case "cancelando":
        estado("Cancelamento solicitado; aguardando o arquivo atual terminar…");
        break;
      case "livre":
        if (el.estado.textContent.startsWith("Verificando instalação")) {
          estado("Pronto. Confira capacidades e idiomas antes de converter.");
        }
        ocupado = false;
        convertendo = false;
        aplicarOcupado();
        break;
      default:
        break;
    }
  }

  async function acompanhar() {
    try {
      const dados = await api(`/api/eventos?desde=${proximo}`);
      falhasSeguidas = 0;
      for (const ev of dados.eventos) tratar(ev);
      proximo = dados.proximo;
    } catch (_) {
      falhasSeguidas += 1;
      if (falhasSeguidas >= 5) {
        sessaoEncerrada("A sessão terminou. Feche esta janela e abra o Traslado de novo.");
        return;
      }
    }
    setTimeout(acompanhar, ocupado ? 300 : 900);
  }

  async function iniciar(caminho, corpo, comoConversao) {
    try {
      ocupado = true;
      convertendo = comoConversao;
      aplicarOcupado();
      await api(caminho, corpo);
    } catch (erro) {
      ocupado = false;
      convertendo = false;
      aplicarOcupado();
      estado(erro.message);
      registrar(`Verifique as opções: ${erro.message}\n`);
      return false;
    }
    return true;
  }

  el.form.addEventListener("submit", async (evento) => {
    evento.preventDefault();
    if (ocupado) return;
    if (!el.entrada.value.trim() || !el.saida.value.trim()) {
      estado("Escolha a entrada e a pasta de saída.");
      (el.entrada.value.trim() ? el.saida : el.entrada).focus();
      return;
    }
    limparResultados();
    el.progresso.max = 1;
    el.progresso.value = 0;
    await iniciar("/api/converter", {
      tipo: tipo(), entrada: el.entrada.value, saida: el.saida.value, recursivo: el.recursivo.checked,
      config: el.config.value, opcoes: opcoes(),
    }, true);
  });

  el.cancelar.addEventListener("click", async () => {
    el.cancelar.disabled = true;
    try { await api("/api/cancelar", {}); } catch (erro) { estado(erro.message); }
  });

  el.verificar.addEventListener("click", async () => {
    if (ocupado) return;
    estado("Verificando instalação; a janela continua disponível…");
    await iniciar("/api/verificar", { config: el.config.value, opcoes: opcoes() }, false);
  });

  el.abrirSaida.addEventListener("click", async () => {
    try { await api("/api/abrir-saida", { caminho: el.saida.value }); } catch (erro) { estado(erro.message); }
  });

  el.chunks.addEventListener("change", () => {
    el.tamChunk.disabled = el.sobreposicao.disabled = !el.chunks.checked || ocupado;
  });
  for (const radio of document.querySelectorAll('input[name="tipo"]')) radio.addEventListener("change", atualizarTipo);

  // Navegador de pastas -------------------------------------------------------------------------------------
  let alvo = null;
  let pastaAtual = "";

  function itemNav(texto, rotuloTipo, acao) {
    const li = document.createElement("li");
    const botao = document.createElement("button");
    botao.type = "button";
    const marca = document.createElement("span");
    marca.className = "tipo";
    marca.textContent = rotuloTipo;
    botao.append(marca, document.createTextNode(texto));
    botao.addEventListener("click", acao);
    li.append(botao);
    return li;
  }

  async function listar(caminho) {
    el.navErro.hidden = true;
    try {
      const dados = await api("/api/listar", { caminho });
      pastaAtual = dados.pasta;
      el.navCaminho.textContent = dados.pasta;
      const itens = [];
      if (dados.acima) itens.push(itemNav("Pasta acima", "↑", () => listar(dados.acima)));
      for (const nome of dados.pastas) itens.push(itemNav(nome, "Pasta", () => listar(`${dados.pasta}${separador(dados.pasta)}${nome}`)));
      if (alvo === "arquivo") {
        for (const nome of dados.arquivos) {
          itens.push(itemNav(nome, "Arquivo", () => escolher(`${dados.pasta}${separador(dados.pasta)}${nome}`)));
        }
      }
      el.navLista.replaceChildren(...itens);
      const primeiro = el.navLista.querySelector("button");
      if (primeiro) primeiro.focus();
    } catch (erro) {
      el.navErro.textContent = erro.message;
      el.navErro.hidden = false;
    }
  }

  function separador(pasta) { return pasta.endsWith("/") || pasta.endsWith("\\") ? "" : (pasta.includes("\\") ? "\\" : "/"); }

  function escolher(caminho) {
    if (alvo === "saida") el.saida.value = caminho; else el.entrada.value = caminho;
    el.nav.close();
    (alvo === "saida" ? el.saida : el.entrada).focus();
  }

  function abrirNavegador(destino) {
    alvo = destino === "saida" ? "saida" : (tipo() === "arquivo" ? "arquivo" : "pasta");
    el.navTitulo.textContent = alvo === "saida" ? "Escolher a pasta de saída" : alvo === "arquivo" ? "Escolher o arquivo" : "Escolher a pasta de entrada";
    el.navEscolherPasta.hidden = alvo === "arquivo";
    const atual = (destino === "saida" ? el.saida.value : el.entrada.value).trim();
    el.nav.showModal();
    listar(atual);
  }

  $("procurar-entrada").addEventListener("click", () => abrirNavegador("entrada"));
  $("procurar-saida").addEventListener("click", () => abrirNavegador("saida"));
  el.navEscolherPasta.addEventListener("click", () => escolher(pastaAtual));

  // Início ------------------------------------------------------------------------------------------------
  async function comecar() {
    if (!token) {
      sessaoEncerrada("Abra o Traslado pelo atalho ou pelo comando traslado web; esta página não tem a chave da sessão.");
      return;
    }
    try {
      const dados = await api("/api/estado");
      el.versao.textContent = dados.versao;
      document.title = `Traslado ${dados.versao}`;
      el.saida.value = dados.saida_padrao;
      el.idiomas.value = dados.idioma_padrao;
      proximo = dados.proximo;  // uma página recarregada não reproduz eventos de outra
    } catch (erro) {
      sessaoEncerrada(`Não foi possível iniciar a sessão: ${erro.message}`);
      return;
    }
    acompanhar();
    estado("Verificando instalação…");
    await iniciar("/api/verificar", { opcoes: opcoes() }, false);
  }
  comecar();
})();
