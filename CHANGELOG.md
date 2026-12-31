# Changelog

Todas as mudanças notáveis do **Macker** estão documentadas neste arquivo.

## [3.8.0] — 2026-12-31

### Adicionado
- **Keystroke & Mouse OSD (`4.1`):** overlay *click-through* (`KeystrokeOsdOverlay`) exibindo teclas/combinações e cliques/scroll em tempo real exclusivamente em RAM efêmera (nunca grava teclas em disco), com agrupamento `×N` (450 ms), fade-out configurável, âncora multi-monitor e suporte a temas.
- **Overlay Persistente de Pontos Fixos & Raio de Jitter (`4.2`):** camada *click-through* (`ClickPointsOverlay`) destacando o ponto fixo do Auto Clicker, o raio `position_jitter_px` e os marcadores numerados (`#1..#N`) da macro carregada, com espelhos por monitor.
- **Lupa Pixel-Precisa + Conta-Gotas RGB/HEX + Ajuste Fino `1 px` (`4.3`):** evolução do `PositionPickerOverlay` preservando `position_picked`/`cancelled`, adicionando lupa `4x`/`8x`, swatch e cópia rápida (`C`), alternância `Z`/`Tab`, ajuste fino por setas (`1 px`, `Shift` = `10 px`), confirmação por `Enter` e modo `"pixel"` emitindo `color_picked(x, y, r, g, b)` integrado ao `PixelWaitDialog` (`2.1`).
- **Moldura de Status na Janela Alvo (`4.4`):** borda fina *click-through* (`TargetBorderOverlay`) acompanhando `DWMWA_EXTENDED_FRAME_BOUNDS` (fallback `GetWindowRect`): verde em execução, âmbar em pausa e oculta quando minimizada, fechada ou em modo `"any"`.
- **HUD Modular Arrastável (`4.5`):** evolução do `LiveHudOverlay` com barra de progresso, ETA, CPS real e ciclo configuráveis, além de modo travado (*click-through*) / destravado (arraste livre multi-monitor com clamping em `virtualGeometry()` e persistência de `(hud_x, hud_y)`).
- **Modo Dry-Run — Ensaio Visual Sem Input Real (`4.6`):** `DryRunInputBackend` satisfazendo `InputBackend` com **zero** imports ou chamadas a `SendInput`/`user32` (auditado via AST e monkeypatch), além de `DryRunOverlay` com cursor fantasma, badge `DRY-RUN`, trilha curta e ripples por botão sincronizados ao Playhead da timeline (`v3.7.0`).
- **Submenus Dinâmicos na Bandeja (`5.7`):** reconstrução sob demanda em `aboutToShow` via `_populate_tray_menu(menu)` expondo `★ Favoritas`, `Perfis` (check no ativo, bloqueado durante operações ativas) e `Presets Auto Clicker`.
- **Painel Recolhível de Recentes & Estatísticas Locais (`5.8`):** `UsageStatsService` 100% offline/local (persistência atômica em `stats.json`, fora de `macros/`, sem imports de rede) com últimas **5** macros recentes, contadores de sessão/totais, isolamento de `dry_runs_completed` e painel recolhido por padrão na aba **Macro**.

### Fora de Escopo (Intencionalmente Excluído)
- **`4.7` Menu Radial / Pie Menu** e **`4.8` Dock Compacto na Borda da Tela** foram mantidos fora desta release para evitar redundância visual com a Paleta `Ctrl+K`, o Modo PiP contextual, o HUD Modular e a bandeja dinâmica.

## [3.7.0] — 2026-12-30

### Adicionado
- **Playhead ao Vivo & Tocar Daqui (`3.1`):** agulha vertical sincronizada durante reprodução (`on_progress_ms` com throttle `>= 30 ms`), clique/scrub na régua e execução parcial via `start_offset_ms` suprimindo eventos `key_up`/`mouse_up` órfãos.
- **Seleção por Marquee e Trecho `[A..B]` (`3.2`):** arraste em caixa na área vazia da timeline (`Ctrl` aditivo) e operações estruturais atômicas de trecho (`Recortar`, `Duplicar` e `Exportar como nova macro`).
- **Inspetor Contextual de Ação (`3.3`):** painel retrátil `ActionInspectorPanel` em `QSplitter` (notas, teclado, espera, sub-loop, marcador, mouse somente leitura e seleção múltipla), com visibilidade persistida em `config.json`.
- **Prévia 2D de Simplificação de Mouse (`3.4`):** widget puro `QPainter` (`MousePathPreview`) integrado ao `SimplifyMouseDialog` comparando trajetória original translúcida e simplificada RDP.
- **Atalho Rápido de Acordes & Conversor de Texto (`3.5`):** diálogo `Ctrl+Shift+S` para inserir acordes simultâneos ou texto em ações de teclado com Shift automático (`insert_chord` / `insert_text_actions`).
- **Alinhamento em Lote (`3.6`):** `Escada (Staircase)` e `Esticar/Comprimir (Stretch 0.25x..4.0x)` em 1 único passo de `Undo`, rejeitando eventos de mouse (`ReadOnlyEventError`).
- **Marcadores e Notas da Macro (`3.7`):** bandeiras coloridas `TimelineMarker` na régua (`validate_hex_color`) e campo de notas `<= 8.000` caracteres persistido no documento.
- **Sub-Loops e Pausas Explícitas (`3.8`):** blocos `SubLoopBlock` não-sobrepostos (teto `MAX_SCHEDULED_EVENTS = 500.000`) e raia `WaitAction` editável com `jitter_ms` cooperativo.
- **Código Compacto `MACKER1:` (`6.4`):** exportação/importação via área de transferência com descompressão `zlib.decompressobj()` estritamente limitada (`2 MB`, anti-zip-bomb; sem QR Code).
- **Pacotes `.mackerpack.zip` (`6.5`):** exportação e restauração seletiva (`PackDialog`) com manifesto SHA-256, bloqueio estrito anti-zip-slip/symlinks/duplicatas e leitura em streaming limitada (`16 MB`/arquivo, `64 MB`/total).
- **Galeria de Templates Offline (`6.6`):** 7 templates prontos em `TemplatesDialog` com filtros por categoria e pré-visualização.
- **Backups Versionados e Trava de Edição (`6.7`):** até 10 cópias atômicas automáticas em `<user_data_dir>/backups/` (fora de `macros/`), diálogo `BackupRestoreDialog` e modo somente leitura (`locked=True` / `LockedMacroError`).

