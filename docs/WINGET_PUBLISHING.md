# Publicação Gratuita do Macker no WinGet (`microsoft/winget-pkgs`)

Este guia descreve o processo completo e 100% gratuito para gerar, validar,
testar localmente e publicar o pacote oficial **`Macker.Macker`** no repositório
da comunidade [microsoft/winget-pkgs](https://github.com/microsoft/winget-pkgs)
usando os manifests no esquema WinGet **`1.6.0`**.

---

## Pré-requisitos

- **Windows 10/11** com o cliente oficial `winget` (`App Installer`) instalado.
- **Conta GitHub** (gratuita) para publicar a Release e enviar o Pull Request.
- Release publicada no GitHub (`https://github.com/brunogmanhaes-cell/Macker/releases`)
  contendo `Macker-Setup-v<versão>-win64.exe` e `Macker-Setup-v<versão>-win64.exe.sha256`
  gerados por `.\build_exe.ps1 -ReleaseAll` (ou pelo workflow `.github/workflows/release.yml`).
- Python 3.11+ (`.venv` local — o gerador não requer `PyYAML` nem pacotes externos).

> **Observação sobre metadados:** os manifests gerados mantêm sincronia estrita
> com [installer/macker.iss](../installer/macker.iss) (`AppId` →
> `ProductCode: '{8F4C2A9E-7B31-4E6D-A512-9C7D1E4F8301}}_is1'`,
> `InstallerType: inno`, escopos `user` `/CURRENTUSER` e `machine` `/ALLUSERS`)
> e com [LICENSE](../LICENSE) (`GPL-3.0`).

---

## Passo 1 — Publicar a Release no GitHub

1. Garanta que o instalador e seu sidecar `.sha256` foram gerados sem erros:
   - `dist\Macker-Setup-v3.4.0-win64.exe`
   - `dist\Macker-Setup-v3.4.0-win64.exe.sha256`
2. Crie/publique a tag e Release **`v3.4.0`** em
   `https://github.com/brunogmanhaes-cell/Macker/releases/tag/v3.4.0`
   anexando exatamente o arquivo `Macker-Setup-v3.4.0-win64.exe` (e os sidecars `.sha256`).
3. Confirme que a URL pública responde com HTTP `200` (ou redirecionamento para o CDN do GitHub):
   ```text
   https://github.com/brunogmanhaes-cell/Macker/releases/download/v3.4.0/Macker-Setup-v3.4.0-win64.exe
   ```

> Os validadores automatizados do `microsoft/winget-pkgs` baixam o executável
> diretamente dessa URL e comparam o hash SHA-256. **Nunca altere o asset após
> enviar o PR.**

---

## Passo 2 — Gerar os Manifests WinGet `1.6.0`

Execute o gerador stdlib informando o arquivo `.sha256` real gerado pelo
`build_exe.ps1`:

```powershell
.\.venv\Scripts\python.exe scripts\generate_winget_manifests.py `
  --version 3.4.0 `
  --sha256-file dist\Macker-Setup-v3.4.0-win64.exe.sha256 `
  --validate
```

*(Opcional)* Também é possível passar o hash diretamente via `--sha256 <64hex>`
ou personalizar o diretório de saída com `--output-dir <caminho>`.

Os 4 arquivos serão gravados em **UTF-8 sem BOM**, quebras de linha **LF (`\n`)**
e sem tabulações (`\t`) sob:

```text
dist\winget\manifests\m\Macker\Macker\3.4.0\
├── Macker.Macker.yaml
├── Macker.Macker.installer.yaml
├── Macker.Macker.locale.en-US.yaml
└── Macker.Macker.locale.pt-BR.yaml
```

A flag `--validate` executa automaticamente a validação offline de:
- Presença dos 4 arquivos e headers `$schema` `1.6.0`;
- Codificação UTF-8 sem BOM, LF puro e ausência de `\t`;
- Consistência de `PackageIdentifier`, `PackageVersion`, `ManifestType` e `ManifestVersion`;
- Formato `^[0-9A-F]{64}$` do `InstallerSha256`;
- URL HTTPS coerente com `Macker-Setup-v<ver>-win64.exe`;
- `InstallerType: inno`, `ProductCode`, switches silenciosos (`/VERYSILENT`, `/SILENT`),
  escopos `user` (`/CURRENTUSER`) e `machine` (`/ALLUSERS`);
- `License: GPL-3.0`, `LicenseUrl`, `ReleaseNotesUrl`, `ShortDescription` e `Description`
  nos locales `en-US` (`defaultLocale`) e `pt-BR` (`locale`).

---

## Passo 3 — Validar com a CLI Oficial `winget`

Execute a validação oficial de esquema e sintaxe da Microsoft:

```powershell
winget validate --manifest dist\winget\manifests\m\Macker\Macker\3.4.0
```

Resultado esperado: `Manifest validation succeeded.` (sem erros).

---

## Passo 4 — Testar Instalação e Desinstalação Localmente

Habilite temporariamente manifests locais no `winget` (requer PowerShell como Administrador):

```powershell
winget settings --enable LocalManifestFiles
```

Teste a instalação silenciosa por usuário (`user`) e a desinstalação limpa:

```powershell
# Instalação silenciosa por usuário (/CURRENTUSER)
winget install --manifest dist\winget\manifests\m\Macker\Macker\3.4.0 --scope user

# Confirme que o pacote aparece corretamente com o ProductCode do Inno Setup
winget list --id Macker.Macker

# Teste a desinstalação limpa
winget uninstall --id Macker.Macker
```

Se desejar validar também o escopo de máquina (`machine` / `/ALLUSERS`), execute
em um terminal elevado:

```powershell
winget install --manifest dist\winget\manifests\m\Macker\Macker\3.4.0 --scope machine
winget uninstall --id Macker.Macker
```

Ao concluir os testes locais, opcionalmente desabilite `LocalManifestFiles`:

```powershell
winget settings --disable LocalManifestFiles
```

---

## Passo 5 — Submeter Pull Request Gratuito ao `microsoft/winget-pkgs`

Você pode enviar o PR manualmente pelo GitHub ou usando a ferramenta gratuita
`wingetcreate` (`winget install Microsoft.WingetCreate`).

### Opção A — Via Fork e Pull Request Manual

1. Faça fork do repositório [microsoft/winget-pkgs](https://github.com/microsoft/winget-pkgs).
2. Crie uma branch a partir da `master` atualizada, por exemplo:
   ```powershell
   git checkout -b macker-3.4.0
   ```
3. Copie a pasta gerada para o caminho exato dentro do fork:
   ```text
   manifests/m/Macker/Macker/3.4.0/
   ├── Macker.Macker.yaml
   ├── Macker.Macker.installer.yaml
   ├── Macker.Macker.locale.en-US.yaml
   └── Macker.Macker.locale.pt-BR.yaml
   ```
4. Faça commit e push para o seu fork:
   ```powershell
   git add manifests/m/Macker/Macker/3.4.0
   git commit -m "New version: Macker.Macker version 3.4.0"
   git push origin macker-3.4.0
   ```
5. Abra um Pull Request contra `microsoft/winget-pkgs:master`:
   - Primeira submissão: título **`New package: Macker.Macker version 3.4.0`**
   - Atualizações futuras: título **`New version: Macker.Macker version <versão>`**
6. Aguarde os checks automáticos da Microsoft (`winget-pkgs` bot: schema, hash,
   URL, instalação em sandbox Windows). Após aprovação e merge, os usuários
   poderão instalar gratuitamente com:
   ```powershell
   winget install Macker.Macker
   ```

### Opção B — Via `wingetcreate` (Opcional)

```powershell
winget install Microsoft.WingetCreate
wingetcreate submit --token <seu-github-pat-public_repo> dist\winget\manifests\m\Macker\Macker\3.4.0
```

---

## Atualização em Releases Futuras

Para cada nova versão publicada (ex.: `3.4.1`, `3.5.0`):

1. Publique a Release no GitHub com o novo `Macker-Setup-v<ver>-win64.exe` e `.sha256`.
2. Gere e valide os novos manifests com `scripts\generate_winget_manifests.py --version <ver> --sha256-file ... --validate`.
3. Rode `winget validate --manifest ...` e teste instalação local.
4. Envie um novo PR adicionando `manifests/m/Macker/Macker/<ver>/` (sem apagar versões anteriores).

> **Dica de segurança:** mantenha o `AppId` em `installer/macker.iss` inalterado
> entre versões para que o `ProductCode` (`..._is1`) continue permitindo
> upgrades limpos pelo `winget upgrade Macker.Macker`.
