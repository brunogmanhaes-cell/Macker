# Guia de Captura de Mídia (Screenshots & GIFs — 1280×720)

Este guia descreve como substituir os mockups vetoriais (`docs/assets/shot-*.svg`) por capturas reais do Macker `v3.4.0` no Windows 10/11, mantendo estética consistente na paleta **Grafite Escuro** e carregamento rápido no GitHub Pages.

## Padrões Técnicos

- **Resolução alvo:** `1280×720` (16:9) — ou `2560×1440` redimensionado para `1280×720` com downscale bicúbico/Lanczos.
- **Formato recomendado:**
  - Screenshots estáticas: **WebP** (`q=85`) ou **PNG** otimizado (`< 250 KB` por arquivo).
  - Demonstrações curtas (drag/resize na Timeline, Live Feed): **GIF** otimizado (`12–15 fps`, `< 2 MB`, 4–7 segundos) ou **WebP animado**.
- **Tema padrão:** **Grafite Escuro** (`dark`), barra de título Windows sincronizada (`dwmapi`), idioma **PT-BR** (ou gerar pares `*-en.webp` se desejar alternar via `app.js`).
- **Privacidade:** use apenas uma macro de demonstração sintética (ex.: `demo_farm.macker`). **Nunca** exponha caminhos pessoais de usuário, nomes de janelas privadas ou macros pessoais.

---

## Roteiro de Capturas

### 1. `shot-timeline.svg` → Timeline Visual (Gantt / Piano Roll)
1. Abra o Macker no modo janela em `1280×720` com o tema **Grafite Escuro**.
2. Carregue ou grave uma macro curta (~3 segundos) contendo:
   - `W` segurado continuamente;
   - 3–4 pressões de `Space` sobrepostas ao `W` (e opcionalmente duas sobrepostas entre si para exibir sub-faixa);
   - 1 tecla `E` e `NumEnter`;
   - Alguns movimentos/cliques de mouse para evidenciar a faixa **Mouse (RO)**.
3. Alterne o toggle da barra para **Timeline**, clique em **Ajustar** e ative **Snap: 10 ms**.
4. Opcional (GIF): capture arrastando uma barra `Space`, redimensionando a borda direita e pressionando `Ctrl+Z` (mostrando **1 único passo de Undo**).
5. Salve como `docs/assets/shot-timeline.png` (ou `.webp`/`.gif`).

### 2. `shot-themes.svg` → Editor de Temas Personalizados (WCAG 2.1)
1. Vá em **Configurações → Personalizar...** para abrir o `ThemeEditorDialog`.
2. Clone o tema **Grafite Escuro** ou **Meia-Noite** e altere `accent` para uma cor vibrante (ex.: `#3B82F6` ou `#10B981`).
3. Mantenha visível:
   - A lista de tokens principais (`bg_app`, `bg_surface`, `accent`, `text`);
   - O painel de **Prévia ao vivo**;
   - Os badges de razão de contraste **WCAG 2.1 (`AA OK` / `AAA OK`)** e `accent_fg` automático.
4. Capture a janela em `1280×720` centralizada sobre fundo `#141416`.
5. Salve como `docs/assets/shot-themes.png` (ou `.webp`).

### 3. `shot-pip.svg` → PiP Contextual, Paleta `Ctrl+K` & Perfis
1. Abra uma janela neutra de fundo (ex.: papel de parede escuro liso ou app de teste sem dados pessoais).
2. Ative o **Modo Mínimo (PiP)** no canto superior direito com switch **Macro | Clicker** visível e `Foco Seguro` apontando para uma janela de exemplo.
3. Abra a **Paleta de Comandos (`Ctrl+K`)** digitando `tema` para listar temas nativos e personalizados.
4. Capture a composição em `1280×720`.
5. Salve como `docs/assets/shot-pip.png` (ou `.webp`).

---

## Como Substituir na Landing Page

1. Copie os novos arquivos para `docs/assets/`.
2. Em `docs/index.html`, atualize os atributos `src="./assets/shot-*.svg"` para o novo nome relativo (ex.: `./assets/shot-timeline.webp`), mantendo **sempre** o prefixo `./` (nunca `/`) e o `alt` descritivo.
3. Remova os SVGs antigos apenas se não forem mais referenciados (ou atualize os testes em `tests/test_landing_page.py`).
4. Valide localmente:
   ```powershell
   .\.venv\Scripts\python.exe -m http.server -d docs 8080
   .\.venv\Scripts\pytest.exe -v tests\test_landing_page.py
   ```
5. Abra `http://localhost:8080` no navegador, verifique desktop + mobile, alterne `PT-BR | EN-US` e confirme ausência de erros no console.

---

## English Quick Summary

Capture the app at `1280×720` in the **Graphite Dark** theme using a synthetic demo macro (`demo_farm.macker`) with no personal paths or private windows visible. Replace `docs/assets/shot-timeline.svg`, `shot-themes.svg`, and `shot-pip.svg` with optimized WebP/PNG (`< 250 KB`) or short GIFs (`< 2 MB`, 12–15 fps), keeping relative `./assets/...` paths and descriptive `alt` text in `docs/index.html`.
