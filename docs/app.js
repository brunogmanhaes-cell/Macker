(function () {
  "use strict";

  var REPO_API_URL = "https://api.github.com/repos/brunogmanhaes-cell/Macker/releases/latest";
  var FALLBACK_RELEASE_URL = "https://github.com/brunogmanhaes-cell/Macker/releases/latest";
  var LANG_STORAGE_KEY = "macker_lang";
  var RELEASE_CACHE_KEY = "macker_latest_release_v1";
  var CACHE_TTL_MS = 10 * 60 * 1000;
  var FETCH_TIMEOUT_MS = 5000;

  var SETUP_ASSET_RE = /^Macker-Setup-v[^/]+-win64\.exe$/i;
  var PORTABLE_ASSET_RE = /^Macker-Portable-v[^/]+-win64\.zip$/i;

  var TRANSLATIONS = {
    "pt-BR": {
      "meta.title": "Macker — Macros e Auto Clicker para Windows",
      "skip.content": "Pular para o conteúdo",
      "brand.logo.alt": "Macker",
      "nav.main.aria": "Navegação principal",
      "nav.demo": "Demo",
      "nav.features": "Recursos",
      "nav.timeline": "Timeline",
      "nav.comparison": "Comparativo",
      "nav.gallery": "Telas",
      "nav.download": "Download",
      "hero.badge": "Windows 10 & 11 · 64-bit",
      "hero.title": "Melhor Macro & Auto Clicker disponível",
      "hero.subtitle": "Grave teclas simultâneas, edite tudo em uma timeline visual e dispare cliques a 10 ms — leve, rápido e direto ao ponto.",
      "hero.cta.setup": "Baixar Instalador",
      "hero.cta.portable": "Versão Portátil",
      "hero.copy": "Copiar",
      "hero.copied": "Comando copiado!",
      "hero.copyFail": "Copie o comando acima manualmente.",
      "hero.release.fallback": "Disponível no GitHub Releases com instalador nativo ou pacote portátil.",
      "hero.release.loaded": "Última versão:",
      "hero.shot.alt": "Macker exibindo a timeline visual com múltiplas teclas simultâneas",
      "demo.eyebrow": "Prévia visual",
      "demo.title": "Veja funcionando antes de baixar",
      "demo.desc": "Clique em reproduzir para assistir à simulação visual — não mexe no seu mouse nem no teclado.",
      "demo.macro.title": "Macro (WASD + Mouse)",
      "demo.macro.play": "Reproduzir",
      "demo.macro.stop": "Parar",
      "demo.macro.shot.alt": "Macro WASD Combo configurada na timeline do Macker",
      "demo.clicker.title": "Auto Clicker",
      "demo.clicker.play": "Iniciar",
      "demo.clicker.stop": "Parar",
      "demo.clicker.count": "Cliques:",
      "demo.clicker.pip.alt": "Auto Clicker no modo PiP do Macker",
      "demo.clicker.speed": "Ritmo visual",
      "demo.clicker.speed_group.aria": "Ritmo visual do Auto Clicker",
      "demo.clicker.speed_normal": "Normal (4/s)",
      "demo.clicker.speed_fast": "Rápido (10 ms)",
      "demo.state.idle": "Parado",
      "demo.state.running": "Reproduzindo",
      "demo.disclaimer": "Animação 100% visual — seu mouse e seu teclado reais não são alterados.",
      "s2.eyebrow": "Gravação",
      "s2.title": "Feito para combos reais, não só listas",
      "s2.desc": "Segure W enquanto aperta Space e Ctrl — cada tecla mantém seu próprio início e duração exatos.",
      "s2.card1.title": "Teclas simultâneas",
      "s2.card1.body": "Distingue Enter de NumEnter, ignora repetições acidentais e mantém o ritmo original da sua gravação.",
      "s2.card2.title": "Filtros antes de gravar",
      "s2.card2.body": "Escolha gravar só teclado, só cliques ou movimento completo do mouse para manter arquivos enxutos.",
      "s2.card3.title": "Variação opcional",
      "s2.card3.body": "Reprodução exata por padrão. Quando precisar, ative variação sutil de tempo e trajetórias suaves.",
      "s3.eyebrow": "Controle",
      "s3.title": "Troque de janela sem sustos",
      "s3.desc": "Amarre a macro a um programa específico. Saiu do foco? Tudo pausa e solta as teclas na hora.",
      "s3.card1.title": "Pausa por foco",
      "s3.card1.body": "Deu Alt+Tab? Nenhuma tecla fica presa e nenhum clique vai parar no lugar errado.",
      "s3.card2.title": "Pausa ao mexer",
      "s3.card2.body": "Opcionalmente pause ou pare assim que você assumir o mouse ou o teclado de volta.",
      "s3.card3.title": "Atalhos seguros",
      "s3.card3.body": "Defina seus próprios atalhos globais com aviso imediato contra duplicatas e conflitos do Windows.",
      "s4.eyebrow": "Auto Clicker",
      "s4.title": "Cliques e teclas a 10 ms sem pesar o PC",
      "s4.desc": "Use botões esquerdo, direito, meio, X1 e X2 — ou troque para repetição automática de qualquer tecla.",
      "s4.li1": "Presets salvos para alternar configurações em um clique.",
      "s4.li2": "Modo segurar (Hold) para disparar só enquanto o atalho estiver pressionado.",
      "s4.li3": "Mira na tela para fixar coordenadas sem clicar por baixo.",
      "s4.shot.alt": "Aba Auto Clicker do Macker configurada em 10 ms",
      "s5.eyebrow": "Aparência",
      "s5.title": "Edite como áudio. Deixe com a sua cara.",
      "s5.desc": "Alterne entre tabela e timeline visual com zoom, alinhamento de 10 ms e arraste em grupo com desfazer em um único passo.",
      "s5.li1": "8 temas prontos e editor completo de cores com prévia ao vivo.",
      "s5.li2": "Importe e exporte temas personalizados em JSON.",
      "s5.li3": "Interface fluida em português e inglês.",
      "s5.shot.themes.alt": "Editor de temas personalizados do Macker com prévia ao vivo",
      "s6.eyebrow": "Fluxo",
      "s6.title": "Sempre à mão, fora do caminho",
      "s6.desc": "Recolha o app para um mini painel flutuante ou encontre qualquer macro, tema ou perfil pressionando Ctrl+K.",
      "s6.li1": "Mini janela flutuante com opacidade ajustável e troca rápida entre Macro e Clicker.",
      "s6.li2": "Perfis por jogo ou aplicativo que trocam alvo, tema e atalhos juntos.",
      "s6.li3": "Biblioteca organizada em pastas com busca, favoritos e tags.",
      "s6.shot.palette.alt": "Paleta de comandos Ctrl+K do Macker filtrando macros",
      "s6.shot.pip.alt": "Mini janela flutuante PiP do Macker",
      "s7.eyebrow": "Comparativo",
      "s7.title": "Por que usar o Macker",
      "s7.desc": "O que você leva em relação aos gravadores comuns do Windows.",
      "s7.th.criterion": "Recurso",
      "s7.th.macker": "Macker",
      "s7.th.traditional": "Gravadores comuns",
      "s7.r1.k": "Teclas simultâneas e timeline",
      "s7.r1.a": "Sim, edição visual completa",
      "s7.r1.b": "Lista simples sequencial",
      "s7.r2.k": "Pausa ao trocar de janela",
      "s7.r2.a": "Automática e integrada",
      "s7.r2.b": "Raro ou manual",
      "s7.r3.k": "Drivers extras no Windows",
      "s7.r3.a": "Não instala nada",
      "s7.r3.b": "Alguns exigem driver",
      "s7.r4.k": "Anúncios e telemetria",
      "s7.r4.a": "Zero, 100% offline",
      "s7.r4.b": "Comum em versões grátis",
      "s7.r5.k": "Instalador e versão portátil",
      "s7.r5.a": "Os dois + WinGet",
      "s7.r5.b": "Apenas instalador",
      "s7.r6.k": "Idiomas",
      "s7.r6.a": "Português e inglês",
      "s7.r6.b": "Geralmente só inglês",
      "s7.r7.k": "Preço",
      "s7.r7.a": "Gratuito e aberto",
      "s7.r7.b": "Pago ou com travas",
      "s8.eyebrow": "Desempenho",
      "s8.title": "Leve mesmo em macros gigantes",
      "s8.desc": "Números medidos localmente na última execução completa de referência.",
      "s8.b1.label": "Desvio do timer (modo econômico)",
      "s8.b1.sub": "Intervalo de 10 ms",
      "s8.b2.label": "Desvio do timer (modo preciso)",
      "s8.b2.sub": "Intervalo de 10 ms",
      "s8.b3.label": "Cliques por segundo",
      "s8.b3.sub": "Limite seguro de 10 ms",
      "s8.b4.label": "Uso de CPU",
      "s8.b4.sub": "Durante 10 ms contínuo",
      "s8.b5.label": "10.000 eventos (agenda)",
      "s8.b5.sub": "Preparação para reprodução",
      "s8.b6.label": "10.000 eventos (timeline)",
      "s8.b6.sub": "Renderização da tela",
      "s8.note": "Execute o benchmark no seu próprio computador quando quiser comparar os números.",
      "s9.eyebrow": "Telas",
      "s9.title": "O app por dentro",
      "s9.desc": "Interface pensada para produtividade e jogos.",
      "s9.c1.alt": "Tela principal do Macker com timeline visual",
      "s9.c1": "Timeline visual com faixas por tecla e alinhamento de 10 ms.",
      "s9.c2.alt": "Tela do Auto Clicker no Macker",
      "s9.c2": "Auto Clicker e repetidor de teclas em um só lugar.",
      "s9.c3.alt": "Editor de temas no Macker",
      "s9.c3": "Editor de temas com prévia ao vivo e temas em JSON.",
      "s10.title": "Pronto para usar no Windows",
      "s10.body": "Baixe a versão mais recente no GitHub. Se preferir, confira o hash SHA-256 do instalador pelo PowerShell:",
      "s10.cta": "Ver Releases no GitHub",
      "s10.repo": "Código-fonte",
      "footer.logo.alt": "Macker",
      "footer.copy": "Macker · Software livre para Windows",
      "lightbox.dialog.aria": "Visualização ampliada",
      "lightbox.close": "Fechar imagem",
      "lightbox.img.alt": "Pré-visualização ampliada da tela do Macker"
    },
    "en-US": {
      "meta.title": "Macker — Macros & Auto Clicker for Windows",
      "skip.content": "Skip to content",
      "brand.logo.alt": "Macker",
      "nav.main.aria": "Main navigation",
      "nav.demo": "Demo",
      "nav.features": "Features",
      "nav.timeline": "Timeline",
      "nav.comparison": "Compare",
      "nav.gallery": "Screenshots",
      "nav.download": "Download",
      "hero.badge": "Windows 10 & 11 · 64-bit",
      "hero.title": "The Best Macro & Auto Clicker Available",
      "hero.subtitle": "Record simultaneous keys, edit everything on a visual timeline, and fire clicks at 10 ms — fast, light, and straight to the point.",
      "hero.cta.setup": "Download Installer",
      "hero.cta.portable": "Portable Version",
      "hero.copy": "Copy",
      "hero.copied": "Command copied!",
      "hero.copyFail": "Copy the command above manually.",
      "hero.release.fallback": "Available on GitHub Releases as an installer or portable archive.",
      "hero.release.loaded": "Latest release:",
      "hero.shot.alt": "Macker displaying the visual timeline with simultaneous key presses",
      "demo.eyebrow": "Visual preview",
      "demo.title": "See it in action before downloading",
      "demo.desc": "Click play to watch the visual simulation — it never moves your real mouse or keyboard.",
      "demo.macro.title": "Macro (WASD + Mouse)",
      "demo.macro.play": "Play",
      "demo.macro.stop": "Stop",
      "demo.macro.shot.alt": "WASD Combo macro configured in the Macker timeline",
      "demo.clicker.title": "Auto Clicker",
      "demo.clicker.play": "Start",
      "demo.clicker.stop": "Stop",
      "demo.clicker.count": "Clicks:",
      "demo.clicker.pip.alt": "Auto Clicker running inside Macker PiP mode",
      "demo.clicker.speed": "Visual speed",
      "demo.clicker.speed_group.aria": "Auto Clicker visual speed",
      "demo.clicker.speed_normal": "Normal (4/s)",
      "demo.clicker.speed_fast": "Fast (10 ms)",
      "demo.state.idle": "Idle",
      "demo.state.running": "Playing",
      "demo.disclaimer": "100% visual animation — your real mouse and keyboard stay untouched.",
      "s2.eyebrow": "Recording",
      "s2.title": "Built for real combos, not flat lists",
      "s2.desc": "Hold W while tapping Space and Ctrl — every key keeps its own exact start time and duration.",
      "s2.card1.title": "Simultaneous keys",
      "s2.card1.body": "Tells Enter apart from NumEnter, ignores accidental auto-repeats, and keeps your original rhythm.",
      "s2.card2.title": "Capture filters",
      "s2.card2.body": "Choose keyboard only, clicks only, or full mouse movement to keep macro files small and clean.",
      "s2.card3.title": "Optional variation",
      "s2.card3.body": "Exact playback by default. Turn on subtle timing jitter and smooth curves whenever you want.",
      "s3.eyebrow": "Control",
      "s3.title": "Switch windows without surprises",
      "s3.desc": "Lock playback to a target app. Lose focus? Everything pauses and releases held keys immediately.",
      "s3.card1.title": "Focus pause",
      "s3.card1.body": "Hit Alt+Tab? No stuck keys and no stray clicks landing in the wrong window.",
      "s3.card2.title": "Yield on input",
      "s3.card2.body": "Optionally pause or stop the moment you take back control of your mouse or keyboard.",
      "s3.card3.title": "Safe hotkeys",
      "s3.card3.body": "Assign your own global shortcuts with instant warnings for duplicates and Windows conflicts.",
      "s4.eyebrow": "Auto Clicker",
      "s4.title": "10 ms clicks and keys with low overhead",
      "s4.desc": "Use left, right, middle, X1, and X2 buttons — or switch to automatic repeating for any key.",
      "s4.li1": "Saved presets to switch setups in one click.",
      "s4.li2": "Hold mode to run only while your trigger is pressed.",
      "s4.li3": "Screen crosshair to pick exact coordinates without clicking underneath.",
      "s4.shot.alt": "Macker Auto Clicker tab configured at 10 ms",
      "s5.eyebrow": "Appearance",
      "s5.title": "Edit like audio. Make it yours.",
      "s5.desc": "Flip between table and visual timeline with zoom, 10 ms snapping, and multi-select drag with single-step undo.",
      "s5.li1": "8 built-in themes plus a full color editor with live preview.",
      "s5.li2": "Import and export custom themes as JSON.",
      "s5.li3": "Smooth interface in English and Portuguese.",
      "s5.shot.themes.alt": "Macker custom theme editor with live preview",
      "s6.eyebrow": "Workflow",
      "s6.title": "Always handy, never in the way",
      "s6.desc": "Collapse into a floating mini panel or jump to any macro, theme, or profile with Ctrl+K.",
      "s6.li1": "Floating mini window with adjustable opacity and quick Macro / Clicker switch.",
      "s6.li2": "Per-game or per-app profiles that switch target, theme, and hotkeys together.",
      "s6.li3": "Folder-based library with search, favorites, and tags.",
      "s6.shot.palette.alt": "Macker Ctrl+K command palette filtering macros",
      "s6.shot.pip.alt": "Macker floating mini PiP window",
      "s7.eyebrow": "Compare",
      "s7.title": "Why Macker",
      "s7.desc": "How it stacks up against typical Windows macro recorders.",
      "s7.th.criterion": "Feature",
      "s7.th.macker": "Macker",
      "s7.th.traditional": "Typical recorders",
      "s7.r1.k": "Simultaneous keys & timeline",
      "s7.r1.a": "Yes, full visual editing",
      "s7.r1.b": "Flat sequential list",
      "s7.r2.k": "Pause on window switch",
      "s7.r2.a": "Automatic & built-in",
      "s7.r2.b": "Rare or manual",
      "s7.r3.k": "Extra Windows drivers",
      "s7.r3.a": "None installed",
      "s7.r3.b": "Some install drivers",
      "s7.r4.k": "Ads & telemetry",
      "s7.r4.a": "None, 100% offline",
      "s7.r4.b": "Common in free tiers",
      "s7.r5.k": "Installer & portable build",
      "s7.r5.a": "Both + WinGet",
      "s7.r5.b": "Installer only",
      "s7.r6.k": "Languages",
      "s7.r6.a": "English & Portuguese",
      "s7.r6.b": "Usually English only",
      "s7.r7.k": "Price",
      "s7.r7.a": "Free & open",
      "s7.r7.b": "Paid or paywalled",
      "s8.eyebrow": "Performance",
      "s8.title": "Stays fast on massive macros",
      "s8.desc": "Numbers measured locally on the latest full reference run.",
      "s8.b1.label": "Timer drift (eco mode)",
      "s8.b1.sub": "10 ms interval",
      "s8.b2.label": "Timer drift (precise mode)",
      "s8.b2.sub": "10 ms interval",
      "s8.b3.label": "Clicks per second",
      "s8.b3.sub": "10 ms safe floor",
      "s8.b4.label": "CPU usage",
      "s8.b4.sub": "Continuous 10 ms run",
      "s8.b5.label": "10,000 events (schedule)",
      "s8.b5.sub": "Playback preparation",
      "s8.b6.label": "10,000 events (timeline)",
      "s8.b6.sub": "Screen rendering",
      "s8.note": "Run the benchmark on your own machine anytime to compare numbers.",
      "s9.eyebrow": "Screenshots",
      "s9.title": "Inside the app",
      "s9.desc": "Interface built for productivity and gaming.",
      "s9.c1.alt": "Main Macker window showing the visual timeline",
      "s9.c1": "Visual timeline with per-key lanes and 10 ms snapping.",
      "s9.c2.alt": "Auto Clicker screen in Macker",
      "s9.c2": "Auto Clicker and key repeater in one place.",
      "s9.c3.alt": "Theme editor in Macker",
      "s9.c3": "Theme editor with live preview and JSON export.",
      "s10.title": "Ready for Windows",
      "s10.body": "Grab the latest build on GitHub. If you want, verify the installer SHA-256 hash in PowerShell:",
      "s10.cta": "View GitHub Releases",
      "s10.repo": "Source code",
      "footer.logo.alt": "Macker",
      "footer.copy": "Macker · Free software for Windows",
      "lightbox.dialog.aria": "Expanded image view",
      "lightbox.close": "Close image",
      "lightbox.img.alt": "Expanded Macker screenshot preview"
    }
  };

  var currentLang = "pt-BR";

  function safeStorageGet(storage, key) {
    try {
      return storage ? storage.getItem(key) : null;
    } catch (_err) {
      return null;
    }
  }

  function safeStorageSet(storage, key, value) {
    try {
      if (storage) {
        storage.setItem(key, value);
      }
    } catch (_err) {
      // Ignore storage quota or privacy-mode errors
    }
  }

  function isSafeGithubUrl(url) {
    return (
      typeof url === "string" &&
      url.startsWith("https://github.com/brunogmanhaes-cell/Macker/")
    );
  }

  function formatBytesMb(bytes) {
    if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes <= 0) {
      return "";
    }
    var mb = bytes / (1024 * 1024);
    return mb.toFixed(1) + " MB";
  }

  function applyLanguage(lang) {
    var resolved = TRANSLATIONS[lang] ? lang : "pt-BR";
    currentLang = resolved;
    var dict = TRANSLATIONS[resolved];

    document.documentElement.lang = resolved;
    if (dict["meta.title"]) {
      document.title = dict["meta.title"];
    }

    var textNodes = document.querySelectorAll("[data-i18n]");
    for (var i = 0; i < textNodes.length; i += 1) {
      var el = textNodes[i];
      var key = el.getAttribute("data-i18n");
      if (key && dict[key]) {
        el.textContent = dict[key];
      }
    }

    var altNodes = document.querySelectorAll("[data-i18n-alt]");
    for (var j = 0; j < altNodes.length; j += 1) {
      var img = altNodes[j];
      var altKey = img.getAttribute("data-i18n-alt");
      if (altKey && dict[altKey]) {
        img.setAttribute("alt", dict[altKey]);
      }
    }

    var ariaNodes = document.querySelectorAll("[data-i18n-aria-label]");
    for (var a = 0; a < ariaNodes.length; a += 1) {
      var ariaEl = ariaNodes[a];
      var ariaKey = ariaEl.getAttribute("data-i18n-aria-label");
      if (ariaKey && dict[ariaKey]) {
        ariaEl.setAttribute("aria-label", dict[ariaKey]);
      }
    }

    var imgSrcAttr = resolved === "en-US" ? "data-src-en" : "data-src-pt";
    var localizedImgs = document.querySelectorAll("img[data-src-pt][data-src-en]");
    for (var m = 0; m < localizedImgs.length; m += 1) {
      var locImg = localizedImgs[m];
      var nextSrc = locImg.getAttribute(imgSrcAttr);
      if (nextSrc) {
        locImg.setAttribute("src", nextSrc);
      }
    }

    var buttons = document.querySelectorAll("[data-lang-switch]");
    for (var k = 0; k < buttons.length; k += 1) {
      var btn = buttons[k];
      var target = btn.getAttribute("data-lang-switch");
      btn.setAttribute("aria-pressed", target === resolved ? "true" : "false");
    }

    var statusEl = document.getElementById("release-status");
    if (statusEl && statusEl.dataset.version) {
      statusEl.textContent = dict["hero.release.loaded"] + " " + statusEl.dataset.version;
    }

    if (typeof syncDemoLabels === "function") {
      syncDemoLabels();
    }

    safeStorageSet(window.localStorage, LANG_STORAGE_KEY, resolved);
  }

  function applyReleaseMetadata(data) {
    if (!data || typeof data !== "object") {
      return;
    }

    var tag = typeof data.tag_name === "string" ? data.tag_name.trim() : "";
    var releaseUrl = isSafeGithubUrl(data.html_url) ? data.html_url : FALLBACK_RELEASE_URL;
    var assets = Array.isArray(data.assets) ? data.assets : [];

    var setupAsset = null;
    var portableAsset = null;
    for (var i = 0; i < assets.length; i += 1) {
      var asset = assets[i];
      if (!asset || typeof asset !== "object") {
        continue;
      }
      var name = typeof asset.name === "string" ? asset.name : "";
      var dlUrl = asset.browser_download_url;
      if (!isSafeGithubUrl(dlUrl)) {
        continue;
      }
      if (!setupAsset && SETUP_ASSET_RE.test(name)) {
        setupAsset = asset;
      } else if (!portableAsset && PORTABLE_ASSET_RE.test(name)) {
        portableAsset = asset;
      }
    }

    var setupLink = document.getElementById("download-setup");
    var setupMeta = document.getElementById("download-setup-meta");
    if (setupLink && setupAsset && isSafeGithubUrl(setupAsset.browser_download_url)) {
      setupLink.href = setupAsset.browser_download_url;
      if (setupMeta) {
        var setupSize = formatBytesMb(setupAsset.size);
        var setupText = tag ? (setupSize ? tag + " · " + setupSize : tag) : setupSize;
        if (setupText) {
          setupMeta.textContent = setupText;
        }
      }
    } else if (setupLink) {
      setupLink.href = releaseUrl;
    }

    var portableLink = document.getElementById("download-portable");
    var portableMeta = document.getElementById("download-portable-meta");
    if (portableLink && portableAsset && isSafeGithubUrl(portableAsset.browser_download_url)) {
      portableLink.href = portableAsset.browser_download_url;
      if (portableMeta) {
        var portableSize = formatBytesMb(portableAsset.size);
        var portableText = tag ? (portableSize ? tag + " · " + portableSize : tag) : portableSize;
        if (portableText) {
          portableMeta.textContent = portableText;
        }
      }
    } else if (portableLink) {
      portableLink.href = releaseUrl;
    }

    var shaCmd = document.getElementById("sha256-cmd");
    if (shaCmd) {
      var targetFileName =
        setupAsset && typeof setupAsset.name === "string" && setupAsset.name
          ? setupAsset.name
          : /^v\d/.test(tag)
            ? "Macker-Setup-" + tag + "-win64.exe"
            : "";
      if (targetFileName) {
        shaCmd.textContent = "Get-FileHash -Algorithm SHA256 .\\" + targetFileName;
      }
    }

    var statusEl = document.getElementById("release-status");
    if (statusEl && tag) {
      statusEl.dataset.version = tag;
      statusEl.textContent = TRANSLATIONS[currentLang]["hero.release.loaded"] + " " + tag;
    }
  }

  function loadLatestRelease() {
    var cachedRaw = safeStorageGet(window.sessionStorage, RELEASE_CACHE_KEY);
    if (cachedRaw) {
      try {
        var cached = JSON.parse(cachedRaw);
        if (
          cached &&
          typeof cached.ts === "number" &&
          Date.now() - cached.ts < CACHE_TTL_MS &&
          cached.data
        ) {
          applyReleaseMetadata(cached.data);
          return;
        }
      } catch (_err) {
        // Ignore corrupted cache
      }
    }

    if (typeof window.fetch !== "function" || typeof window.AbortController !== "function") {
      return;
    }

    var controller = new window.AbortController();
    var timerId = window.setTimeout(function () {
      controller.abort();
    }, FETCH_TIMEOUT_MS);

    window
      .fetch(REPO_API_URL, {
        method: "GET",
        headers: { Accept: "application/vnd.github+json" },
        signal: controller.signal
      })
      .then(function (response) {
        if (!response || !response.ok) {
          // Silently preserve static fallback on 403 rate-limit or any non-2xx response
          return null;
        }
        return response.json();
      })
      .then(function (payload) {
        if (!payload || typeof payload !== "object") {
          return;
        }
        applyReleaseMetadata(payload);
        safeStorageSet(
          window.sessionStorage,
          RELEASE_CACHE_KEY,
          JSON.stringify({ ts: Date.now(), data: payload })
        );
      })
      .catch(function () {
        // Silently preserve static fallback on network errors, offline, or abort timeout
      })
      .finally(function () {
        window.clearTimeout(timerId);
      });
  }

  function initCopyButton() {
    var copyBtn = document.getElementById("copy-winget");
    var cmdEl = document.getElementById("winget-cmd");
    var statusEl = document.getElementById("copy-status");
    if (!copyBtn || !cmdEl) {
      return;
    }

    copyBtn.addEventListener("click", function () {
      var text = cmdEl.textContent ? cmdEl.textContent.trim() : "winget install Macker.Macker";
      var okMsg = TRANSLATIONS[currentLang]["hero.copied"];
      var failMsg = TRANSLATIONS[currentLang]["hero.copyFail"];

      var showStatus = function (msg) {
        if (statusEl) {
          statusEl.textContent = msg;
        }
      };

      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        navigator.clipboard
          .writeText(text)
          .then(function () {
            showStatus(okMsg);
          })
          .catch(function () {
            fallbackCopy(text, showStatus, okMsg, failMsg);
          });
      } else {
        fallbackCopy(text, showStatus, okMsg, failMsg);
      }
    });
  }

  function fallbackCopy(text, showStatus, okMsg, failMsg) {
    try {
      var textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.setAttribute("readonly", "");
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      var ok = document.execCommand("copy");
      document.body.removeChild(textarea);
      showStatus(ok ? okMsg : failMsg);
    } catch (_err) {
      showStatus(failMsg);
    }
  }

  function initLanguageToggle() {
    var buttons = document.querySelectorAll("[data-lang-switch]");
    for (var i = 0; i < buttons.length; i += 1) {
      buttons[i].addEventListener("click", function (event) {
        var lang = event.currentTarget.getAttribute("data-lang-switch");
        applyLanguage(lang);
      });
    }

    var savedLang = safeStorageGet(window.localStorage, LANG_STORAGE_KEY);
    if (savedLang && TRANSLATIONS[savedLang]) {
      applyLanguage(savedLang);
    } else {
      applyLanguage("pt-BR");
    }
  }

  var syncDemoLabels = null;

  function triggerRipple(el, x, y) {
    if (!el) {
      return;
    }
    if (typeof x === "number" && typeof y === "number") {
      el.style.left = x + "px";
      el.style.top = y + "px";
    }
    el.classList.remove("is-animating");
    // Force reflow so the CSS keyframe animation restarts cleanly on every click pulse.
    void el.offsetWidth;
    el.classList.add("is-animating");
  }

  function initInteractiveDemos() {
    var macroBtn = document.getElementById("demo-macro-toggle");
    var macroStatus = document.getElementById("demo-macro-status");
    var macroStage = document.getElementById("demo-macro-stage");
    var macroCursor = document.getElementById("demo-macro-cursor");
    var macroRipple = document.getElementById("demo-macro-ripple");
    var keyEls = {
      w: document.getElementById("demo-key-w"),
      a: document.getElementById("demo-key-a"),
      s: document.getElementById("demo-key-s"),
      d: document.getElementById("demo-key-d")
    };
    var barEls = {
      w: document.getElementById("demo-bar-w"),
      a: document.getElementById("demo-bar-a"),
      s: document.getElementById("demo-bar-s"),
      d: document.getElementById("demo-bar-d")
    };
    var trailEls = [
      document.getElementById("demo-trail-0"),
      document.getElementById("demo-trail-1"),
      document.getElementById("demo-trail-2"),
      document.getElementById("demo-trail-3")
    ];

    var clickerBtn = document.getElementById("demo-clicker-toggle");
    var clickerCountEl = document.getElementById("demo-clicker-count");
    var clickerCursor = document.getElementById("demo-clicker-cursor");
    var clickerTarget = document.getElementById("demo-clicker-target");
    var mouseLmb = document.getElementById("demo-mouse-lmb");
    var speedNormalBtn = document.getElementById("demo-clicker-speed-normal");
    var speedFastBtn = document.getElementById("demo-clicker-speed-fast");
    var pipDemoImg = document.getElementById("demo-pip-img");
    var ripples = [
      document.getElementById("demo-click-ripple-0"),
      document.getElementById("demo-click-ripple-1"),
      document.getElementById("demo-click-ripple-2")
    ];

    var macroRunning = false;
    var macroRaf = 0;
    var macroStart = 0;
    var macroCycleMs = 4800;
    var macroLastBeat = -1;
    var macroSchedule = {
      w: [
        [100, 2200],
        [2700, 4400]
      ],
      d: [
        [550, 1250],
        [3500, 4200]
      ],
      a: [
        [1500, 2150],
        [2850, 3400]
      ],
      s: [[2250, 2750]]
    };

    var clickerRunning = false;
    var clickerRaf = 0;
    var clickerLastPulse = 0;
    var clickerLastTick = 0;
    var clickerCount = 0;
    var clickerSpeed = "normal";
    var rippleIdx = 0;
    var releaseTimer = 0;

    function isKeyDown(name, t) {
      var ranges = macroSchedule[name] || [];
      for (var i = 0; i < ranges.length; i += 1) {
        if (t >= ranges[i][0] && t <= ranges[i][1]) {
          return true;
        }
      }
      return false;
    }

    function positionMacroOrbit(angle, showTrail) {
      if (!macroStage || !macroCursor) {
        return { x: 0, y: 0 };
      }
      var rect = macroStage.getBoundingClientRect();
      var cx = (rect.width || 440) / 2;
      var cy = (rect.height || 300) / 2;
      var rx = Math.min(143, Math.max(106, cx - 34));
      var ry = Math.min(98, Math.max(76, cy - 32));
      var x = cx + Math.cos(angle) * rx;
      var y = cy + Math.sin(angle) * ry;
      macroCursor.style.transform = "translate(" + (x - 5) + "px, " + (y - 3) + "px)";

      for (var i = 0; i < trailEls.length; i += 1) {
        var dot = trailEls[i];
        if (!dot) {
          continue;
        }
        if (!showTrail) {
          dot.style.opacity = "0";
          continue;
        }
        var lag = angle - (i + 1) * 0.19;
        var dx = cx + Math.cos(lag) * rx;
        var dy = cy + Math.sin(lag) * ry;
        dot.style.transform = "translate(" + dx + "px, " + dy + "px)";
        dot.style.opacity = String(0.55 - i * 0.12);
      }
      return { x: x, y: y };
    }

    function resetMacroVisuals() {
      var names = ["w", "a", "s", "d"];
      for (var i = 0; i < names.length; i += 1) {
        var k = names[i];
        if (keyEls[k]) {
          keyEls[k].classList.remove("is-pressed");
        }
        if (barEls[k]) {
          barEls[k].classList.remove("is-pressed");
        }
      }
      if (macroCursor) {
        macroCursor.classList.remove("is-clicking");
      }
      if (macroRipple) {
        macroRipple.classList.remove("is-animating");
      }
      positionMacroOrbit(-Math.PI / 4, false);
    }

    function syncPipDemoImage() {
      if (!pipDemoImg) {
        return;
      }
      var isEn = currentLang === "en-US";
      var attrName =
        clickerSpeed === "fast"
          ? isEn
            ? "data-src-fast-en"
            : "data-src-fast-pt"
          : isEn
            ? "data-src-normal-en"
            : "data-src-normal-pt";
      var nextPipSrc = pipDemoImg.getAttribute(attrName);
      if (nextPipSrc) {
        pipDemoImg.setAttribute("src", nextPipSrc);
      }
    }

    function updateLabels() {
      var dict = TRANSLATIONS[currentLang] || TRANSLATIONS["pt-BR"];
      if (macroBtn) {
        macroBtn.textContent = macroRunning ? dict["demo.macro.stop"] : dict["demo.macro.play"];
        macroBtn.setAttribute("aria-pressed", macroRunning ? "true" : "false");
        macroBtn.classList.toggle("is-active", macroRunning);
      }
      if (macroStatus) {
        macroStatus.textContent = macroRunning ? dict["demo.state.running"] : dict["demo.state.idle"];
        macroStatus.classList.toggle("is-running", macroRunning);
      }
      if (clickerBtn) {
        clickerBtn.textContent = clickerRunning ? dict["demo.clicker.stop"] : dict["demo.clicker.play"];
        clickerBtn.setAttribute("aria-pressed", clickerRunning ? "true" : "false");
        clickerBtn.classList.toggle("is-active", clickerRunning);
      }
      if (clickerCountEl) {
        clickerCountEl.textContent = dict["demo.clicker.count"] + " " + Math.floor(clickerCount);
        clickerCountEl.classList.toggle("is-running", clickerRunning);
      }
      syncPipDemoImage();
    }

    syncDemoLabels = updateLabels;

    function macroFrame(now) {
      if (!macroRunning) {
        return;
      }
      if (!macroStart) {
        macroStart = now;
      }
      var elapsed = now - macroStart;
      var t = elapsed % macroCycleMs;
      var names = ["w", "a", "s", "d"];
      for (var i = 0; i < names.length; i += 1) {
        var k = names[i];
        var pressed = isKeyDown(k, t);
        if (keyEls[k]) {
          keyEls[k].classList.toggle("is-pressed", pressed);
        }
        if (barEls[k]) {
          barEls[k].classList.toggle("is-pressed", pressed);
        }
      }

      var angle = -Math.PI / 4 + (t / macroCycleMs) * Math.PI * 2;
      var pos = positionMacroOrbit(angle, true);
      var beat = Math.floor(elapsed / 2400);
      if (t >= 950 && t <= 1080 && beat * 2 !== macroLastBeat) {
        macroLastBeat = beat * 2;
        if (macroCursor) {
          macroCursor.classList.add("is-clicking");
        }
        triggerRipple(macroRipple, pos.x, pos.y);
      } else if (t >= 3250 && t <= 3380 && beat * 2 + 1 !== macroLastBeat) {
        macroLastBeat = beat * 2 + 1;
        if (macroCursor) {
          macroCursor.classList.add("is-clicking");
        }
        triggerRipple(macroRipple, pos.x, pos.y);
      } else if (macroCursor && !((t >= 950 && t <= 1120) || (t >= 3250 && t <= 3420))) {
        macroCursor.classList.remove("is-clicking");
      }

      macroRaf = window.requestAnimationFrame(macroFrame);
    }

    function setMacroRunning(next) {
      macroRunning = next;
      if (macroRaf) {
        window.cancelAnimationFrame(macroRaf);
        macroRaf = 0;
      }
      if (macroRunning) {
        macroStart = 0;
        macroLastBeat = -1;
        macroRaf = window.requestAnimationFrame(macroFrame);
      } else {
        resetMacroVisuals();
      }
      updateLabels();
    }

    function clearClickerHit() {
      if (clickerCursor) {
        clickerCursor.classList.remove("is-clicking");
      }
      if (clickerTarget) {
        clickerTarget.classList.remove("is-hit");
      }
      if (mouseLmb) {
        mouseLmb.classList.remove("is-pressed");
      }
    }

    function fireClickerPulse() {
      if (clickerCursor) {
        clickerCursor.classList.add("is-clicking");
      }
      if (clickerTarget) {
        clickerTarget.classList.add("is-hit");
      }
      if (mouseLmb) {
        mouseLmb.classList.add("is-pressed");
      }
      triggerRipple(ripples[rippleIdx]);
      rippleIdx = (rippleIdx + 1) % ripples.length;
      if (releaseTimer) {
        window.clearTimeout(releaseTimer);
      }
      releaseTimer = window.setTimeout(clearClickerHit, clickerSpeed === "fast" ? 50 : 95);
    }

    function clickerFrame(now) {
      if (!clickerRunning) {
        return;
      }
      if (!clickerLastTick) {
        clickerLastTick = now;
        clickerLastPulse = now;
        clickerCount += 1;
        fireClickerPulse();
        updateLabels();
      } else {
        var dt = Math.min(200, now - clickerLastTick);
        clickerLastTick = now;
        var pulseEveryMs = clickerSpeed === "fast" ? 95 : 250;
        if (clickerSpeed === "fast") {
          clickerCount += dt / 10;
        }
        if (now - clickerLastPulse >= pulseEveryMs) {
          clickerLastPulse = now;
          if (clickerSpeed === "normal") {
            clickerCount += 1;
          }
          fireClickerPulse();
        }
        updateLabels();
      }
      clickerRaf = window.requestAnimationFrame(clickerFrame);
    }

    function setClickerRunning(next) {
      clickerRunning = next;
      if (clickerRaf) {
        window.cancelAnimationFrame(clickerRaf);
        clickerRaf = 0;
      }
      if (releaseTimer) {
        window.clearTimeout(releaseTimer);
        releaseTimer = 0;
      }
      if (clickerRunning) {
        clickerCount = 0;
        clickerLastTick = 0;
        clickerLastPulse = 0;
        clickerRaf = window.requestAnimationFrame(clickerFrame);
      } else {
        clearClickerHit();
      }
      updateLabels();
    }

    function setClickerSpeed(mode) {
      clickerSpeed = mode === "fast" ? "fast" : "normal";
      if (speedNormalBtn) {
        speedNormalBtn.setAttribute("aria-pressed", clickerSpeed === "normal" ? "true" : "false");
      }
      if (speedFastBtn) {
        speedFastBtn.setAttribute("aria-pressed", clickerSpeed === "fast" ? "true" : "false");
      }
      if (clickerRunning) {
        clickerLastPulse = 0;
      }
      syncPipDemoImage();
    }

    if (macroBtn) {
      macroBtn.addEventListener("click", function () {
        setMacroRunning(!macroRunning);
      });
    }
    if (clickerBtn) {
      clickerBtn.addEventListener("click", function () {
        setClickerRunning(!clickerRunning);
      });
    }
    if (speedNormalBtn) {
      speedNormalBtn.addEventListener("click", function () {
        setClickerSpeed("normal");
      });
    }
    if (speedFastBtn) {
      speedFastBtn.addEventListener("click", function () {
        setClickerSpeed("fast");
      });
    }

    window.addEventListener("resize", function () {
      if (!macroRunning) {
        positionMacroOrbit(-Math.PI / 4, false);
      }
    });

    resetMacroVisuals();
    updateLabels();
  }

  function initLightbox() {
    var lightbox = document.getElementById("image-lightbox");
    var lightboxImg = document.getElementById("lightbox-img");
    var lightboxCaption = document.getElementById("lightbox-caption");
    var closeBtn = document.getElementById("lightbox-close");
    if (!lightbox || !lightboxImg || !closeBtn) {
      return;
    }

    var lastFocused = null;
    var zoomables = document.querySelectorAll('img[data-zoomable="true"]');

    function openLightbox(sourceImg) {
      if (!sourceImg) {
        return;
      }
      var src = sourceImg.getAttribute("src");
      if (!src) {
        return;
      }
      var alt = sourceImg.getAttribute("alt") || "";
      lastFocused = sourceImg;
      lightboxImg.setAttribute("src", src);
      lightboxImg.setAttribute("alt", alt);
      if (lightboxCaption) {
        lightboxCaption.textContent = alt;
      }
      lightbox.hidden = false;
      lightbox.setAttribute("aria-hidden", "false");
      document.body.classList.add("lightbox-open");
      closeBtn.focus();
    }

    function closeLightbox() {
      if (lightbox.hidden) {
        return;
      }
      lightbox.hidden = true;
      lightbox.setAttribute("aria-hidden", "true");
      document.body.classList.remove("lightbox-open");
      if (lastFocused && typeof lastFocused.focus === "function") {
        lastFocused.focus();
      }
      lastFocused = null;
    }

    for (var i = 0; i < zoomables.length; i += 1) {
      (function (imgEl) {
        imgEl.addEventListener("click", function () {
          openLightbox(imgEl);
        });
        imgEl.addEventListener("keydown", function (event) {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            openLightbox(imgEl);
          }
        });
      })(zoomables[i]);
    }

    closeBtn.addEventListener("click", closeLightbox);
    lightbox.addEventListener("click", function (event) {
      if (event.target === lightbox) {
        closeLightbox();
      }
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !lightbox.hidden) {
        closeLightbox();
      }
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    initLanguageToggle();
    initCopyButton();
    initInteractiveDemos();
    initLightbox();
    loadLatestRelease();
  });
})();
