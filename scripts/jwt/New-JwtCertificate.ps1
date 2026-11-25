<#
.SYNOPSIS
  Generates the RSA key pair and self-signed X.509 certificate for the JWT Bearer flow
  used by the CPQ->RCA migration integration user (DECISIONS D-26).

.DESCRIPTION
  - Private key: PKCS#1 PEM ("BEGIN RSA PRIVATE KEY"). Works with sf CLI (--jwt-key-file) and PyJWT.
  - Certificate: PEM, uploaded to the External Client App "Migration_Integration".
  - Default output: %USERPROFILE%\.cpq2rca\jwt\  (OUTSIDE the repo; never commit the key).
  - Will not overwrite an existing key; delete it explicitly to rotate.
  - Needs only Windows PowerShell 5.1 + .NET Framework 4.7.2+ (no openssl or Python).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\jwt\New-JwtCertificate.ps1
#>
[CmdletBinding()]
param(
    [string]$OutDir = (Join-Path $env:USERPROFILE '.cpq2rca\jwt'),
    [string]$BaseName = 'migration_integration',
    [string]$Subject = 'CN=cpq2rca-migration-integration',
    [int]$ValidYears = 2
)
$ErrorActionPreference = 'Stop'

$keyPath = Join-Path $OutDir "$BaseName.key"
$crtPath = Join-Path $OutDir "$BaseName.crt"
if (Test-Path $keyPath) { throw "Key already exists: $keyPath. Delete it explicitly to rotate the certificate." }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

function Remove-LeadingZeroBytes([byte[]]$bytes) {
    $i = 0
    while ($i -lt $bytes.Length -and $bytes[$i] -eq 0) { $i++ }
    if ($i -ge $bytes.Length) { return ,([byte[]]@()) }
    return ,([byte[]]$bytes[$i..($bytes.Length - 1)])
}
function ConvertTo-DerLength([int]$len) {
    if ($len -lt 0x80) { return ,([byte[]]@([byte]$len)) }
    $bytes = [System.BitConverter]::GetBytes($len); [Array]::Reverse($bytes)
    $bytes = Remove-LeadingZeroBytes $bytes
    return ,([byte[]](@([byte](0x80 -bor $bytes.Length)) + $bytes))
}
function ConvertTo-DerInteger([byte[]]$value) {
    $v = Remove-LeadingZeroBytes $value
    if ($v.Length -eq 0) { $v = [byte[]]@(0) }
    if ($v[0] -band 0x80) { $v = [byte[]](@([byte]0) + $v) }
    return ,([byte[]](@([byte]0x02) + (ConvertTo-DerLength $v.Length) + $v))
}
function ConvertTo-Pem([byte[]]$der, [string]$label) {
    $b64 = [Convert]::ToBase64String($der)
    $lines = for ($i = 0; $i -lt $b64.Length; $i += 64) { $b64.Substring($i, [Math]::Min(64, $b64.Length - $i)) }
    return "-----BEGIN $label-----`n" + ($lines -join "`n") + "`n-----END $label-----`n"
}

$rsa = New-Object System.Security.Cryptography.RSACryptoServiceProvider(2048)
$rsa.PersistKeyInCsp = $false
try {
    $req = New-Object System.Security.Cryptography.X509Certificates.CertificateRequest(
        $Subject, $rsa,
        [System.Security.Cryptography.HashAlgorithmName]::SHA256,
        [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
    $notBefore = [DateTimeOffset]::UtcNow.AddDays(-1)
    $cert = $req.CreateSelfSigned($notBefore, $notBefore.AddYears($ValidYears))

    # PKCS#1 RSAPrivateKey ::= SEQUENCE { version, n, e, d, p, q, dp, dq, qinv }
    $p = $rsa.ExportParameters($true)
    $body = [byte[]]@()
    foreach ($part in @([byte[]]@(0), $p.Modulus, $p.Exponent, $p.D, $p.P, $p.Q, $p.DP, $p.DQ, $p.InverseQ)) { $body += (ConvertTo-DerInteger $part) }
    $der = [byte[]](@([byte]0x30) + (ConvertTo-DerLength $body.Length) + $body)

    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($keyPath, (ConvertTo-Pem $der 'RSA PRIVATE KEY'), $utf8)
    [IO.File]::WriteAllText($crtPath, (ConvertTo-Pem $cert.RawData 'CERTIFICATE'), $utf8)

    # Restrict the key file to the current user.
    & icacls $keyPath /inheritance:r /grant:r "$($env:USERNAME):(R,W)" | Out-Null

    Write-Output "Private key : $keyPath"
    Write-Output "Certificate : $crtPath"
    Write-Output "Subject     : $($cert.Subject)"
    Write-Output "Valid       : $($cert.NotBefore.ToString('u')) -> $($cert.NotAfter.ToString('u'))"
    Write-Output "Thumbprint  : $($cert.Thumbprint)"
} finally {
    $rsa.Dispose()
}