## [3.6.0] — 2026-12-30

### Adicionado
- **Pixel Trigger / Esperar por Pixel (`2.1`):** leitor GDI seguro `Win32PixelReader` (limpeza garantida em `finally`), distância Chebyshev, tolerância RGB `0..255`, modos `equal`/`not_equal`, timeout cooperativo (`stop`/`continue`/`skip`) e diálogo com conta-gotas na aba **Macro**.
- **Coordenadas Relativas à Janela (`2.2`):** suporte a `coord_mode="window_relative"` (`GetClientRect` + `ClientToScreen`) em `MouseEvent`, `PixelCondition` e `AutoClickerConfig`, com fallback absoluto automático quando não há janela alvo.
- **Playlists e Chamada de Macros (`2.3`):** novo formato `.mackerlist.json`, `CallMacroAction`, `MacroPlaylistPlayer` e detector DFS de ciclos (`MAX_CALL_DEPTH = 16`), além do editor visual `MacroPlaylistDialog`.
- **Digitação Unicode Direta (`2.4`):** `TextAction` e `type_unicode_char`/`type_unicode_text` via `KEYEVENTF_UNICODE` (acentos PT-BR e pares substitutos UTF-16/emojis) com `MACKER_EXTRA_INFO`, atraso/jitter por caractere e Enter opcional.
- **Humanização Espacial e Pausas Aleatórias (`2.6`):** `mouse_position_jitter_px` (gaussiano truncado) e `action_pause_min_ms`/`action_pause_max_ms` (padrão `0`, determinismo absoluto preservado).
- **Troca Automática de Perfil por Foco (`5.1`):** `ProfileWatcherService` com `ForegroundWinEventHook` (`SetWinEventHook`), debounce anti-flap `>= 250 ms`, fallback automático para polling e guarda contra troca durante operações ativas.
- **Anti-AFK Inteligente (`5.2`) e Sleep Timer / Gatilho por Ociosidade (`5.3`):** `AntiAfkService` (`mouse_jiggle`, `key_tap`, `scroll` com Safety Release em `finally`) e `SleepTimerService` (`duration`, `clock_time` `HH:MM` e `GetLastInputInfo` seguro contra wrap-around de 32 bits).
- **Inicialização com o Windows (`6.1`) e Controle Headless/CLI/IPC (`6.2`):** `StartupManager` (`HKCU\...\Run` com `RegistryBackend` injetável e aviso portátil não-bloqueante), expansão do Named Pipe IPC (`play_macro`, `stop_all`, `switch_profile`, `clicker_control`, `status` em JSON mantendo `activate`/`open_file` legados) e flags CLI `--minimized`, `--headless`, `--play`, `--stop`, `--profile`, `--clicker`.

## [3.5.0] — 2026-12-30

### Adicionado
- **Key Holder Dedicado (`1.1`):** nova aba **Key Holder** e serviço concorrente `KeyHolderService` para manter múltiplas teclas e botões de mouse pressionados simultaneamente em paralelo com Macro e Auto Clicker, incluindo 3º modo **Holder** no PiP contextual (mantendo largura `<= 372 px`).
- **Auto-Repress (`1.2`) e Press-to-Release (`1.3`):** re-pressionamento periódico configurável por slot (`50..60.000 ms`, keepalive) e pausa temporária por tecla física/global com debounce de retomada e Safety Release imediato.
- **Turbo Burst & Sequenciador Cíclico de Teclas (`1.4`):** rajadas configuráveis (`burst_count` / `burst_pause_ms`) e sequência cíclica de até 32 teclas com duração individual (`hold_ms`) no Auto Clicker / Auto Key Presser.
- **Atalhos Dinâmicos (`1.5`), Scroll Wheel & Duplo-Toque (`1.6`) e Swallow Lock-Free (`1.7`):** vinculação direta de macros, presets e slots do Key Holder; gatilhos `Wheel Up` / `Wheel Down` sob demanda no hook de mouse; janela de duplo-toque (`100..1000 ms`) sem disparo em cascata; e supressão síncrona lock-free nos hooks Win32 (nunca aplicada à Parada de Emergência).
- **Cursor Lock (`2.8`):** travamento opcional de movimento acidental do mouse via `CursorLockManager` (`ClipCursor` 1×1) com liberação garantida em parada, perda de foco, pausa e `finally`.
- **Segurança por Perda de Janela Alvo (`5.5`):** política configurável (`pause` com timeout, `stop` ou `alert` único por transição) diferenciando janela sem foco, minimizada e fechada (`IsIconic` + anti-reciclagem de HWND).
- **Watchdog de Hooks, UIPI, Panic Flush & Diagnóstico Anônimo (`6.8`):** monitoramento periódico `HookHealthStatus` com reinstalação automática (`WM_MACKER_REINSTALL_HOOKS`), contador `ERROR_ACCESS_DENIED`, ação **Panic Flush** (`panic_unstick_all`), e exportação local atômica de pacote `.zip` sanitizado (sem dados pessoais, zero rede).

## [3.4.3] — 2026-12-25

