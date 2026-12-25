# Macker

[![CI](https://github.com/brunogmanhaes-cell/Macker/actions/workflows/ci.yml/badge.svg)](https://github.com/brunogmanhaes-cell/Macker/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/brunogmanhaes-cell/Macker?label=Release)](https://github.com/brunogmanhaes-cell/Macker/releases/latest)
[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)](LICENSE)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D6?logo=windows&logoColor=white)

**Macker** é um **Macro Recorder** e **Auto Clicker** desktop nativo para Windows 10/11 escrito em Python (`PySide6` + API Win32 via `ctypes`), projetado para automação de tarefas repetitivas e jogos de farm com precisão sub-milissegundo, segurança contra teclas presas e interface adaptativa.

> **Transparência de desenvolvimento:** este projeto foi escrito **100% com IA** sob direção arquitetural humana e validação rigorosa — incluindo **auditoria técnica dupla independente**, **98+ testes automatizados (`pytest`)**, checagem estática (`ruff` + `mypy`) e integração contínua no GitHub Actions.

---

## Principais Recursos

- **Macro Recorder com Teclas Simultâneas (`W` + `Space`)**
  - Registra transições reais (`KeyDown`/`KeyUp`) usando **Hardware Scan Codes** (`SendInput`), deduplicando auto-repeat do Windows e indexando por tecla física `(scan_code, extended)`.
  - **Filtros na origem:** habilite ou desabilite independentemente **Teclado**, **Cliques/Scroll** e **Movimentos do Mouse** (categorias desmarcadas não são gravadas).
  - **Registro ao vivo (Live Feed incremental):** acompanhe teclas seguradas (`segurando`) e eventos capturados em tempo real na timeline virtualizada (`QTableView`) com barra visual de simultaneidade.
  - **Edição completa restrita ao teclado:** troque a tecla, ajuste início/duração (`ms`), adicione, reordene, desloque em lote (`±ms`), remova todas as ocorrências de uma tecla, apare a espera inicial e use `Ctrl+Z` / `Ctrl+Y`. Eventos de mouse permanecem estritamente **somente leitura**.
  - **Biblioteca de macros (`.macker` / `.macker.json`):** clique em **Salvar** para gravar diretamente na pasta `macros/`, alterne em 1 clique na aba Macro ou no PiP, duplique, renomeie ou exclua direto na barra superior, **continue gravando incrementalmente (`Continuar (+)`)** em 1 passo de Undo, **otimize movimentos do mouse (Ramer-Douglas-Peucker)**, abra arquivos com duplo clique ou **Drag & Drop** (com IPC de instância única) e reabra a última macro automaticamente ao iniciar.
  - **Humanização Avançada (opt-in):** variação opcional de velocidade, jitter de duração de tecla/pausa e curvas de Bézier cúbicas suaves para saltos de mouse `> 40 px` (desligada por padrão para determinismo absoluto).

- **Auto Clicker & Auto Key Presser Completo e Ultra-Leve**
  - Botões **`Left`**, **`Middle`**, **`Right`**, **`X1 (Voltar)`** e **`X2 (Avançar)`** **ou modo Teclado (Auto Key Presser)** nos modos **`Simples`**, **`Duplo`** e **`Segurar (Hold)`**.
  - **Modo *Hold-to-Run* (Segurar para Ativar):** ative tanto o Auto Clicker/Key Presser quanto a reprodução de macro segurando uma tecla ou botão lateral (`Mouse X1`/`Mouse X2`), com reconciliação `GetAsyncKeyState` e Safety Release imediato.
  - Intervalo em Horas, Minutos, Segundos e Milissegundos (com limitador de segurança real de **`10 ms` / `~100 cliques/s`** e aviso explicativo no hover), **Jitter (`± ms`)**, **Duração do clique (`click_hold_ms`)** e **Jitter de posição (`± px`)**.
  - Espera via kernel sem *spin-wait* e envio em lote (`SendInput`) quando `Duração = 0 ms` para uso mínimo de CPU.
  - **Overlay fullscreen com mira** para capturar coordenadas `(X, Y)` sem clicar na janela de baixo.
  - **Presets rápidos** configuráveis e salvos automaticamente.

