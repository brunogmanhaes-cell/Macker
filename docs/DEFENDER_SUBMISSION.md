# Submissão de Falso Positivo — Microsoft Defender (`4.5`)

Guia prático para reportar eventuais alertas falsos positivos do Microsoft Defender / SmartScreen para builds oficiais do **Macker** (executáveis não assinados com certificado pago).

---

## 1. Portal Gratuito da Microsoft

Acesse o portal oficial **Microsoft Security Intelligence**:

- **URL:** https://www.microsoft.com/en-us/wdsi/filesubmission
- Selecione o perfil: **Software developer**
- Categoria: **Incorrectly detected as malware/PUA**
- Faça login com uma conta Microsoft (gratuita) para acompanhar o número do ticket e receber atualização de status.

---

## 2. Ficha Técnica Pré-Preenchida do Projeto

| Campo | Valor |
| :--- | :--- |
| **Produto** | `Macker` |
| **Publicador** | `Macker` |
| **Licença** | `GNU General Public License v3.0 (GPL-3.0)` |
| **Repositório público** | `https://github.com/brunogmanhaes-cell/Macker` |
| **FileDescription** | `Macker — Macro Recorder & Auto Clicker` |
| **OriginalFilename** | `Macker.exe` |
| **InternalName / ProductName** | `Macker` |
| **Translation (`version_info.txt`)** | `041604B0` (Português Brasil / Unicode) |
| **Arquitetura** | Windows 10/11 x64 |
| **Empacotamento** | PyInstaller `--noupx` (`--onedir` no Setup Inno Setup `lzma2/ultra64`; `--onefile` no ZIP Portátil) |
| **APIs utilizadas** | Exclusivamente user-mode documentadas (`SendInput`, `SetWindowsHookExW`, Win32 Named Pipe local com SDDL) |
| **Compactadores / Drivers** | Zero UPX, zero kernel drivers, zero injeção de DLL, zero leitura/escrita em memória de outros processos |

### Descrição sugerida para o formulário (em inglês)

> Macker is an open-source (GPL-3.0) desktop Macro Recorder and Auto Clicker for Windows built with Python, PySide6 (Qt 6), and documented user-mode Win32 APIs (`SendInput`, `SetWindowsHookExW`, and a local Named Pipe for single-instance IPC). Source code and CI build workflows are publicly auditable at `https://github.com/brunogmanhaes-cell/Macker`. Binaries are built cleanly with PyInstaller (`--noupx`) and Inno Setup 6 without packers, kernel drivers, or DLL injection.

---

## 3. Coletar Hashes SHA-256 e Metadados via PowerShell

Execute na raiz do projeto após `.\build_exe.ps1 -ReleaseAll` (ou `.\build_exe.ps1` para `app\Macker.exe`):

```powershell
$targets = @()
$targets += Get-ChildItem -Path "dist\Macker-Setup-v*-win64.exe" -ErrorAction SilentlyContinue
$targets += Get-ChildItem -Path "dist\Macker-Portable-v*-win64.zip" -ErrorAction SilentlyContinue
if (Test-Path "app\Macker.exe") {
    $targets += Get-Item "app\Macker.exe"
}

$targets | ForEach-Object {
    $hash = (Get-FileHash -Path $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    $vi = $_.VersionInfo
    [PSCustomObject]@{
        File           = $_.Name
        SizeBytes      = $_.Length
        FileVersion    = $vi.FileVersion
        ProductVersion = $vi.ProductVersion
        SHA256         = $hash
    }
} | Format-Table -AutoSize
```

---

## 4. Checklist Pós-Submissão

- [ ] Anotar o **Submission ID** retornado pelo portal Microsoft Security Intelligence.
- [ ] Aguardar a análise (normalmente entre 24 h e 72 h úteis).
- [ ] Quando o status mudar para *No malware detected*, atualizar as definições locais no Windows:
  ```powershell
  & "$env:ProgramFiles\Windows Defender\MpCmdRun.exe" -SignatureUpdate
  ```
- [ ] Confirmar que `Macker-Setup-v*-win64.exe` e `Macker.exe` não disparam mais alerta local.
- [ ] Registrar o resultado (data e versão) nas notas da Release no GitHub, se aplicável.
