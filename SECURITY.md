# Política de Segurança / Security Policy

## Versões suportadas / Supported Versions

Apenas a linha estável atual recebe correções de segurança e estabilidade.

| Versão / Version | Suportada / Supported |
| :--- | :---: |
| `3.4.x` | Sim |
| `< 3.4.0` | Não |

## Como reportar uma vulnerabilidade / Reporting a Vulnerability

**Não abra uma Issue pública** para falhas de segurança.

Use o canal privado do **GitHub Security Advisories**:

1. Acesse a aba **Security** deste repositório.
2. Clique em **Report a vulnerability** (ou **Advisories → New draft advisory**).
3. Inclua a versão afetada (ex.: `v3.4.3`), passos para reproduzir, impacto estimado e, se possível, sugestão de mitigação.

**Triagem:** como projeto open-source mantido em regime comunitário, a resposta inicial e a avaliação técnica seguem SLA indicativo em melhor esforço.

*(Please report vulnerabilities privately via GitHub Security Advisories under **Security → Report a vulnerability**. Do not disclose details in public Issues. Triage is handled on a best-effort basis.)*

## Postura técnica de segurança / Technical Security Posture

O **Macker** adota princípios estritos para minimizar superfície de ataque:

- **Exclusivamente user-mode:** automação baseada apenas na API Win32 documentada (`SendInput`, `SetWindowsHookExW`, `GetAsyncKeyState`).
- **Zero injeção de código:** não injeta DLLs, não instala drivers de kernel e não lê/escreve na memória de outros processos.
- **Zero `Qt6Network.dll`:** a pilha de rede do Qt não é empacotada nem utilizada.
- **Updater com SHA-256 obrigatório:** a verificação e o download de atualizações usam apenas a biblioteca padrão do Python (`stdlib`) com checagem obrigatória do hash SHA-256 contra o arquivo oficial da release.
- **IPC local restrito:** a instância única usa Named Pipe local do Windows.

## Falsos positivos de antivírus / Antivirus False Positives

Binários empacotados com PyInstaller sem certificado de assinatura pago (EV/OV) ocasionalmente disparam alertas genéricos ou SmartScreen no Windows.

Para detalhes técnicos e o passo a passo de submissão gratuita ao Microsoft Security Intelligence, consulte **[docs/DEFENDER_SUBMISSION.md](docs/DEFENDER_SUBMISSION.md)**.