- **Modo Mínimo Picture-in-Picture (PiP) Contextual**
  - Recolhe a janela principal para um mini painel flutuante `Always-on-Top` arrastável adaptado à ferramenta escolhida (**Macro** ou **Auto Clicker**), com switch rápido `Macro | Clicker`, opacidade configurável com auto-fade, foco automático opcional na janela alvo e sincronização total de estados.

- **Modo Foco Seguro + Safety Release**
  - Escolha uma janela alvo (ex.: `Roblox`) para pausar automaticamente com **Safety Release imediato** (soltando todas as teclas/botões) sempre que a janela perder o foco (`Alt+Tab`), retomando ao voltar para ela (e restaurando teclas/botões que estavam segurados).
  - **Atalhos globais compostos** (`Ctrl+F1`, `Shift+Esc`, etc.), começando em branco para configuração livre, com **detector de conflitos** e bloqueio de combinações de alto risco (`Alt+F4`, `Ctrl+Alt+Del`, `Win`, etc.).
  - ***Stop on User Movement*:** opção configurável para **parar** ou **pausar** automaticamente (com Safety Release imediato) ao detectar movimento físico do mouse ou tecla do usuário durante reprodução/Auto Clicker.
  - **Guia rápido de 3 passos** no primeiro uso (reabrível em **Configurações → Guia rápido**) e **verificador de atualizações integrado** com validação obrigatória de SHA-256 (stdlib Python pura, sem `Qt6Network.dll`).
  - **Multi-idioma (`PT-BR` / `EN-US`)**, **Biblioteca Profissional** (subpastas/categorias, favoritos `★`, tags fora de `macros/` e busca instantânea), **Perfis por Jogo/Aplicativo** (troca atômica pelo cabeçalho ou PiP) e **Paleta de Comandos (`Ctrl+K`)**.
  - **Editor Visual em Timeline (*Piano Roll* / Gantt em `QPainter`)** com zoom, Snap `10 ms`, 1 `Undo` por arrasto e `MouseEvent` somente leitura, mais **Editor de Temas Personalizados** com validação de contraste WCAG 2.1 e Exportar/Importar `.json`.
  - **8 temas visuais nativos de alto contraste** (**Grafite Escuro**, **Claro**, **Meia-Noite**, **Ametista**, **Esmeralda**, **Rosé Pine**, **Obsidiana Âmbar** e **Nord Ártico**) + temas personalizados ilimitados, com barra de título nativa sincronizada (`dwmapi`) e layout responsivo.

---

## Instalação no Windows (Recomendado)

