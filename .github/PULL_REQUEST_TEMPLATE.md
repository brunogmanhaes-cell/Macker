## Resumo / Summary

Descreva de forma objetiva o que mudou e por quê.

- Issue relacionada: `#` (ou `N/A`)

## Tipo de mudança / Change Type

Marque as opções aplicáveis:

- [ ] `fix` — Correção de bug
- [ ] `feat` — Novo recurso
- [ ] `docs` — Documentação / vitrine
- [ ] `chore` — Manutenção / refatoração interna
- [ ] `ci` — Workflows / build / empacotamento
- [ ] `perf` — Melhoria de desempenho

## Checklist obrigatório / Mandatory Checklist

- [ ] `.\.venv\Scripts\ruff.exe check src tests scripts` sem erros
- [ ] `.\.venv\Scripts\mypy.exe src` sem erros
- [ ] `.\.venv\Scripts\pytest.exe -v` 100% verde
- [ ] Zero novas dependências de runtime sem aprovação prévia
- [ ] Paridade `PT-BR` / `EN-US` preservada (quando houver mudança em UI ou docs)
- [ ] Sem macros pessoais, logs, `config.json` ou segredos no diff
- [ ] Screenshots ou evidências anexadas (se houver mudança visual)

## Notas adicionais / Additional Notes

Explique riscos, testes manuais executados ou pontos de atenção para revisão.
