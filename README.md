<div align="center">

<img src="docs/assets/macker-logo.svg" alt="Macker Logo" width="88" height="88">

# Macker

Macro Recorder e Auto Clicker nativo para Windows 10/11 com timeline visual, teclas simultâneas por Hardware Scan Code e foco seguro.

**Português (BR)** | [English (US)](README.en.md)

[![CI](https://github.com/brunogmanhaes-cell/Macker/actions/workflows/ci.yml/badge.svg)](https://github.com/brunogmanhaes-cell/Macker/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/brunogmanhaes-cell/Macker?label=Release)](https://github.com/brunogmanhaes-cell/Macker/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/brunogmanhaes-cell/Macker/total?label=Downloads)](https://github.com/brunogmanhaes-cell/Macker/releases)
[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)](LICENSE)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D6?logo=windows&logoColor=white)
[![GitHub Pages](https://img.shields.io/badge/Landing%20Page-GitHub%20Pages-222222?logo=githubpages&logoColor=white)](https://brunogmanhaes-cell.github.io/Macker/)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)

**[Baixar Última Release](https://github.com/brunogmanhaes-cell/Macker/releases/latest)** · **[Landing Page Oficial](https://brunogmanhaes-cell.github.io/Macker/)** · **[Changelog](CHANGELOG.md)**

</div>

---

**Macker** (`v3.6.0`) é um **Macro Recorder** e **Auto Clicker** desktop nativo para Windows 10/11 escrito em Python (`PySide6` + API Win32 via `ctypes`), projetado para automação de tarefas repetitivas e jogos de farm com precisão sub-milissegundo, proteção contra teclas presas e interface adaptativa.

> **Transparência de desenvolvimento:** este projeto foi escrito **100% com IA** sob direção arquitetural humana e validação rigorosa — incluindo **auditoria técnica dupla independente**, **406+ testes automatizados (`pytest`)**, checagem estática (`ruff` + `mypy`) e integração contínua no GitHub Actions.

## Índice

- [Galeria Visual](#galeria-visual)
- [Principais Recursos](#principais-recursos)
- [Macker vs. Gravadores Comuns](#macker-vs-gravadores-comuns)
- [Instalação no Windows](#instalação-no-windows)
- [Requisitos](#requisitos)
- [Código-Fonte e Testes](#código-fonte-e-testes)
- [Benchmarks Reais](#benchmarks-reais)
- [Uso Responsável e Governança](#uso-responsável-e-governança)
- [Licença e Avisos de Terceiros](#licença-e-avisos-de-terceiros)

---

## Galeria Visual

Capturas reais da interface em **Português (BR)** (geradas automaticamente em execução real):

| Timeline Visual (Gantt / Piano Roll) | Auto Clicker e Auto Key Presser |
| :---: | :---: |
| ![Timeline Visual do Macker com teclas simultâneas](docs/assets/preview-timeline-pt.png) | ![Auto Clicker e Auto Key Presser do Macker](docs/assets/preview-clicker-pt.png) |
| Edição de teclas simultâneas, zoom, snap `10 ms` e `Undo`/`Redo` por arrasto | Cliques a até `10 ms`, Hold-to-Run, jitter e mira fullscreen |

| Temas Nativos e Editor WCAG | Paleta de Comandos (`Ctrl+K`) |
| :---: | :---: |
| ![Temas visuais nativos e editor WCAG do Macker](docs/assets/preview-themes-pt.png) | ![Paleta de Comandos Ctrl+K do Macker](docs/assets/preview-palette-pt.png) |
| 8 temas nativos de alto contraste + temas personalizados validados | Navegação instantânea por teclado para ações, macros e perfis |

<div align="center">

![Modo Picture-in-Picture flutuante do Macker](docs/assets/preview-pip-pt.png)

*Modo Picture-in-Picture (PiP) flutuante `Always-on-Top` com switch rápido `Macro | Clicker` e foco seguro.*

</div>

---

## Principais Recursos

- **Macro Recorder com Teclas Simultâneas (`W` + `Space`)**
  - Registra transições reais (`KeyDown`/`KeyUp`) usando **Hardware Scan Codes** (`SendInput`), deduplicando auto-repeat do Windows e indexando por tecla física `(scan_code, extended)`.
  - **Filtros na origem:** habilite ou desabilite independentemente **Teclado**, **Cliques/Scroll** e **Movimentos do Mouse** (categorias desmarcadas não são gravadas).
  - **Registro ao vivo (Live Feed incremental):** acompanhe teclas seguradas e eventos capturados em tempo real na timeline virtualizada (`QTableView`) com barra visual de simultaneidade.
  - **Edição completa restrita ao teclado:** troque a tecla, ajuste início/duração (`ms`), adicione, reordene, desloque em lote (`±ms`), remova todas as ocorrências de uma tecla, apare a espera inicial e use `Ctrl+Z` / `Ctrl+Y`. Eventos de mouse permanecem estritamente **somente leitura**.
  - **Biblioteca de macros (`.macker` / `.macker.json`):** grave na pasta `macros/`, organize por subpastas/categorias, favoritos (`★`), tags e busca instantânea; duplique, renomeie, exclua, **continue gravando incrementalmente (`Continuar (+)`)** em 1 passo de Undo, **otimize movimentos do mouse (Ramer-Douglas-Peucker)**, abra arquivos com duplo clique ou **Drag & Drop** (com IPC de instância única) e reabra a última macro automaticamente ao iniciar.
  - **Humanização Avançada (opt-in):** variação opcional de velocidade, jitter de duração de tecla/pausa e curvas de Bézier cúbicas suaves para saltos de mouse `> 40 px` (desligada por padrão para determinismo absoluto).

- **Auto Clicker e Auto Key Presser Completo e Ultra-Leve**
  - Botões **`Left`**, **`Middle`**, **`Right`**, **`X1 (Voltar)`** e **`X2 (Avançar)`** **ou modo Teclado (Auto Key Presser)** nos modos **`Simples`**, **`Duplo`** e **`Segurar (Hold)`**.
  - **Modo *Hold-to-Run* (Segurar para Ativar):** ative tanto o Auto Clicker/Key Presser quanto a reprodução de macro segurando uma tecla ou botão lateral (`Mouse X1`/`Mouse X2`), com reconciliação `GetAsyncKeyState` e Safety Release imediato.
  - Intervalo em Horas, Minutos, Segundos e Milissegundos (limitador de segurança real de **`10 ms` / `~100 cliques/s`** e aviso explicativo no hover), **Jitter (`± ms`)**, **Duração do clique (`click_hold_ms`)** e **Jitter de posição (`± px`)**.
  - Espera via kernel sem *spin-wait* e envio em lote (`SendInput`) quando `Duração = 0 ms` para uso mínimo de CPU.
  - **Overlay fullscreen com mira multi-monitor** para capturar coordenadas `(X, Y)` sem clicar na janela de baixo.
  - **Presets rápidos** configuráveis e salvos automaticamente.

- **Modo Mínimo Picture-in-Picture (PiP) Contextual**
  - Recolhe a janela principal para um mini painel flutuante `Always-on-Top` arrastável adaptado à ferramenta escolhida (**Macro** ou **Auto Clicker**), com switch rápido `Macro | Clicker`, opacidade configurável com auto-fade, foco automático opcional na janela alvo e sincronização total de estados.

- **Modo Foco Seguro, Safety Release e Atalhos Globais**
  - Escolha uma janela alvo (ex.: `Roblox`) para pausar automaticamente com **Safety Release imediato** (soltando todas as teclas/botões) sempre que a janela perder o foco (`Alt+Tab`), retomando ao voltar para ela e restaurando teclas/botões que estavam segurados.
  - **Atalhos globais compostos** (`Ctrl+F1`, `Shift+Esc`, etc.), começando em branco para configuração livre, com **detector de conflitos** e bloqueio de combinações de alto risco (`Alt+F4`, `Ctrl+Alt+Del`, `Win`, etc.).
  - ***Stop on User Movement*:** opção configurável para **parar** ou **pausar** automaticamente (com Safety Release imediato) ao detectar movimento físico do mouse ou tecla do usuário durante reprodução/Auto Clicker.

- **Experiência, Segurança e Personalização**
  - **Guia rápido de 3 passos** no primeiro uso (reabrível em **Configurações → Guia rápido**) e **verificador de atualizações integrado** com validação obrigatória de SHA-256 (stdlib Python pura, sem `Qt6Network.dll`).
  - **Multi-idioma (`PT-BR` / `EN-US`)**, **Perfis por Jogo/Aplicativo** (troca atômica pelo cabeçalho ou PiP) e **Paleta de Comandos (`Ctrl+K`)**.
  - **Editor Visual em Timeline (*Piano Roll* / Gantt em `QPainter`)** com zoom, multi-drag, Snap `10 ms`, 1 `Undo` por arrasto e `MouseEvent` somente leitura.
  - **8 temas visuais nativos de alto contraste** (**Grafite Escuro**, **Claro**, **Meia-Noite**, **Ametista**, **Esmeralda**, **Rosé Pine**, **Obsidiana Âmbar** e **Nord Ártico**) + **Editor de Temas Personalizados** com validação de contraste WCAG 2.1, Exportar/Importar `.json`, barra de título nativa sincronizada (`dwmapi`) e layout responsivo.

---

## Macker vs. Gravadores Comuns

| Critério Técnico | Macker (`v3.6.0`) | Gravadores Comuns |
| :--- | :---: | :---: |
| Teclas simultâneas reais por Hardware Scan Code | Sim (`KeyDown`/`KeyUp` físicos) | Geralmente sequencial ou sem scan code |
| Timeline visual editável (Gantt / Piano Roll + `Undo`/`Redo`) | Sim (com Snap `10 ms` e multi-drag) | Raramente ou lista simples em texto |
| Safety Release em `Alt+Tab` / movimento do usuário | Sim (imediato + Foco Seguro) | Raro (risco de tecla presa) |
| Auto Clicker `10 ms` com Hold-to-Run e lote `SendInput` | Sim (botões `L/M/R/X1/X2` + teclado) | Básico ou sem modo Hold-to-Run |
| Modo portátil 100% autocontido (`portable.flag`) | Sim (`macros\` e `data\` locais) | Muitas vezes espalha arquivos no sistema |
| Verificação SHA-256 e Updater integrado (sem `Qt6Network.dll`) | Sim (stdlib Python + `.sha256`) | Raramente disponível |
| Código aberto GPL-3.0 sem anúncios ou telemetria | Sim (100% auditável no GitHub) | Frequentemente fechado ou adware |

---

## Instalação no Windows

Baixe a versão mais recente na [página de Releases](https://github.com/brunogmanhaes-cell/Macker/releases/latest) ou acesse a **[Landing Page Oficial](https://brunogmanhaes-cell.github.io/Macker/)**:

### 0. Via `winget` (após aprovação em `microsoft/winget-pkgs`)

```powershell
winget install Macker.Macker
```

### 1. Instalador Nativo (Recomendado) — `Macker-Setup-v3.6.0-win64.exe` (+ `.sha256`)

- Instala por usuário sem exigir senha de Administrador (`%LOCALAPPDATA%\Programs\Macker`), com opção no assistente para instalar para todos os usuários (`C:\Program Files\Macker`).
- Abertura rápida (`--onedir` interno), atalhos no Menu Iniciar/Área de Trabalho, associação de duplo clique para `.macker` e menu de contexto *"Abrir com Macker"* em `.json` (sem alterar seu editor padrão).
- **Onde ficam suas macros (Modo Instalado):** `%APPDATA%\Macker\macros\` (acessível pelo botão *"Abrir pasta"* nas abas **Macro** e **Configurações**), preservadas em atualizações, elevações UAC e desinstalações.

### 2. Versão Portátil — `Macker-Portable-v3.6.0-win64.zip` (+ `.sha256`)

- Não requer instalação. Descompacte em qualquer pasta ou pendrive e execute `Macker.exe`.
- Com `portable.flag` presente, suas macros (`macros\`), configurações e logs (`data\`) ficam 100% autocontidos na própria pasta portátil.

### Verificação de Integridade SHA-256 (PowerShell)

Baixe o instalador (ou ZIP portátil) e o arquivo `.sha256` correspondente na mesma pasta e execute:

```powershell
$file = "Macker-Setup-v3.6.0-win64.exe"
$expected = (Get-Content "$file.sha256").Split()[0].ToLower()
$actual = (Get-FileHash $file -Algorithm SHA256).Hash.ToLower()
if ($actual -eq $expected) { "SHA-256 OK: $actual" } else { throw "HASH DIVERGENTE: $actual != $expected" }
```

---

## Requisitos

- Windows 10 ou Windows 11 (64 bits)
- Python `3.11+` (apenas para rodar do código-fonte; o instalador e o portátil são autocontidos)
- Inno Setup 6 (apenas para gerar `Macker-Setup-*.exe`: `winget install JRSoftware.InnoSetup`)

---

## Código-Fonte e Testes

### Executar pelo Código-Fonte

```powershell
# 1. Criar ambiente virtual
python -m venv .venv

# 2. Instalar dependências de execução e desenvolvimento
.\.venv\Scripts\pip.exe install -e ".[dev]"

# 3. Executar o Macker
.\.venv\Scripts\python.exe -m macker.main
```

### Rodar Testes e Checagens Estáticas

```powershell
.\.venv\Scripts\ruff.exe check src tests scripts
.\.venv\Scripts\mypy.exe src
.\.venv\Scripts\pytest.exe -v
```

### Gerar Instalador, Portátil e Executável Local (`build_exe.ps1`)

```powershell
# Release completa: Instalador Inno Setup + ZIP Portátil (+ .sha256)
.\build_exe.ps1 -ReleaseAll

# Apenas Instalador (dist\Macker-Setup-v3.6.0-win64.exe)
.\build_exe.ps1 -Installer

# Apenas Portátil autocontido (dist\Macker-Portable-v3.6.0-win64.zip)
.\build_exe.ps1 -Portable

# Build local rápido em app\Macker.exe preservando app\macros\
.\build_exe.ps1

# Build em pasta local (dist\Macker\Macker.exe)
.\build_exe.ps1 -OneDir

# Build otimizado com Nuitka (requer pip install nuitka)
.\build_exe.ps1 -Mode nuitka
```

---

## Benchmarks Reais

Resultados offline e reproduzíveis localmente com `.\.venv\Scripts\python.exe scripts\benchmark.py` (`NullInputBackend`, zero `SendInput` real):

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

## Uso Responsável e Governança

O Macker opera exclusivamente em **user-mode** por meio da API legítima `SendInput` do Windows — não injeta DLLs nem lê/modifica memória de outros processos. Ainda assim, respeite sempre os Termos de Serviço e regras de cada aplicativo ou jogo em que for utilizá-lo.

- **Histórico de versões:** [CHANGELOG.md](CHANGELOG.md)
- **Guia de contribuição:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **Política de segurança e divulgação responsável:** [SECURITY.md](SECURITY.md)
- **Publicação no WinGet:** [docs/WINGET_PUBLISHING.md](docs/WINGET_PUBLISHING.md)
- **Falsos positivos no Microsoft Defender / SmartScreen:** [docs/DEFENDER_SUBMISSION.md](docs/DEFENDER_SUBMISSION.md)

---

## Licença e Avisos de Terceiros

- Este projeto é distribuído sob a licença **[GNU General Public License v3.0 (GPL-3.0)](LICENSE)** — software livre, fornecido **"no estado em que se encontra" (AS IS)**, sem garantias de qualquer tipo (ver termos completos em [LICENSE](LICENSE)).
- Componentes de terceiros empacotados ou utilizados no build (incluindo **PySide6 / Qt 6**, **Python**, **PyInstaller** e **Inno Setup 6**) estão documentados em **[THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt)**.
