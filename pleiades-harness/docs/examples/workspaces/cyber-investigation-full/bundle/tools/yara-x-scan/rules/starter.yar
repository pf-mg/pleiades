rule Pleiades_Suspicious_PowerShell_Download {
  meta:
    description = "PowerShell com primitivas de download/execução; triagem, não veredito"
    confidence = "low"
  strings:
    $ps = "powershell" ascii wide nocase
    $a = "DownloadString" ascii wide nocase
    $b = "Invoke-Expression" ascii wide nocase
    $c = "IEX(" ascii wide nocase
  condition:
    $ps and 1 of ($a, $b, $c)
}

rule Pleiades_PE_With_High_Risk_API_Names {
  meta:
    description = "PE com combinação de APIs frequentemente vista em injeção"
    confidence = "low"
  strings:
    $mz = { 4D 5A }
    $alloc = "VirtualAlloc" ascii
    $write = "WriteProcessMemory" ascii
    $thread = "CreateRemoteThread" ascii
  condition:
    $mz at 0 and 2 of ($alloc, $write, $thread)
}
