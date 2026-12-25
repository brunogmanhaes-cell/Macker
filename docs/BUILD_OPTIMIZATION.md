# Otimização de Build, Startup e Comparativo PyInstaller vs. Nuitka (`v3.4.0` — `4.7`)

Este documento consolida as otimizações de empacotamento, a allowlist inviolável de DLLs/plugins do PySide6 e as medições reais obtidas no Windows 11 para o **Macker `v3.4.0`**.

---

## 1. Medições Reais (`PyInstaller 6.22.3` — Windows 11, Python 3.15.0)

Medido via `scripts/measure_build.py` usando a nova flag CLI `--benchmark-startup --benchmark-output` (sem hooks globais, sem mutex e sem IPC, com encerramento limpo via `QTimer.singleShot(0, ...)`):

| Alvo / Artefato | Tamanho | Bytes | Cold Boot | Warm Boot (mediana) |
| :--- | ---: | ---: | ---: | ---: |
| **Desenvolvimento (`python -m macker.main`)** | — | — | `270,41 ms` | — |
| **Instalador (`Macker-Setup-v3.4.0-win64.exe`)** | **`20,56 MB`** | `21.560.928` | — | — |
| **Portátil (`Macker-Portable-v3.4.0-win64.zip`)** | **`45,40 MB`** | `47.602.534` | — | — |
| **Executável `--onefile` (`dist\Macker.exe`, 5 rodadas)** | `45,70 MB` | `47.917.563` | **`764,67 ms`** | **`935,56 ms`** |

> **Comparativo vs. `v3.3.0`:** mesmo adicionando o **Editor Visual em Timeline (Gantt `QPainter`)** e o **Editor de Temas Personalizados (WCAG 2.1)**, o instalador `Macker-Setup-v3.4.0-win64.exe` **encolheu `~602 KB`** (`22.162.578` → `21.560.928 bytes`) graças ao `Trim-QtOneDir` refinado e às exclusões seguras de stdlib/dev.

*(Nota: a pasta legada `dist\Macker\` remanescente de `v3.0.0` não foi reutilizada nesta medição; o instalador Inno Setup empacota diretamente a stage `--onedir` limpa e podada por `Trim-QtOneDir` gerada por `.\build_exe.ps1 -Mode pyinstaller -ReleaseAll`.)*

---

## 2. Otimizações Aplicadas na `v3.4.0`

1. **Lazy import de Qt em `src/macker/main.py`:** `from PySide6.QtCore import Qt` movido para dentro de `configure_application()`, reduzindo custo de import no caminho IPC de 2ª instância e limpando o cold start.
2. **Exclusões seguras de stdlib/dev (`build_exe.ps1`):** além dos **17 módulos Qt não utilizados** (incluindo `QtNetwork` e `QtSvg`), foram excluídos `tkinter`, `unittest`, `pydoc`, `doctest`, `pytest`, `mypy`, `ruff`, `xmlrpc` e `http.server`.
3. **Allowlist inviolável em `Trim-QtOneDir` (`build_exe.ps1`):**
   - **Removidos com segurança:** `plugins\imageformats\` não utilizados (`qgif.dll`, `qjpeg.dll`, `qwebp.dll`, `qtiff.dll`, `qsvg.dll`, `qwbmp.dll`, `qtga.dll`, `qicns.dll`, `qpdf.dll`), `plugins\platforms\` redundantes (`qminimal.dll`, `qdirect2d.dll`), pastas `sqldrivers`/`tls`/`networkinformation`/`generic`/`iconengines`, DLLs pesadas (`opengl32sw.dll`, `Qt6Pdf.dll`, `Qt6Network.dll`, `Qt6Svg.dll`, `Qt6Qml.dll`, `Qt6Quick.dll`) e traduções fora de `pt`/`en`.
   - **SEMPRE protegidos:** `Qt6Core.dll`, `Qt6Gui.dll`, `Qt6Widgets.dll`, `pyside6.abi3.dll`, `shiboken6.abi3.dll`, runtime MSVC CRT (`vcruntime140*.dll`, `msvcp140*.dll`), `plugins\platforms\qwindows.dll`, `plugins\imageformats\qico.dll` (ícone `assets/macker.ico`) e `plugins\styles\qmodernwindowsstyle.dll`.
4. **Sem UPX (`--noupx`):** mantido deliberadamente para minimizar falsos positivos no Microsoft Defender e SmartScreen.
5. **Portabilidade Nuitka:** adicionados `is_frozen_app()` (`src/macker/core/app_paths.py`, checando `sys.frozen` e `__compiled__`), suporte a `parents[2]` em `resolve_asset_path()` (`src/macker/ui/theme.py`) e paridade de exclusões `--nofollow-import-to` + `--include-qt-plugins=platforms,styles,imageformats` em `build_exe.ps1`.

---

## 3. Comparativo PyInstaller vs. Nuitka

| Critério | PyInstaller (`--onedir` / `--onefile`) | Nuitka (`--standalone` / `--onefile`) |
| :--- | :--- | :--- |
| **Disponibilidade no `.venv` atual** | ✅ Instalado (`6.22.3`) | ⏸ Não instalado neste ambiente |
| **Tempo de build** | ~1 min 35 s (`-ReleaseAll` completo) | Tipicamente mais lento (compilação C + GCC/MSVC) |
| **Requisitos no CI gratuito** | Zero toolchain C extra | Requer MSVC/MinGW64 no runner |
| **Tamanho `Setup.exe`** | **`20,56 MB`** (Inno Setup 6 LZMA) | Geralmente similar ou ligeiramente menor (depende das DLLs Qt) |
| **Startup (`--onefile`)** | `764,67 ms` cold / `935,56 ms` warm | Sem extração lenta se `--standalone` |
| **Compatibilidade PySide6 / `ctypes`** | 100% testada (`244/244` + build real) | Pronta via `is_frozen_app()` + `resolve_asset_path()` |

### Como Reproduzir a Comparação com Nuitka Localmente

```powershell
# 1. Instalar Nuitka (requer compilador C MSVC ou MinGW64)
.\.venv\Scripts\python.exe -m pip install nuitka

# 2. Gerar build Nuitka portátil
.\build_exe.ps1 -Mode nuitka -Portable

# 3. Medir tamanho e cold/warm startup com o mesmo script
.\.venv\Scripts\python.exe scripts\measure_build.py `
  --exe dist\nuitka\Macker.exe `
  --dist-dir dist `
  --runs 5
```

---

## 4. Decisão Técnica

**PyInstaller** (`--onedir` dentro do Instalador Inno Setup 6 + `--onefile` no ZIP Portátil) permanece como **motor padrão oficial de release** na `v3.4.0`:
- Build rápido e previsível no GitHub Actions (`windows-latest`), sem exigir toolchain C adicional;
- Instalador compacto (`20,56 MB`, redução real frente à `v3.3.0`);
- Sem `Qt6Network.dll`, sem `Qt6Svg.dll`, sem UPX e com validação automática da allowlist de plugins essenciais.

O suporte a `-Mode nuitka` permanece pronto e auditado em `build_exe.ps1` para futuras comparações quando Nuitka estiver instalado no ambiente de release.
