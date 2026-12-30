# Guia de Contribuição / Contributing Guide

Obrigado pelo interesse em contribuir com o **Macker**! Este guia reúne os padrões técnicos e o fluxo recomendado para manter o projeto enxuto, confiável e auditável.

## Princípios Arquiteturais

1. **Zero novas dependências de runtime:** utilize apenas **`PySide6`** e a **biblioteca padrão do Python (`stdlib`)** — sem pacotes externos extras (como `Pillow`).
2. **Compatibilidade headless (`offscreen`):** código de UI e scripts de geração visual devem funcionar com `QT_QPA_PLATFORM=offscreen`.
3. **Zero `Qt6Network.dll`:** qualquer funcionalidade HTTP/hash deve permanecer em `stdlib` Python.
4. **Paridade `PT-BR` / `EN-US`:** toda alteração visível na interface ou documentação bilíngue deve manter ambos os idiomas sincronizados.
5. **Execução estritamente user-mode:** automação via API Win32 documentada (`SendInput`), mantendo Safety Release e foco seguro intactos.
6. **Codificação limpa:** arquivos `.py`, `.md` e `.yml` devem usar **UTF-8 sem BOM**, quebras de linha **LF (`\n`)** e **sem tabulações (`\t`)**.

## Setup do Ambiente Local

Requisitos: Windows 10/11 (x64) e Python `3.11+`.

```powershell
# 1. Criar ambiente virtual
python -m venv .venv

# 2. Instalar o projeto em modo editável com dependências de desenvolvimento
.\.venv\Scripts\pip.exe install -e ".[dev]"

# 3. Executar o Macker
.\.venv\Scripts\python.exe -m macker.main
```

## Validação Obrigatória Antes de Abrir PR

Execute os três comandos abaixo e garanta **0 falhas e 0 erros**:

```powershell
.\.venv\Scripts\ruff.exe check src tests scripts
.\.venv\Scripts\mypy.exe src
.\.venv\Scripts\pytest.exe -v
```

Para executar testes de UI sem abrir janelas no desktop:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\pytest.exe -v
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
```

## Convenções de Branch e Commit

- Crie branches descritivas a partir de `main` (ex.: `fix/timeline-snap`, `feat/profile-export`, `docs/readme-update`).
- Utilize mensagens claras no padrão **Conventional Commits**:
  - `feat:` novo recurso
  - `fix:` correção de bug
  - `docs:` documentação e vitrine
  - `refactor:` refatoração sem mudança de comportamento
  - `perf:` melhoria de desempenho
  - `test:` criação ou ajuste de testes
  - `ci:` workflows e automação de build

## Higiene do Repositório

**Nunca** faça commit de arquivos pessoais ou artefatos locais de execução:

- `macros/` (macros pessoais)
- `config.json` e `library_meta.json`
- `*.log` e arquivos em `data/`
- Segredos, tokens ou chaves privadas

Antes de commitar, revise sempre `git status --short` e `git diff --stat`.

## Atualização de Assets Visuais

Os ícones, bitmaps do instalador e banner de Social Preview são reproduzíveis em código usando `PySide6` em modo `offscreen`:

- **Ícones e bitmaps do instalador:**
  ```powershell
  .\.venv\Scripts\python.exe scripts\generate_assets.py
  ```
- **Social Preview (`docs/assets/social-preview.png`, `1280×640`):**
  ```powershell
  .\.venv\Scripts\python.exe scripts\generate_social_preview.py
  ```

> **Importante:** preserve os 3 SVGs legados em `docs/assets/` (`shot-timeline.svg`, `shot-themes.svg` e `shot-pip.svg`), validados pela suíte de testes da Landing Page.

## Envio do Pull Request

Ao abrir seu PR, siga integralmente o checklist de `.github/PULL_REQUEST_TEMPLATE.md`. Mudanças de comportamento devem vir acompanhadas de testes em `tests/` e, quando houver alteração visual, de capturas de tela atualizadas.