### Corrigido
- **Instalador Nativo (Inno Setup 6) e Licença:** licença `LICENSE` normalizada para ASCII puro (LF, sem BOM), evitando problemas de acentuação no assistente; adicionado `installer/NOTICE_ENUS.txt` vinculado por idioma (`PT-BR` e `EN-US`); adicionados `[CustomMessages]` completos para tarefas, ícones, entradas de registro, execução pós-instalação e diálogo de desinstalação (com aviso claro em modo Administrador); e remoção segura de `installed.manifest` e da pasta `{app}` vazia na desinstalação (`[UninstallDelete]` + `RemoveDir`).
- **Manifestos WinGet (`1.6.0`):** removido o campo `Commands: - macker` (aplicativo GUI desktop), adicionada validação estrita por bloco de instalador (`Architecture`, `InstallerUrl`, `InstallerSha256`, `DisplayName` e pareamento exato `(Scope, Custom)` entre `/CURRENTUSER` e `/ALLUSERS`) e sincronizado `ProductCode` real gerado pelo Inno Setup 6 (`{8F4C2A9E-7B31-4E6D-A512-9C7D1E4F8301}}_is1`), mantendo upgrades in-place intactos para instalações anteriores.
- **Script de Build (`build_exe.ps1`) e CI/CD:** consolidação recursiva de macros compatível com Windows PowerShell 5.1 (preservando subpastas e filtros `*.macker.json` / `*.macker`); correção do roteamento de `-Mode nuitka` quando combinado com `-Installer`, `-Portable` ou `-ReleaseAll`; bloqueio de `library_meta.json` no staging e na validação do ZIP portátil; controle de `concurrency`, validação automática de manifestos WinGet, cálculo SemVer de `prerelease`/`make_latest` e uso do título completo da tag anotada em `release.yml`; lint expandido para `scripts/` em `ci.yml`, `release.yml` e `pyproject.toml`; e eliminação de interpolação insegura de caminhos com apóstrofos nos scripts e testes.
- **Métricas de Build e Isolamento de Benchmarks:** ordenação numérica SemVer em `scripts/measure_build.py` (evitando erro lexicográfico como `v3.4.0 > v3.10.0`), cálculo preciso do total dos artefatos da build selecionada e isolamento opcional via variável `MACKER_BENCHMARK_DATA_DIR` em `app_paths.py` e `library.py`.
- **Landing Page (`docs/`):** link `MEDIA_CAPTURE_GUIDE.md` apontando para o repositório no GitHub, nota de benchmark atualizada em PT-BR e EN-US, internacionalização de `alt` e `aria-label` da navegação, allowlist estrita de URLs do repositório, atualização dinâmica do comando `Get-FileHash` e preservação dos textos de fallback de download.

## [3.4.2] — 2026-12-25

### Corrigido
- **Biblioteca de Macros e IPC:** limite consistente de `16 MB` por arquivo (`MAX_MACRO_FILE_BYTES`) em carregamento e migração de legados; `os.walk` recursivo preservando subpastas e ignorando symlinks/pastas ocultas; cache de `tags` em listagem e preservação de `tags` ao duplicar macros (sem espaço extra no sufixo de cópia); limpeza segura de metadados órfãos apenas em varreduras completas sem erro de I/O; salvamento de novas macros respeitando a categoria filtrada; uso consistente de `display_name_from_path()` em Favoritar/Tags/Renomear; restauração de janela preservando estado maximizado (IPC e Bandeja); e bloqueio antecipado de caminhos UNC e extensões inválidas na abertura externa.
- **Perfis e Elevação UAC:** aplicação inicial de perfil apenas quando diferente do perfil padrão (`default`), preservando configurações legadas; uso de atalhos efetivos (`_effective_hotkeys`) em gravação, reprodução e guarda de entrada do usuário; re-resolução correta de atalhos ao editar em Configurações mantendo overrides do perfil ativo; cópia de `hotkeys_override` ao criar perfil a partir do atual; reset seguro de `_update_cancel_event`, `_update_check_in_progress` e watcher recursivo de `macros/` ao cancelar reinício como Administrador; e liberação explícita de janelas auxiliares (`_destroy_aux_windows()`) somente no encerramento definitivo.
- **Editor de Temas Personalizados:** formatação correta de `{name}` e `{path}` nas mensagens de status de exclusão e exportação; reversão automática da pré-visualização para o tema escuro ao excluir o último tema salvo; seleção consistente no combo quando há apenas 1 tema; e controle de rascunho inicial (`_initial_draft_pending`) evitando gravações acidentais ao aplicar sem alterações.
- **Auto Clicker / Auto Key Presser:** alinhamento dos limites dos `QSpinBox` com `AutoClickerConfig` (coordenadas multi-monitor `-32768..32767`, horas `0..999`, jitter `0..60000 ms`) e resolução fiel de teclas estendidas e ABNT2 (`get_key_name` + `KeypadModifier`).
- **Timeline Visual (Gantt) e Seletor de Posição Multi-monitor:** suporte a arraste em grupo (multi-drag) com pré-visualização simultânea de todas as barras selecionadas em um único passo de `Undo`/`Redo` (`shift_actions_timing`), correção de `Ctrl+Click` ao desselecionar sem disparar arraste, tooltip de eventos de mouse exibindo timestamp `{ms} ms`, e espelhos interativos (`_ScreenMirrorOverlay`) com mira visível e repasse de eventos em telas secundárias.
- **Internacionalização `EN-US` 100% Completa:** eliminadas todas as sobrescritas PT-BR em runtime (`AutoClickerTab`, `MacroTab`, `MiniPipWindow`, `MainWindow`, `SettingsTab`), internacionalizados os diálogos (`OnboardingDialog`, `UpdateDialog`, `KeyEditDialog`, `HumanizationDialog`, `SimplifyMouseDialog`, `PositionPickerOverlay`), mensagens de domínio (`MouseEvent.describe()`, `HumanizationConfig.summary_label()`, `hotkey_validator`, `updater`, `timeline_model`) e catálogo `i18n.py` com 100% de paridade entre `PT_BR` e `EN_US` e zero chaves órfãs.

## [3.4.1] — 2026-12-25

