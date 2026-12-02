# Changelog

Todas as mudanças notáveis do **Macker** estão documentadas neste arquivo.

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
