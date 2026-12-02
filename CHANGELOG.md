# Changelog

Todas as mudanças notáveis do **Macker** estão documentadas neste arquivo.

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