### Corrigido
- **Estabilidade, Higiene e Performance de Testes:** atualizadas regras do `.gitignore` para arquivos locais e temporários; criada fixture global `tests/conftest.py` eliminando o gargalo `O(N²)` de widgets top-level no `pytest` (`~18 min → ~41 s`, sem chamadas cegas a `close()`/`app.quit()`); corrigido `DeprecationWarning` em `QDragEnterEvent` (`QPointF`).
- **Importação Circular (`models → core`):** extraído módulo folha puro `src/macker/models/language.py` com registro de tradutor (`register_translator`) em `core/i18n.py` e convertidos imports de `core/__init__.py` para *lazy loading* PEP 562 (`TYPE_CHECKING` + `__getattr__`).
- **Validação de Modelos e Atomicidade:** tetos seguros em `events.py` (`MAX_EVENT_TIME_MS = 86_400_000`, `MAX_PLAYBACK_REPEAT = 10_000_000`, coordenadas e `wheel_delta` em `[-32_768..32_767]`), clamp defensivo de `QSpinBox.setValue` em `MacroTab` e `KeyEditDialog`, validação pré-`_push_undo()` em `MacroEditorService` (`duplicate_action`, `shift_actions_timing`, `append_document`), limpeza de `AppProfile.theme` órfão para `None`, normalização de `(pip_x, pip_y)` semi-nulo/inválido para `(None, None)` e hash SHA-256 curto em `slugify_custom_theme_id` para nomes Unicode.
- **CLI e Segurança de Caminhos:** resolução de caminho relativo via `_resolve_cli_macro_path` antes do IPC/abertura externa preservando `parse_cli_args` puro e bloqueio UNC sem tocar a rede; proteção para `--benchmark-output` sem valor, `skip_next` seguido de `--flag`, diretórios com sufixo `.macker/` e `--benchmark-output` apontando para diretório.
- **Segurança e Robustez do IPC (Win32 Named Pipe):** SDDL restrito ao `TokenUser` SID + `S:(ML;;NW;;;ME)` (compatível com UAC Explorer → Admin, sem `;;;IU`), `SessionId` no nome do pipe, handle único persistente com `FILE_FLAG_FIRST_PIPE_INSTANCE`, desligamento via Win32 manual-reset Event (removendo comando interno externo `__shutdown__`), `_OVERLAPPED` compatível com Win64 (`ctypes.c_size_t`), `CancelIoEx` + `GetOverlappedResult(..., True)` antes de liberar buffers, substituição de `FlushFileBuffers` bloqueante por drain overlapped e cliente overlapped com deadline.
- **Foco Seguro e Diagnóstico de Hooks:** cadeia `GW_OWNER` iterativa (`max_depth=8` contra ciclos), `hwnd_visible_fn=None` seguro para mocks, fallback por título somente quando `target.hwnd` está oculto/cloaked ou inválido (inclusive em `find_target_hwnd`), `ctypes.set_last_error(0)` antes de `SetWindowsHookExW`, `is_mouse_hook_installed`, `on_hook_error` roteado por Qt `Signal(str)` na `MainWindow` e aviso não-bloqueante quando `start()` retorna `False`.
- **Correções nos Motores Core:**
  - *Hold-to-Run* (`hotkeys.py`): `_drain_active_holds_locked()` dispara `hold_stop` fora de `self._lock` em `pause()`, `set_config()`, troca de modo, início de captura e `close()`, mantendo `reset_hold_states()` puro.
  - Captura de mouse (`hotkeys.py`): `_clear_mouse_capture_locked()` (compatível com `FakeHookManager`) e incremento de `_capture_session_id` ao concluir captura evitando vazamento de `_mouse_capture_callback`.
  - Gravador (`recorder.py`): filtro exato de modificadores em `down` de `X1`/`X2` preservando cliques simples e `up` de botões rastreados, descarte de modificadores pendentes do atalho e suporte a filtros parciais só-teclado/só-mouse.
  - `UserInputGuard` (`user_input_guard.py`): reconciliação de modificadores via `key_state_fn` (ou `is_vk_physically_down` apenas quando `Win32HookManager.is_running`).
  - Player (`player.py`): ordenação estável de `mouse_events`, inclusão de `"wheel"` nas curvas Bézier e `prev_mouse` (sem teleporte para trás), rastreamento de `last_mouse_pos` na retomada (`mouse_down(btn, lx, ly)` mantendo `_safety_release` sem coordenadas) e preservação de teclas/botões suspensos na transição `paused_user ↔ paused_focus`.
  - Editor e Undo/Redo (`editor.py`, `main_window.py`, `macro_tab.py`): `_EditorSnapshot` completo restaurado *in-place* (metadados + `tags` + clones de `capture_filters`/`humanization`), preservação de `doc.tags` e clone de `humanization` em `_stop_recording` e `sync_metadata_from_document()` no `_on_undo`/`_on_redo`.
  - Atualizador (`updater.py`): retry cooperativo (6× com `cancel_event.wait`) para `PermissionError` transitório em `os.replace` e checagem de cancelamento pós-`.sha256` e pré-`os.replace`.

## [3.4.0] — 2026-12-24

### Adicionado
- **Editor Visual em Timeline — *Piano Roll* / Gantt (`3.1`):** novo `TimelineCanvasWidget(QAbstractScrollArea)` 100% em `QPainter` (zero `QtCharts`/`QtQuick`/`QtWebEngine`/`QtOpenGL`/`QtSvg`), alternável via toggle compacto `Tabela | Timeline` na `MacroTab` (padrão `"Tabela"` preservando geometria `680×480`), raias por tecla física `(vk_code, extended)` com sub-faixas para sobreposição, faixa dedicada de `Mouse` somente leitura com decimação por pixel, `bisect` viewport culling `O(log N + K)` para 10.000 eventos, proteção contra overflow int32 acima de 1 h, zoom (`-`/`+`/`Ajustar`/`Ctrl+Wheel`), Snap `10 ms`, cancelamento via `Esc`/clique direito/`focusOutEvent`, Live Feed ao vivo e **exatamente 1 snapshot** de `Undo`/`Redo` por gesto.
- **Editor de Paleta de Cores / Temas Personalizados (`3.14`):** `CustomThemeSpec` puro em `models/custom_theme.py` (validação `#RRGGBB` estrita, WCAG 2.1 com limiar `0.04045`, `accent_fg` automático e `infer_is_dark` para `dwmapi`), persistido em `AppConfig.custom_themes` sem mutar os 8 temas built-in (`VALID_THEMES`/`THEMES`), `ThemeEditorDialog` com preview ao vivo, rollback em Cancelar e Exportar/Importar `.json` atômico (`<= 64 KB`), integrado automaticamente à Paleta `Ctrl+K` e aos Perfis.
- **Suíte Offline de Benchmarks (`4.6`):** `scripts/benchmark.py` com `NullInputBackend` (zero `SendInput` real), `ProcessCpuSampler` (`kernel32.GetProcessTimes` seguro contra div/0), jitter do `HighResolutionTimer`, CPS/CPU% do Auto Clicker a `10 ms` e escala de 10.000 eventos, com resultados publicados no `README.md` e na Landing Page.
- **Otimização de Build/Boot & Comparativo Nuitka (`4.7`):** flag `--benchmark-startup` / `--benchmark-output`, lazy import de `Qt` em `main.py`, `is_frozen_app()` (PyInstaller + Nuitka), `resolve_asset_path()` com suporte a `parents[2]` (Nuitka `--onefile`), exclusões seguras de stdlib/dev e `Trim-QtOneDir` com allowlist inviolável (`qwindows.dll`, `qico.dll`, `Qt6Core/Gui/Widgets`) em `build_exe.ps1`, `scripts/measure_build.py` e `docs/BUILD_OPTIMIZATION.md`.
- **Manifests oficiais `winget` (`4.3`):** `scripts/generate_winget_manifests.py` (100% stdlib) gerando e validando os 4 arquivos YAML WinGet `1.6.0` (`user`/`machine`, `ProductCode` sincronizado com `installer/macker.iss`, UTF-8 sem BOM/LF) + guia gratuito em `docs/WINGET_PUBLISHING.md`.
- **Landing Page Estática no GitHub Pages (`4.4`):** site bilíngue `PT-BR | EN-US` em `docs/` (paleta Grafite Escuro, zero CDNs bloqueantes, `docs/.nojekyll`, paths relativos, download inteligente via GitHub Releases API com fallback seguro sem `.innerHTML`) e workflow gratuito `.github/workflows/pages.yml`.