Baixe a versão mais recente na [página de Releases](https://github.com/brunogmanhaes-cell/Macker/releases/latest) ou acesse a **[Landing Page Oficial](https://brunogmanhaes-cell.github.io/Macker/)**:

0. **Via `winget` (após aprovação em `microsoft/winget-pkgs`):**
   ```powershell
   winget install Macker.Macker
   ```

1. **Instalador Nativo (Recomendado):** `Macker-Setup-v3.4.0-win64.exe` (+ `.sha256`)
   - Instala por usuário sem exigir senha de Administrador (`%LOCALAPPDATA%\Programs\Macker`), com opção no assistente para instalar para todos os usuários (`C:\Program Files\Macker`).
   - Abertura rápida (`--onedir` interno), atalhos no Menu Iniciar/Área de Trabalho, associação de duplo clique para `.macker` e menu de contexto *"Abrir com Macker"* em `.json` (sem alterar seu editor padrão).
   - **Onde ficam suas macros (Modo Instalado):** `%APPDATA%\Macker\macros\` (acessível pelo botão *"Abrir pasta"* nas abas **Macro** e **Configurações**), preservadas em atualizações, elevações UAC e desinstalações.

2. **Versão Portátil:** `Macker-Portable-v3.4.0-win64.zip` (+ `.sha256`)
   - Não requer instalação. Descompacte em qualquer pasta ou pendrive e execute `Macker.exe`.
   - Com `portable.flag` presente, suas macros (`macros\`), configurações e logs (`data\`) ficam 100% autocontidos na própria pasta portátil.

---

## Requisitos

- Windows 10 ou Windows 11 (64 bits)
- Python `3.11+` (apenas para rodar do código-fonte; o instalador e o portátil são autocontidos)
- Inno Setup 6 (apenas para gerar `Macker-Setup-*.exe`: `winget install JRSoftware.InnoSetup`)

---

## Executar pelo Código-Fonte

```powershell
# 1. Criar ambiente virtual
python -m venv .venv

# 2. Instalar dependências
.\.venv\Scripts\pip.exe install -e ".[dev]"

# 3. Executar o Macker
.\.venv\Scripts\python.exe -m macker.main
```

## Benchmarks Reais (Offline & Reproduzíveis)

Reproduza localmente com `.\.venv\Scripts\python.exe scripts\benchmark.py` (`NullInputBackend`, zero `SendInput` real):

- **OS:** Windows 11 (`10.0.26300`) — AMD64 (12 cores) — Python 3.15.0

| Cenário | Modo | Métrica | Valor |
| :--- | :--- | :--- | ---: |
| Timer 10 ms | `spin_window_s=0.0` (kernel econômico) | jitter p50 / p95 / p99 | **0.32 / 0.56 / 0.62 ms** |
| Timer 10 ms | `spin_window_s=0.003` (híbrido sub-ms) | jitter p50 / p95 / p99 | **0.00 / 0.00 / 0.00 ms** |
| Auto Clicker 10 ms | `click_hold_ms=0` (batch) | CPS efetivo (100 cliques) | **98.3 CPS** (0.00% CPU) |
| Auto Clicker 10 ms | `click_hold_ms=10` | CPS efetivo (100 cliques) | **87.8 CPS** (0.00% CPU) |
| Escala (10.000 eventos) | `build_schedule()` | latência | **17.63 ms** |
| Escala (10.000 eventos) | `TimelineTableModel.set_items` | latência | **0.05 ms** |
| Escala (10.000 eventos) | `TimelineCanvasWidget.set_items + repaint` | latência | **10.37 ms** |

---

## Rodar Testes

```powershell
.\.venv\Scripts\pytest.exe -v
```

## Gerar Instalador, Portátil e Executável Local (`build_exe.ps1`)

```powershell
# Release completa: Instalador Inno Setup + ZIP Portátil (+ .sha256)
.\build_exe.ps1 -ReleaseAll

# Apenas Instalador (dist\Macker-Setup-v3.4.0-win64.exe)
.\build_exe.ps1 -Installer

# Apenas Portátil autocontido (dist\Macker-Portable-v3.4.0-win64.zip)
.\build_exe.ps1 -Portable

# Build local rápido em app\Macker.exe preservando app\macros\
.\build_exe.ps1

# Build em pasta local (dist\Macker\Macker.exe)
.\build_exe.ps1 -OneDir

# Build otimizado com Nuitka (requer pip install nuitka)
.\build_exe.ps1 -Mode nuitka
```

---

## Uso Responsável

O Macker opera exclusivamente em **user-mode** por meio da API legítima `SendInput` do Windows — não injeta DLLs nem lê/modifica memória de outros processos. Ainda assim, respeite sempre os Termos de Serviço e regras de cada aplicativo ou jogo em que for utilizá-lo.

Caso o Microsoft Defender ou SmartScreen emita alerta falso positivo em um executável não assinado, consulte o guia em **[docs/DEFENDER_SUBMISSION.md](docs/DEFENDER_SUBMISSION.md)**.

---

## Licença & Avisos de Terceiros

- Este projeto é distribuído sob a licença **[GNU General Public License v3.0 (GPL-3.0)](LICENSE)** — software livre, fornecido **"no estado em que se encontra" (AS IS)**, sem garantias de qualquer tipo (ver termos completos no arquivo `LICENSE`).
- Componentes de terceiros empacotados ou utilizados no build (incluindo **PySide6 / Qt 6**, **Python**, **PyInstaller** e **Inno Setup 6**) estão documentados em **[THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt)**.
