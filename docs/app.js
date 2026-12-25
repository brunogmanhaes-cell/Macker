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
      "meta.title": "Macker — Macro Recorder & Auto Clicker Nativo para Windows",
      "skip.content": "Pular para o conteúdo principal",
      "brand.logo.alt": "Logotipo do Macker",
      "nav.main.aria": "Navegação principal",
      "nav.features": "Recursos",
      "nav.timeline": "Timeline",
      "nav.comparison": "Comparativo",
      "nav.benchmarks": "Benchmarks",
      "nav.gallery": "Galeria",
      "nav.transparency": "Transparência",
      "hero.badge.os": "Windows 10/11 x64",
      "hero.badge.license": "GPL-3.0",
      "hero.badge.telemetry": "Zero Telemetria",
      "hero.title": "Automação desktop nativa, precisa e transparente.",
      "hero.subtitle": "Macro Recorder com teclas simultâneas, Timeline Visual (Gantt), Auto Clicker de 10 ms e Modo Foco Seguro. Escrito em Python + PySide6 + Win32 SendInput em user-mode, sem drivers de kernel.",
      "hero.cta.setup": "Baixar Instalador",
      "hero.cta.portable": "Baixar Portátil (.zip)",
      "hero.release.fallback": "Versão mais recente disponível no GitHub Releases (com verificação SHA-256).",
      "hero.release.loaded": "Última release detectada:",
      "hero.copy": "Copiar",
      "hero.copied": "Comando copiado!",
      "hero.copyFail": "Selecione e copie manualmente o comando acima.",
      "hero.shot.alt": "Prévia da interface Grafite Escuro do Macker exibindo a Timeline Visual em Gantt",
      "s2.eyebrow": "Teclas Simultâneas",
      "s2.title": "Capture W segurado + múltiplos Space sem perda",
      "s2.desc": "Diferente de gravadores que serializam eventos linha por linha, o Macker registra transições reais de KeyDown e KeyUp usando Hardware Scan Codes via SendInput em user-mode.",
      "s2.card1.title": "Fusão real de intervalos",
      "s2.card1.body": "Cada tecla física é indexada por (scan_code, extended), diferenciando Enter de NumEnter e deduplicando auto-repeat do Windows.",
      "s2.card2.title": "Filtros na origem",
      "s2.card2.body": "Ative ou desative Teclado, Cliques/Scroll e Movimentos do Mouse antes de gravar — reduzindo ruído e tamanho do arquivo .macker.",
      "s2.card3.title": "Humanização opcional",
      "s2.card3.body": "Desligada por padrão para determinismo absoluto; quando ativada, aplica variação sutil de duração, pausas e curvas de Bézier.",
      "s3.eyebrow": "Modo Foco Seguro",
      "s3.title": "Pausa automática ao trocar de janela (Safety Release)",
      "s3.desc": "Defina uma janela-alvo e trabalhe sem medo de teclas presas ou cliques acidentais em outros programas ao pressionar Alt+Tab.",
      "s3.card1.title": "Safety Release imediato",
      "s3.card1.body": "Ao perder foco, o Macker libera instantaneamente todas as teclas e botões segurados e retoma quando a janela-alvo volta ao topo.",
      "s3.card2.title": "Stop on User Movement",
      "s3.card2.body": "Modo configurável para pausar ou encerrar automaticamente a automação assim que você move o mouse ou pressiona uma tecla física.",
      "s3.card3.title": "Transparência UAC",
      "s3.card3.body": "Sem elevação silenciosa: avisos claros quando a janela-alvo exige privilégios administrativos e atalhos globais com bloqueio de combinações perigosas.",
      "s4.eyebrow": "Auto Clicker & Key Presser",
      "s4.title": "10 ms reais com espera via kernel",
      "s4.desc": "Suporte completo aos botões Left, Middle, Right, X1 e X2, além do modo Auto Key Presser para teclado, com limitador seguro de 10 ms (~100 CPS).",
      "s4.card1.title": "Baixo uso de CPU",
      "s4.card1.body": "No modo econômico (spin_window_s = 0.0), o timer usa espera do kernel Windows sem spin-wait. Com Duração = 0 ms, envia eventos em lote via SendInput.",
      "s4.card2.title": "Presets, Jitter e Hold-to-Run",
      "s4.card2.body": "Configure jitter de tempo (± ms) e posição (± px), salve presets automáticos e ative via Hold-to-Run segurando uma tecla ou botão lateral.",
      "s4.card3.title": "Mira fullscreen",
      "s4.card3.body": "Capture coordenadas exatas (X, Y) com overlay de mira sem disparar cliques indesejados na janela abaixo.",
      "s5.eyebrow": "Timeline Visual & Temas (v3.4.0)",
      "s5.title": "Editor Gantt em QPainter e paleta WCAG 2.1",
      "s5.desc": "Alterne instantaneamente entre Tabela e Timeline Visual (Piano Roll / Gantt) com zoom fluido, régua adaptativa, Snap 10 ms e 1 único passo de Undo/Redo por gesto.",
      "s5.li1": "Raias por tecla física com sub-faixas para eventos sobrepostos e MouseEvent estritamente somente leitura.",
      "s5.li2": "Viewport culling O(log N + K) preparado para macros com 10.000 eventos ou mais de 1 hora de duração.",
      "s5.li3": "8 temas nativos imutáveis + Editor de Temas Personalizados com contraste WCAG 2.1 automático e Exportar/Importar JSON.",
      "s5.li4": "Barra de título nativa do Windows sincronizada via dwmapi.",
      "s5.shot.timeline.alt": "Mockup da Timeline Visual em Gantt do Macker com barras simultâneas e snap de 10 ms",
      "s5.shot.themes.alt": "Mockup do Editor de Temas Personalizados do Macker com validação WCAG 2.1",
      "s6.eyebrow": "Produtividade",
      "s6.title": "PiP Contextual, Paleta Ctrl+K & Perfis",
      "s6.desc": "Mantenha o controle sempre à mão sem cobrir sua tela inteira.",
      "s6.li1": "Picture-in-Picture (PiP) Always-on-Top arrastável com switch rápido Macro | Clicker e opacidade com auto-fade.",
      "s6.li2": "Paleta de Comandos (Ctrl+K) para acionar macros, temas nativos/personalizados e perfis em segundos.",
      "s6.li3": "Perfis por jogo ou aplicativo com troca atômica de tema, janela-alvo e configurações.",
      "s6.li4": "Biblioteca organizada com subpastas, favoritos e tags sem poluir a pasta macros/.",
      "s6.shot.pip.alt": "Mockup do painel flutuante PiP, Paleta Ctrl+K e Perfis do Macker",
      "s7.eyebrow": "Comparativo Técnico",
      "s7.title": "Macker vs. gravadores tradicionais",
      "s7.desc": "Comparação arquitetural objetiva baseada em código aberto, segurança e transparência.",
      "s7.th.criterion": "Critério",
      "s7.th.macker": "Macker",
      "s7.th.traditional": "Gravadores tradicionais",
      "s7.r1.k": "Código aberto / Licença",
      "s7.r1.a": "Sim — GPL-3.0 auditável",
      "s7.r1.b": "Frequentemente fechado / pago",
      "s7.r2.k": "Driver em modo kernel",
      "s7.r2.a": "Não — 100% user-mode (SendInput)",
      "s7.r2.b": "Alguns instalam drivers proprietários",
      "s7.r3.k": "Telemetria / anúncios",
      "s7.r3.a": "Zero telemetria, 100% offline",
      "s7.r3.b": "Comum em versões gratuitas",
      "s7.r4.k": "Teclas simultâneas + Gantt",
      "s7.r4.a": "Sim — Scan Codes + Timeline QPainter",
      "s7.r4.b": "Geralmente lista sequencial linear",
      "s7.r5.k": "Instalador + Portátil",
      "s7.r5.a": "Ambos + SHA-256 + WinGet",
      "s7.r5.b": "Apenas instalador bundled",
      "s7.r6.k": "Safety Release / Foco Seguro",
      "s7.r6.a": "Integrado com pausa automática",
      "s7.r6.b": "Raro ou sem soltar teclas presas",
      "s7.r7.k": "Idioma PT-BR / EN-US",
      "s7.r7.a": "Sim — troca em runtime",
      "s7.r7.b": "Geralmente apenas inglês",
      "s8.eyebrow": "Benchmarks Reais",
      "s8.title": "Medições offline e reproduzíveis",
      "s8.desc": "Os números abaixo são preenchidos a partir da suíte scripts/benchmark.py (sem SendInput real, usando NullInputBackend e kernel32.GetProcessTimes). Execute localmente para conferir no seu hardware.",
      "s8.b1.label": "HighResolutionTimer (kernel 0.0) p99",
      "s8.b1.sub": "Overshoot em intervalo de 10 ms",
      "s8.b2.label": "HighResolutionTimer (híbrido 3 ms) p99",
      "s8.b2.sub": "Overshoot em intervalo de 10 ms",
      "s8.b3.label": "Auto Clicker 10 ms — CPS efetivo",
      "s8.b3.sub": "Mock backend offline (batch)",
      "s8.b4.label": "Auto Clicker 10 ms — CPU%",
      "s8.b4.sub": "Processo (1 core / GetProcessTimes)",
      "s8.b5.label": "Escala 10.000 eventos — build_schedule",
      "s8.b5.sub": "Latência de agendamento determinístico",
      "s8.b6.label": "Escala 10.000 eventos — Timeline UI",
      "s8.b6.sub": "set_items + repaint (offscreen)",
      "s8.link": "Ver scripts/benchmark.py no GitHub",
      "s8.note": "Resultados obtidos com execução completa (sem --quick) no ambiente de referência. Rode localmente para comparar no seu hardware.",
      "s9.eyebrow": "Galeria",
      "s9.title": "Prévia da interface",
      "s9.desc": "Mockups vetoriais leves na paleta Grafite Escuro prontos para substituição por capturas reais em 1280×720.",
      "s9.c1": "Timeline Visual em Gantt (3.1): raias por tecla, sub-faixas sobrepostas e MouseEvent somente leitura.",
      "s9.c2": "Editor de Temas (3.14): 8 temas nativos, cálculo WCAG 2.1 e exportação JSON validada.",
      "s9.c3": "PiP Always-on-Top, Paleta Ctrl+K e Perfis por aplicativo.",
      "s9.guide": "Ver guia de captura de screenshots e GIFs (1280×720)",
      "s10.eyebrow": "Transparência & Licença",
      "s10.title": "100% desenvolvido com IA, auditado e aberto",
      "s10.body": "Este projeto foi escrito 100% com IA sob direção arquitetural humana, acompanhado de auditoria técnica independente, suíte automatizada de testes (pytest), checagem estática (ruff + mypy), integração contínua no GitHub Actions e código-fonte totalmente aberto sob a licença GPL-3.0.",
      "s10.sha": "Verifique sempre o hash SHA-256 do instalador ou pacote portátil baixado:",
      "s10.link.license": "Licença GPL-3.0",
      "s10.link.notices": "Avisos de Terceiros",
      "s10.link.releases": "Releases & SHA-256",
      "s10.link.repo": "Código-fonte no GitHub",
      "footer.copy": "Macker — Projeto open source sob licença GPL-3.0."
    },
    "en-US": {
      "meta.title": "Macker — Native Macro Recorder & Auto Clicker for Windows",
      "skip.content": "Skip to main content",
      "brand.logo.alt": "Macker logo",
      "nav.main.aria": "Main navigation",
      "nav.features": "Features",
      "nav.timeline": "Timeline",
      "nav.comparison": "Comparison",
      "nav.benchmarks": "Benchmarks",
      "nav.gallery": "Gallery",
      "nav.transparency": "Transparency",
      "hero.badge.os": "Windows 10/11 x64",
      "hero.badge.license": "GPL-3.0",
      "hero.badge.telemetry": "Zero Telemetry",
      "hero.title": "Native, accurate, and transparent desktop automation.",
      "hero.subtitle": "Macro Recorder with simultaneous keys, Visual Gantt Timeline, 10 ms Auto Clicker, and Safe Focus Mode. Built in Python + PySide6 + Win32 SendInput in user-mode, with zero kernel drivers.",
      "hero.cta.setup": "Download Installer",
      "hero.cta.portable": "Download Portable (.zip)",
      "hero.release.fallback": "Latest release available on GitHub Releases (with SHA-256 verification).",
      "hero.release.loaded": "Latest release detected:",
      "hero.copy": "Copy",
      "hero.copied": "Command copied!",
      "hero.copyFail": "Select and copy the command above manually.",
      "hero.shot.alt": "Preview of Macker Graphite Dark interface showing the Visual Gantt Timeline",
      "s2.eyebrow": "Simultaneous Keys",
      "s2.title": "Capture held W + multiple Space presses cleanly",
      "s2.desc": "Unlike linear recorders, Macker captures real KeyDown and KeyUp transitions using Hardware Scan Codes via user-mode SendInput.",
      "s2.card1.title": "True interval merging",
      "s2.card1.body": "Every physical key is indexed by (scan_code, extended), distinguishing Enter from NumEnter and deduplicating Windows auto-repeat.",
      "s2.card2.title": "Capture-time filters",
      "s2.card2.body": "Toggle Keyboard, Clicks/Scroll, and Mouse Movements before recording to cut noise and keep .macker files compact.",
      "s2.card3.title": "Opt-in humanization",
      "s2.card3.body": "Off by default for strict determinism; when enabled, adds subtle timing jitter and cubic Bézier curves for mouse moves.",
      "s3.eyebrow": "Safe Focus Mode",
      "s3.title": "Automatic pause on window switch (Safety Release)",
      "s3.desc": "Bind a target window and stop worrying about stuck keys or stray clicks when pressing Alt+Tab.",
      "s3.card1.title": "Instant Safety Release",
      "s3.card1.body": "On focus loss, Macker immediately releases all held keys and buttons and resumes once the target window returns to the foreground.",
      "s3.card2.title": "Stop on User Movement",
      "s3.card2.body": "Configurable option to pause or stop playback the moment you physically move the mouse or tap a key.",
      "s3.card3.title": "UAC transparency",
      "s3.card3.body": "No silent elevation: clear notices when the target window requires admin rights, plus global hotkeys with high-risk combination blocking.",
      "s4.eyebrow": "Auto Clicker & Key Presser",
      "s4.title": "Real 10 ms timing with kernel wait",
      "s4.desc": "Full support for Left, Middle, Right, X1, and X2 mouse buttons plus Auto Key Presser mode for keyboard, safely capped at 10 ms (~100 CPS).",
      "s4.card1.title": "Low CPU footprint",
      "s4.card1.body": "In economy mode (spin_window_s = 0.0), the timer uses Windows kernel waits with zero spin-wait. At 0 ms hold, events batch through SendInput.",
      "s4.card2.title": "Presets, Jitter & Hold-to-Run",
      "s4.card2.body": "Dial in time jitter (± ms) and position jitter (± px), persist quick presets, and trigger automation while holding a key or side button.",
      "s4.card3.title": "Fullscreen crosshair",
      "s4.card3.body": "Pick exact (X, Y) coordinates with a fullscreen crosshair overlay without clicking the window underneath.",
      "s5.eyebrow": "Visual Timeline & Themes (v3.4.0)",
      "s5.title": "QPainter Gantt editor and WCAG 2.1 palette",
      "s5.desc": "Switch instantly between Table and Visual Timeline (Piano Roll / Gantt) with smooth zoom, adaptive ruler, 10 ms snap, and 1 Undo/Redo step per drag gesture.",
      "s5.li1": "Per-key physical lanes with sub-rows for overlaps and strictly read-only MouseEvent markers.",
      "s5.li2": "O(log N + K) viewport culling designed for 10,000-event macros and sessions over 1 hour.",
      "s5.li3": "8 immutable built-in themes + Custom Theme Editor with automatic WCAG 2.1 contrast and JSON Export/Import.",
      "s5.li4": "Native Windows titlebar synced automatically via dwmapi.",
      "s5.shot.timeline.alt": "Mockup of Macker Visual Gantt Timeline with simultaneous bars and 10 ms snap",
      "s5.shot.themes.alt": "Mockup of Macker Custom Theme Editor with WCAG 2.1 validation",
      "s6.eyebrow": "Productivity",
      "s6.title": "Contextual PiP, Ctrl+K Palette & Profiles",
      "s6.desc": "Keep essential controls floating nearby without covering your screen.",
      "s6.li1": "Draggable Always-on-Top Picture-in-Picture (PiP) panel with instant Macro | Clicker switch and auto-fade opacity.",
      "s6.li2": "Command Palette (Ctrl+K) to launch macros, built-in/custom themes, and profiles in seconds.",
      "s6.li3": "Per-game or per-app profiles for atomic switching of theme, target window, and presets.",
      "s6.li4": "Organized macro library with subfolders, favorites, and metadata tags outside macros/.",
      "s6.shot.pip.alt": "Mockup of Macker floating PiP panel, Ctrl+K Palette, and Profiles",
      "s7.eyebrow": "Technical Comparison",
      "s7.title": "Macker vs. traditional recorders",
      "s7.desc": "An objective architectural comparison focused on openness, safety, and transparency.",
      "s7.th.criterion": "Criterion",
      "s7.th.macker": "Macker",
      "s7.th.traditional": "Traditional recorders",
      "s7.r1.k": "Open source / License",
      "s7.r1.a": "Yes — auditable GPL-3.0",
      "s7.r1.b": "Often closed-source / paid",
      "s7.r2.k": "Kernel-mode driver",
      "s7.r2.a": "No — 100% user-mode (SendInput)",
      "s7.r2.b": "Some install proprietary drivers",
      "s7.r3.k": "Telemetry / ads",
      "s7.r3.a": "Zero telemetry, 100% offline",
      "s7.r3.b": "Common in free tiers",
      "s7.r4.k": "Simultaneous keys + Gantt",
      "s7.r4.a": "Yes — Scan Codes + QPainter Timeline",
      "s7.r4.b": "Usually flat sequential list",
      "s7.r5.k": "Installer + Portable",
      "s7.r5.a": "Both + SHA-256 + WinGet",
      "s7.r5.b": "Installer only or bundled",
      "s7.r6.k": "Safety Release / Safe Focus",
      "s7.r6.a": "Built-in with auto-pause",
      "s7.r6.b": "Rare or leaves stuck keys",
      "s7.r7.k": "PT-BR / EN-US language",
      "s7.r7.a": "Yes — live runtime switch",
      "s7.r7.b": "Usually English only",
      "s8.eyebrow": "Real Benchmarks",
      "s8.title": "Offline, reproducible measurements",
      "s8.desc": "Figures below map directly to scripts/benchmark.py (no real SendInput — uses NullInputBackend and kernel32.GetProcessTimes). Run locally to verify on your own hardware.",
      "s8.b1.label": "HighResolutionTimer (kernel 0.0) p99",
      "s8.b1.sub": "Overshoot at 10 ms interval",
      "s8.b2.label": "HighResolutionTimer (hybrid 3 ms) p99",
      "s8.b2.sub": "Overshoot at 10 ms interval",
      "s8.b3.label": "Auto Clicker 10 ms — effective CPS",
      "s8.b3.sub": "Offline mock backend (batch)",
      "s8.b4.label": "Auto Clicker 10 ms — CPU%",
      "s8.b4.sub": "Process (1 core / GetProcessTimes)",
      "s8.b5.label": "10,000 events — build_schedule",
      "s8.b5.sub": "Deterministic scheduling latency",
      "s8.b6.label": "10,000 events — Timeline UI",
      "s8.b6.sub": "set_items + repaint (offscreen)",
      "s8.link": "View scripts/benchmark.py on GitHub",
      "s8.note": "Results measured from a full (non-quick) run on the reference environment. Run locally to compare on your hardware.",
      "s9.eyebrow": "Gallery",
      "s9.title": "Interface preview",
      "s9.desc": "Lightweight Graphite Dark vector mockups ready to be swapped with real 1280×720 screenshots.",
      "s9.c1": "Visual Gantt Timeline (3.1): per-key lanes, overlapping sub-rows, and read-only MouseEvent track.",
      "s9.c2": "Theme Editor (3.14): 8 built-in themes, WCAG 2.1 validation, and safe JSON export.",
      "s9.c3": "Always-on-Top PiP panel, Ctrl+K Command Palette, and per-app Profiles.",
      "s9.guide": "View screenshot and GIF capture guide (1280×720)",
      "s10.eyebrow": "Transparency & License",
      "s10.title": "100% AI-built, audited, and open source",
      "s10.body": "This project was written 100% with AI under human architectural direction, backed by independent technical audits, automated pytest suites, static checks (ruff + mypy), GitHub Actions CI, and full GPL-3.0 open-source code.",
      "s10.sha": "Always verify the SHA-256 hash of your downloaded installer or portable archive:",
      "s10.link.license": "GPL-3.0 License",
      "s10.link.notices": "Third-Party Notices",
      "s10.link.releases": "Releases & SHA-256",
      "s10.link.repo": "Source code on GitHub",
      "footer.copy": "Macker — Open-source project licensed under GPL-3.0."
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

  function init() {
    var buttons = document.querySelectorAll("[data-lang-switch]");
    for (var i = 0; i < buttons.length; i += 1) {
      buttons[i].addEventListener("click", function (ev) {
        var lang = ev.currentTarget.getAttribute("data-lang-switch");
        if (lang) {
          applyLanguage(lang);
        }
      });
    }

    var savedLang = safeStorageGet(window.localStorage, LANG_STORAGE_KEY);
    if (savedLang && TRANSLATIONS[savedLang]) {
      applyLanguage(savedLang);
    } else {
      applyLanguage("pt-BR");
    }

    initCopyButton();
    loadLatestRelease();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