## [3.3.0] — 2026-12-24

### Adicionado
- **Multi-idioma ao vivo (`PT-BR` / `EN-US` — `3.8`):** motor puro Python em `core/i18n.py` (sem `.qm`/`lrelease`), paridade 100% de chaves e placeholders validada em testes, seletor em Configurações e `retranslate_ui()` instantâneo em todas as abas, cabeçalho, timeline, PiP, bandeja e diálogos (mantendo `"pt_BR"` como padrão).
- **Biblioteca Profissional (`3.2`):** suporte recursivo a subpastas/categorias em `macros/` (com desambiguação escopada por pasta), favoritos `★` e tags em `library_meta.json` atômico **fora de `macros/`** (`%APPDATA%\Macker\` ou `<portable>\data\`), `MacroDocument.tags` opcional, faixa compacta de filtros/busca na `MacroTab`, preservação de subpasta ao salvar/renomear macro *dirty*, `QFileSystemWatcher` dinâmico (adiado durante operação ativa) e prefixos `★` / `[Categoria]` no PiP.
- **Perfis por Jogo / Aplicativo (`3.4`):** `AppProfile` com perfil `"default"` protegido contra exclusão/renomeação, `ProfileEditDialog` e card **Perfis** em Configurações (criar do atual/em branco, editar, duplicar, renomear, excluir), seletor compacto no cabeçalho e no PiP, aplicação atômica com **rollback transacional** em erro, herança automática de `emergency_stop`, limpeza de `_pressed_vks` em `GlobalHotkeyManager.set_config()` e bloqueio estrito durante operações ativas.
- **Paleta de Comandos (`Ctrl+K` — `3.5`):** `CommandPaletteDialog(QDialog)` modal estilizado pelo tema ativo (nunca `Qt.WindowType.Popup`), `CommandRegistry` extensível com 6 provedores dinâmicos (Macros, Presets, Perfis, Temas, Idiomas e Ações Rápidas), busca case/acento-insensível com ranking fuzzy e bônus de favoritos, 5 guardas de segurança (`activeModalWidget`, captura de hotkey, gravação/picker/PiP/countdown, foco em inputs de texto e reentrância) e `GlobalHotkeyManager.pause(keep_emergency_stop=...)`.

### Retrocompatibilidade
- Configurações antigas (`config.json`) sem `language`, `profiles` ou `active_profile_id` preservam todos os campos raiz e iniciam com `"pt_BR"` e perfil `"default"`. `library_meta.json` é opcional e estritamente read-only durante listagem.

## [3.2.0] — 2026-12-24

### Adicionado
- **Botões laterais `X1` e `X2` no Auto Clicker (`1.5`):** `AutoClickerButton` expandido para `left | middle | right | x1 | x2` (estritamente sem scroll horizontal `WM_MOUSEHWHEEL`), com suporte a `Simples`, `Duplo`, `Segurar`, Foco Seguro, Safety Release, Presets e PiP.
- **Auto Key Presser (`1.2`):** evolução unificada de `AutoClickerConfig` / `AutoClickerService` com `target_kind: "mouse" | "keyboard"` (100% retrocompatível com presets antigos), captura de tecla Win32 com fallback Qt, `key_hold_ms` separado de `click_hold_ms`, `key_tap()` em lote único `[key_down, key_up]`, piso real de **`10 ms` (`~100/s`)**, isolamento total do mouse no modo teclado e exibição no PiP.
- **Modo *Hold-to-Run* (`1.4`):** `ActivationMode = "toggle" | "hold"` (default `"toggle"`) para **Auto Clicker / Auto Key Presser** e **Reprodução de Macro**, com gatilho por tecla **ou botão lateral (`Mouse X1` / `Mouse X2`, `VK_XBUTTON1=0x05` / `VK_XBUTTON2=0x06`)**, registro multi-consumidor `WH_MOUSE_LL` (`set_mouse_capture_source`), reconciliação `GetAsyncKeyState` contra perda de `Up` (UAC/Alt+Tab), proteção contra conflito gatilho==alvo, bypass de countdown e compatibilidade com *Stop on User Movement* (`1.13`).
- **Humanização Avançada opt-in (`1.9`):** `HumanizationConfig` em `MacroDocument` (defaults tudo `0`/`False`, mantendo determinismo bit-a-bit), `speed_variance_pct` (`0–30%`), `key_duration_jitter_ms` (`0–100 ms`), `cycle_delay_jitter_ms` (`0–5000 ms`), e curvas de Bézier cúbicas (`smooth_mouse_curves` + `curve_steps`) exclusivamente para saltos `> 40 px`, com `rng: random.Random` injetável, Foco Seguro por sub-passo e `HumanizationDialog` modal.
- **Compactação Inteligente de Mouse — *Ramer-Douglas-Peucker* (`1.10`):** algoritmo iterativo puro em `core/mouse_simplify.py` (zero dependências externas, protegido contra pontos coincidentes `start == end`), preservando 100% de `down`/`up`/`wheel` e pontas de segmento, integrado ao `Undo`/`Redo` via `simplify_mouse_movement()` e diálogo *"Otimizar mouse..."* (`1–10 px` + prévia em tempo real).
- **Gravação Incremental (*Append*, `1.11`):** `MacroEditorService.append_document(extra, gap_ms=100)` atômico em 1 passo de `Undo`/`Redo` com deduplicação de IDs, botão *"Continuar (+)"* na `MacroTab` e restauração obrigatória da timeline ao cancelar countdown ou gravar 0 eventos.

### Retrocompatibilidade
- Configurações `config.json`, presets antigos e arquivos `.macker` / `.macker.json` de `v2.x`, `v3.0.0` e `v3.1.0` carregam integralmente com defaults seguros (`target_kind="mouse"`, `activation_mode="toggle"`, `playback_activation_mode="toggle"`, `humanization` desligada).

## [3.1.0] — 2026-12-24

### Adicionado
- **Licença GPL-3.0 no empacotamento (`LICENSE` & `THIRD_PARTY_NOTICES.txt`):** exibição obrigatória da licença no assistente Inno Setup (`LicenseFile`), inclusão de `LICENSE` e `THIRD_PARTY_NOTICES.txt` em `{app}\` e no ZIP Portátil, e endurecimento de `Assert-NoPersonalMacrosInStage` em `build_exe.ps1` para bloquear `.macker`, `.macker.json`, `config.json`, `.log` e `.macker_initialized`.
- **Pipeline automático de Release (`.github/workflows/release.yml` — `4.1`):** disparo em tags `v*` e `workflow_dispatch`, validação de paridade tag ↔ versão, portões `ruff` / `mypy` / `pytest`, Inno Setup 6, `build_exe.ps1 -ReleaseAll`, auditoria SHA-256 + conteúdo do ZIP portátil e ausência de `Qt6Network.dll`, e publicação automática no GitHub Release.
- **Verificador de atualizações no app (`core/updater.py` & `ui/update_dialog.py` — `4.2`):** implementado 100% em **stdlib Python pura** (zero `PySide6.QtNetwork`), com HTTPS + allowlist de hosts do GitHub (inclusive em redirects), verificação obrigatória de sidecar `.sha256` em tempo constante (`hmac.compare_digest`) com exclusão imediata em falha, checagem silenciosa opcional no boot e botão manual na aba Configurações.
- **Drag & Drop de macros (`3.3`):** arraste arquivos `.macker`, `.macker.json` ou `.json` diretamente do Explorer para qualquer aba da `MainWindow` (inclusive sobre `QLineEdit` na aba Macro), com destaque visual discreto e abertura adiada via `QTimer.singleShot(0, ...)` para evitar bloqueio OLE.
- **Guia rápido de 3 passos (`ui/onboarding_dialog.py`) & detector de conflito de atalhos (`core/hotkey_validator.py` — `3.13`):** onboarding exibido uma única vez no primeiro uso interativo (sem definir atalhos default e sem abrir em `offscreen`/CLI/`--restarting`), botão *"Guia rápido"* em Configurações, bloqueio de combinações de sistema perigosas (`Alt+F4`, `Ctrl+Alt+Del`, `Win`, `Alt+Tab`, etc.), avisos para teclas simples e prompt **Cancelar / Substituir** para duplicatas.
- ***Stop on User Movement* (`core/user_input_guard.py` — `1.13`):** controle multi-owner de captura de mouse em `Win32HookManager` (`set_mouse_requirement`/`clear_mouse_requirement`), estado `"paused_user"` com `pause()`/`resume()` e Safety Release imediato em `MacroPlayerService` e `AutoClickerService`, reset de âncora em `on_app_mouse_move` (zero falsos positivos), suporte a coordenadas negativas multi-monitor e controles de ação (`Parar`/`Pausar`) e sensibilidade (`10..500 px`) em Configurações.
- **Guia Microsoft Defender (`docs/DEFENDER_SUBMISSION.md` — `4.5`):** ficha técnica pré-preenchida e snippet PowerShell para coleta de metadados e hashes SHA-256 para submissão de falso positivo no portal Microsoft Security Intelligence.

## [3.0.0] — 2026-12-24

### Adicionado
- **Instalador nativo Windows (`Inno Setup 6`):** novo assistente em Português (Brasil) gerando `dist\Macker-Setup-v3.0.0-win64.exe` (+ `.sha256`), instalação por usuário por padrão (`%LOCALAPPDATA%\Programs\Macker`, sem UAC) com opção de instalar para todos os usuários (`C:\Program Files\Macker`), motor interno `--onedir` (abertura 3–5× mais rápida), `AppMutex=Local\MackerSingleInstanceMutex`, upgrades in-place e desinstalação segura que preserva `%APPDATA%\Macker` por padrão.
- **Arquitetura dual de armazenamento (`core/app_paths.py`):** detecção determinística entre modos **Instalado** (`installed.manifest`), **Portátil** (`portable.flag`, 100% autocontido em `macros\` + `data\`) e **Desenvolvimento**. No modo Instalado, as macros ficam sempre em `%APPDATA%\Macker\macros`, eliminando *split-brain* ao elevar UAC sob `Program Files`.
- **Associação nativa `.macker` + menu de contexto `.json`:** ícone próprio `assets/macker_doc.ico` para arquivos `.macker` (abrir com duplo clique) e ação não-intrusiva *"Abrir com Macker"* em `SystemFileAssociations\.json` (sem alterar o editor padrão de `.json` do Windows).
- **IPC de instância única via Win32 Named Pipe (`native/win32_ipc.py`):** JSON UTF-8 puro (limite `16 KB`, zero `pickle`, sem `Qt6Network.dll`) com SDDL de integridade média compatível com duplo clique no Explorer → instância elevada via UAC, Bandeja e PiP.
- **Pipeline de release completo (`build_exe.ps1`):** novas flags `-Installer`, `-Portable` e `-ReleaseAll` gerando `Macker-Setup-v3.0.0-win64.exe` e `Macker-Portable-v3.0.0-win64.zip` com seus `.sha256` e proteção automática contra vazamento de macros pessoais.
- **Identidade visual do instalador (`scripts/generate_assets.py`):** geradores determinísticos para `macker_doc.ico`, `installer_sidebar.bmp` (`164×314`) e `installer_header.bmp` (`55×58`).

### Corrigido
- **Cancelamento de UAC em `MainWindow._on_restart_as_admin()`:** reaquisição automática de Mutex/IPC, reabertura dos hooks/hotkeys e limpeza de argumentos posicionais antigos de arquivo em `restart_as_admin()`.

## [2.3.1] — 2026-12-05

### Corrigido
- **Estabilidade & Ciclo de Vida (Fase 1):**
  - `app.setQuitOnLastWindowClosed(False)` e identificador `Macker.App` em `main.py`, evitando fechamento inesperado ao minimizar para PiP/Bandeja; `SingleInstanceGuard` com mutex Win32 e handoff `--restarting` na elevação UAC.
  - Logging de exceções em threads (`threading.excepthook`), worker único com fila limitada (`maxsize=2`) para feedback sonoro e carga resiliente de JSON (`utf-8-sig`, `fsync` + retry em `os.replace`, backup `.corrupt.bak`).
  - Cache em `get_default_macros_dir()`, probe com UUID único, nomes DOS bloqueados em `sanitize_macro_filename()`, flag `legacy_macros_migrated` impedindo recriação de macros excluídas ("macros zumbis"), e desacoplamento de `models/key_names.py`.
  - Validações estritas e limites seguros (`int32`, rejeição de `NaN`/`Inf`/`bool`, unicidade global de IDs) em `KeyboardAction`, `MouseEvent`, `MacroDocument`, `HotkeyBinding`, `HotkeyConfig` e `AutoClickerConfig`.
- **Camada Nativa Win32 (Fase 2):**
  - Retorno seguro em `ShellExecuteW` (`c_ssize_t`), distinção de `"NumEnter"` (`0x0D` estendido), envio `wVk` para Pause/Mídia e remoção de `VK_MENU` sintético ao focar janelas via `AttachThreadInput`.
  - Inicialização segura da thread de hooks (`PeekMessageW` antes de publicar `_hook_thread_id`, status real de `SetWindowsHookExW`), troca atômica da configuração de mouse, rejeição estrita de `XButton` inválido (`xbtn not in (1, 2)`), e encaminhamento de `KeyUp` durante captura.
  - Detecção e throttle de bloqueios UIPI em `SendInput`, TTL de `2.0 s` no cache do Virtual Desktop, proteção contra reciclagem de `HWND` (não persistindo `hwnd` em `config.json`), filtro de superfícies UWP `DWMWA_CLOAKED` e limite seguro de `spin_window_s <= 0.005` em `wait_until`.
- **Motor Core, Hotkeys, Playback & Auto Clicker (Fase 3):**
  - Reconciliação de modificadores presos via `GetAsyncKeyState`, captura tokenizada com filtro de `AltGr` ABNT2 (`0x21D`) e guarda de estado ativo em `emergency_stop`.
  - Fechamento automático de botões do mouse pendentes em `recorder.stop()`, proteção de modificadores longos (`> 600 ms`), supressão de auto-repeat inicial pós-gatilho, `_lifecycle_lock` e `_saved_undo_depth` no editor.
  - Mesma prioridade para eventos do mouse em `build_schedule()`, fusão segura de intervalos estritamente sobrepostos, restauração de teclas/botões suspensos após pausa do Modo Foco Seguro, `_safety_release()` entre ciclos repetidos e piso cancelável de `10 ms` para macros `0 ms` repetidas.
  - Monitoramento de foco em fatias de `50 ms` no Auto Clicker (`Double` e `Hold`), folga mínima de `2 ms` solto e checagem de reentrância em `play_blocking`/`run_blocking`.
- **Interface & Widgets (Fase 4):**
  - Propagação global de bloqueio `any_busy` durante execução/gravação, escopo local de `QShortcut` na timeline, parada ativa antes do diálogo de descarte no fechamento e proteção `try/except OSError` no flush da configuração ao encerrar.
  - Diálogos com pai visível no modo PiP, restauração segura do `MainWindow` ao fechar PiP e clamp de posição nos monitores, confirmação de sobrescrita/descarte, limpeza automática da busca ao carregar nova macro, comparação canônica de caminhos ao renomear e filtro `(vk_code, extended)` na remoção em lote.
  - Cancelamento automático de captura de atalho ao trocar foco/aba/PiP, estabilização de `StableComboBox` (`Alt+Tab`), `FlowContainer.sync_height()`, `PositionPickerOverlay` multi-monitor, `LiveHudOverlay` na tela ativa e cache atômico por usuário de ícones de tema.
- **Build, CI, Scripts & Cobertura de Testes (Fase 5):**
  - Proteção de `$MacrosBackup` no `finally` de `build_exe.ps1` com `$RestoreSucceeded`, exclusividade `-OneFile`/`-OneDir`, `--specpath build`, filtro estrito `*.macker.json`, checagem de sincronia de versão e paridade para `-Mode nuitka` + `-Zip`.
  - Checagem de erro PNG em `scripts/generate_assets.py`, configuração `ruff` + `mypy` em `pyproject.toml`, matriz Python `3.11`/`3.12`/`3.13` no CI e nova suíte de regressão/unidade para hooks, logging, som, picker e smoke `Fusion`.

## [2.3.0] — 2026-12-05

### Adicionado
- **8 temas visuais modernos de alto contraste (`ui/theme.py`):** registro extensível `THEMES` com `is_dark_theme()`, barra de título nativa sincronizada via `dwmapi` e token `accent_fg` em todas as paletas: **Grafite Escuro**, **Claro**, **Meia-Noite**, **Ametista**, **Esmeralda**, **Rosé Pine**, **Obsidiana Âmbar** e **Nord Ártico**.
- **Botão "Duplicar macro" em 1 clique (`[S5]`):** ação direta na barra superior de `Macros salvas...` (`duplicate_library_macro()`) para criar cópias incrementais (`(Cópia)`, `(Cópia 2)`) sem sobrescrever a original.
- **Limitador real de `10 ms` no Auto Clicker com explicação no hover:** `MIN_AUTOCLICKER_INTERVAL_MS = 10` em execução (incluindo `jitter_ms`), mantendo o valor digitado pelo usuário nos campos, exibindo `10 ms (mínimo)  •  ~100.0/s` com destaque visual e tooltip detalhado na aba Auto Clicker e no PiP.
- **Motor do Auto Clicker ultra-leve (`[S2]`):** espera 100% via kernel (`wait_until(..., spin_window_s=0.0)`) sem *spin-wait* e envio em lote (`Win32InputSimulator.mouse_click()`) em uma única chamada `SendInput` quando `click_hold_ms == 0`.

### Alterado
- **Executável único simplificado em `app\Macker.exe` (`--onefile`):** `build_exe.ps1` agora gera por padrão um único `Macker.exe` na pasta limpa `app\` acompanhado apenas de `app\macros\`, consolidando e preservando automaticamente macros salvas existentes (`[S4]`) e gerando `.zip` de release limpo (sem macros pessoais). Pasta `app/` adicionada ao `.gitignore`.

### Corrigido
- **Bug de rolagem ao trocar de macro (`StableComboBox`):** criado `StableComboBox` com `QListView` dedicado (`autoScroll=False`, `ScrollPerPixel`, `UI_AnimateCombo=False` e bloqueio de `wheelEvent` quando o popup está fechado), adiamento seguro de `refresh` enquanto o popup estiver aberto, eliminação da entrada duplicada no dropdown do PiP e proteção contra arrasto da janela PiP ao clicar em combos/botões.

## [2.2.0] — 2026-12-01

### Adicionado
- **Pasta dedicada `macros/` nos arquivos do app + leitura automática:** as macros agora ficam salvas em `macros/` ao lado de `Macker.exe` (e `<raiz>/macros/` em desenvolvimento, com fallback automático para `%APPDATA%\Macker\macros` se o diretório for somente leitura) e são listadas automaticamente na aba Macro (`Macros salvas...`) e no PiP.
- **Migração automática no boot (`migrate_legacy_macros()`):** copia macros `.macker.json` / `.json` legadas de `%APPDATA%\Macker\macros` para a nova pasta `macros/` sem sobrescrever arquivos existentes.
- **Monitoramento em tempo real (`QFileSystemWatcher`) + botão "Abrir pasta":** alterações feitas diretamente pelo Windows Explorer em `macros/` atualizam o seletor automaticamente (`[S2]`).
- **Botão "Ocultar / Mostrar cards" em 1 clique:** recolhe `CAPTURAR` + `REPRODUÇÃO` (persistido em `AppConfig.macro_cards_collapsed`) para maximizar a área da timeline em telas pequenas (`[S1]`).
- **Gestão rápida de macros salvas:** ações diretas para **Renomear** e **Excluir** macros da pasta `macros/` pela barra superior (`[S3]`).
- **Reabertura automática da última macro (`AppConfig.last_macro_path`):** o Macker já reabre automaticamente a última macro utilizada ao iniciar (`[S4]`).
- **Teste automatizado de geometria mínima (`680×480`) no `pytest` (`[S5]`):** valida altura real dos controles, ausência de corte horizontal e zero sobreposição entre toolbar e `QTableView`.

### Alterado
- **Salvamento simplificado:** removido o botão redundante `Biblioteca`; clicar em **Salvar** grava diretamente na pasta `macros/` usando o nome informado no campo `Nome:` do card `REPRODUÇÃO`.
- **Proteção no `build_exe.ps1`:** preserva `dist\Macker\macros\` durante rebuilds com PyInstaller e gera o pacote `-Zip` de release limpo (sem macros pessoais).

### Corrigido
- **Layout mínimo blindado em `680×480`:** criado `FlowContainer` com sincronização de altura real em todas as barras com quebra de linha, adicionada `QScrollArea` à `MacroTab`, alturas mínimas explícitas em inputs/tabela (`>= 180 px`) e `wordWrap` no resumo da timeline.
- **Polimento visual dos controles:** checkmark branco nítido em `QCheckBox::indicator:checked`, seta/chevron + padding direito em `QComboBox` e setas sutis em `QSpinBox`/`QDoubleSpinBox` gerados via PNG nativo sem depender de `QtSvg` (`[S3]`).

## [2.1.0] — 2026-12-01

### Adicionado
- **Layout dinâmico e adaptativo:** novo `FlowLayout` com quebra automática de linha, `QScrollArea` transparente em Auto Clicker e Configurações, rail lateral recolhível (`58 px` só ícones abaixo de `960 px` ou via toggle), empilhamento responsivo de cards e `QComboBox` com elisão segura.
- **Modo Mínimo Picture-in-Picture (PiP) contextual (`ui/mini_pip_window.py`):** mini janela flutuante `Always-on-Top` arrastável abrindo no modo **Macro** ou **Auto Clicker** com switch rápido `Macro | Clicker`, botão `Expandir`, opacidade ajustável com auto-fade (`[V1]`), pulso em `REC` + beep sonoro opcional (`[V3]`), foco automático opcional na janela alvo (`[F2]`) e posição persistida validada nos monitores conectados.
- **Botão Pin ("Sempre no topo")** na janela principal (`[V2]`).
- **Biblioteca rápida de macros** (`%APPDATA%\Macker\macros\`) integrada à aba Macro e ao PiP (`[F1]`).
- **Edição avançada em lote na timeline de teclado:** filtro/busca por tecla, remoção de todas as ocorrências de uma tecla e deslocamento de início em `±ms` com suporte a `Undo`/`Redo` (`[F3]`).
- **Presets rápidos no Auto Clicker** salvos em `config.json` e acessíveis no PiP (`[F4]`).
- **Otimizações:** atualização incremental (`beginInsertRows` + `dataChanged`) no Live Feed do `TimelineTableModel` (`[O1]`), cache de métricas do Virtual Desktop no `Win32InputSimulator` (`[O2]`) e flag `-Zip` com geração de `.sha256` em `build_exe.ps1` (`[O3]`).
- **Pronto para GitHub:** `.gitattributes`, `README.md`, `CHANGELOG.md`, `.github/workflows/ci.yml` e versionamento Git em `main`.

### Corrigido
- Quebra de limites de botões e controles ao exibir atalhos compostos, estados de pausa/contagem ou ao redimensionar a janela para larguras menores (`680 × 480`) e DPI elevado.

## [2.0.0] — 2026-12-01

### Adicionado
- Redesign completo da interface em **Grafite Escuro Neutro** + **Tema Claro**, barra de título nativa sincronizada (`dwmapi`), navegação lateral e ícones vetoriais via `QPainter`.
- **Atalhos globais compostos** (`Ctrl+F1`, `Shift+Esc`, etc.) começando em branco por padrão, capturados diretamente via hook Win32.
- **Botões unificados com mudança de cor** (`Gravar`/`Parar`, `Reproduzir`/`Parar`, `Iniciar`/`Parar`) e botão toggle explícito **`∞`**.
- **Modo Foco Seguro:** seletor de janela alvo com pausa automática + *Safety Release* ao perder foco.
- **Live Feed** durante gravação sobre `QTableView` virtualizado com barra visual de simultaneidade, `Undo`/`Redo`, exclusão em lote e *trim leading silence*.
- Overlay fullscreen com mira no *Pick Location*, `click_hold_ms`, jitter de posição (`± px`), logging rotativo, escrita atômica de configurações, ícone próprio `assets/macker.ico` e metadados Windows (`version_info.txt`).

## [1.0.0] — 2026-12-01

### Adicionado
- Versão inicial do **Macker** em Python (`PySide6` + `ctypes` Win32): Macro Recorder com teclas simultâneas, filtros na origem, edição exclusiva de teclado, Auto Clicker (`Left`/`Middle`/`Right`) e build via PyInstaller.
