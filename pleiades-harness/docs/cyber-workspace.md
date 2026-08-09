# Pleiades-Harness — Especificação do Workspace Cyber Investigation

**Status:** Proposta funcional e técnica  
**Versão:** 1.0  
**Workspace:** Cyber Investigation  
**Objetivo:** fornecer um ambiente agêntico integrado para investigação avançada de crimes de alta tecnologia, análise forense digital, análise de malware, inteligência de infraestrutura e investigação de incidentes.

> **Protótipo v0.1:** uma composição local, read-only e sem alterações no Core está disponível
> em [`examples/workspaces/cyber-investigation`](examples/workspaces/cyber-investigation/README.md).
> Ela implementa assistente, skills, ferramentas determinísticas e template de caso usando
> somente os formatos já aceitos pelo Harness.

---

# 1. Objetivo

O Workspace Cyber deve transformar o Pleiades-Harness em um:

> Cyber Investigation Workbench agêntico

O investigador formula perguntas investigativas.

O agente:

1. identifica o procedimento apropriado;
2. seleciona Skills;
3. seleciona Tools determinísticas;
4. executa ferramentas;
5. correlaciona resultados;
6. produz achados;
7. mantém proveniência;
8. diferencia observações, inferências e hipóteses;
9. relaciona conclusões aos artefatos que as sustentam.

O objetivo não é substituir ferramentas especializadas.

O Pleiades atua como:

```text
ORCHESTRATOR
+
ANALYST
+
CORRELATION LAYER
+
PROVENANCE LAYER
```

---

# 2. Estrutura do Workspace

```text
Cyber Investigation
│
├── Packs
│   ├── Cyber Core
│   ├── Cyber Intelligence
│   ├── Network Forensics
│   ├── Malware Analysis
│   ├── Reverse Engineering
│   ├── Memory Forensics
│   ├── Timeline Forensics
│   ├── Mobile Forensics
│   ├── Detection & Hunting
│   ├── Malware Sandbox
│   └── Active Recon
│
├── Assistant
│   └── Cyber Investigator
│
├── Skills
├── Tools
├── Knowledge
├── Projects
├── Evidence
├── Findings
├── Timelines
├── IOCs
├── Reports
├── Secrets
├── Policies
└── Audit
```

---

# 3. Meta-Pack

Criar:

```text
Pleiades Cyber
```

como Meta-Pack.

Manifesto conceitual:

```yaml
id: org.pleiades.cyber
name: Pleiades Cyber
version: 0.1.0

dependencies:

  required:
    - cyber-core
    - cyber-intelligence
    - cyber-network
    - cyber-malware
    - cyber-memory
    - cyber-detection

  optional:
    - cyber-reverse
    - cyber-timeline-advanced
    - cyber-mobile
    - cyber-sandbox
    - cyber-active
```

Isso evita um Pack monolítico.

---

# 4. Pack: Cyber Core

## Objetivo

Fornecer operações determinísticas básicas de manipulação e análise de dados.

## Componentes

```text
CyberChef
Hash utilities
Encoding utilities
IOC extraction
File identification
Entropy
Hexdump
Defang/refang
Certificate parsing
JWT parsing
```

## Integração principal

CyberChef Node API.

Tool genérica:

```text
cyberchef.bake
```

Interface:

```json
{
  "input": "...",
  "recipe": [],
  "output_format": "text"
}
```

Tools simplificadas:

```text
cyber.decode_base64
cyber.encode_base64
cyber.from_hex
cyber.to_hex
cyber.xor
cyber.hash
cyber.entropy
cyber.hexdump
cyber.parse_certificate
cyber.parse_jwt
cyber.defang
cyber.refang
cyber.extract_iocs
```

O modelo deve preferir essas Tools a tentar executar mentalmente transformações determinísticas.

---

# 5. Pack: Cyber Intelligence

## Componentes

```text
Shodan
VirusTotal
urlscan.io
MISP
DNS
RDAP
```

---

## Shodan

Tools:

```text
intel.shodan.host
intel.shodan.search
intel.shodan.exploits
intel.shodan.alerts
```

Operações ativas provenientes da API devem possuir classificação de risco própria.

---

## VirusTotal

Tools:

```text
intel.virustotal.hash
intel.virustotal.file
intel.virustotal.ip
intel.virustotal.domain
intel.virustotal.url
intel.virustotal.relationships
intel.virustotal.upload
```

`upload` possui política distinta de `lookup`.

---

## urlscan

Tools:

```text
intel.urlscan.search
intel.urlscan.result
intel.urlscan.submit
```

`submit` é classificado como `external_submission`.

---

## MISP

Tools:

```text
intel.misp.search
intel.misp.lookup
intel.misp.related
intel.misp.event
```

Futuramente:

```text
intel.misp.create_event
intel.misp.add_attribute
```

devem exigir permissões explícitas de escrita.

---

## DNS/RDAP

Tools:

```text
intel.dns.resolve
intel.dns.reverse
intel.rdap.ip
intel.rdap.domain
intel.rdap.asn
```

---

# 6. Pack: Network Forensics

## Componentes

```text
TShark
Zeek
Suricata
```

---

## TShark

Tools:

```text
network.tshark.summary
network.tshark.filter
network.tshark.fields
network.tshark.streams
network.tshark.protocols
network.tshark.extract
```

Entradas:

```text
PCAP
PCAPNG
```

---

## Zeek

Tool:

```text
network.zeek.analyze
```

Outputs normalizados:

```text
connections
dns
http
tls
ssl
files
smtp
ssh
notices
```

---

## Suricata

Tool:

```text
network.suricata.analyze
```

Output primário:

```text
EVE JSON
```

Normalizar:

```text
alerts
flows
dns
http
tls
files
anomalies
```

---

# 7. Pack: Malware Analysis

## Componentes

```text
YARA-X
YARA compatibility
capa
FLOSS
oletools
```

---

## YARA-X

Engine preferencial.

Tools:

```text
malware.yarax.scan
malware.yarax.validate_rule
malware.yarax.compile
```

---

## YARA clássico

Disponibilizado quando necessário para:

```text
legacy rules
compatibility validation
behavior comparison
```

Tool:

```text
malware.yara.scan
```

---

## capa

Tool:

```text
malware.capa.analyze
```

Output normalizado:

```text
capabilities
namespace
ATT&CK mappings
references
```

---

## FLOSS

Tool:

```text
malware.floss.extract
```

Categorias:

```text
static strings
stack strings
decoded strings
language-specific strings
```

---

## oletools

Tools:

```text
document.office.analyze
document.office.macros
document.office.embedded
document.office.dde
```

---

# 8. Pack: Reverse Engineering

## Componentes

```text
Ghidra
Binwalk
```

---

## Ghidra

Integração preferencial:

```text
headless
scripts
structured output
```

Tools:

```text
reverse.ghidra.analyze
reverse.ghidra.functions
reverse.ghidra.imports
reverse.ghidra.exports
reverse.ghidra.strings
reverse.ghidra.decompile
reverse.ghidra.references
```

Não disponibilizar arbitrariamente a decompilação completa ao modelo quando bastarem funções específicas.

---

## Binwalk

Tools:

```text
firmware.binwalk.scan
firmware.binwalk.extract
firmware.binwalk.entropy
```

---

# 9. Pack: Memory Forensics

## Componente

```text
Volatility 3
```

Tool genérica:

```text
memory.volatility.run
```

Tools facilitadoras:

```text
memory.processes
memory.network
memory.modules
memory.handles
memory.cmdline
memory.suspicious
```

O agente continua podendo selecionar plugins específicos quando necessário.

---

# 10. Pack: Timeline Forensics

## Componentes

```text
Plaso
Timesketch
```

---

## Plaso

Tools:

```text
timeline.plaso.build
timeline.plaso.export
timeline.plaso.filter
```

---

## Timesketch

Preferencialmente serviço independente.

Tools:

```text
timeline.timesketch.import
timeline.timesketch.search
timeline.timesketch.events
timeline.timesketch.annotate
```

Writes exigem permissão específica.

---

# 11. Pack: Mobile Forensics

## Componentes

```text
ALEAPP
iLEAPP
```

Tools:

```text
mobile.android.aleapp
mobile.ios.ileapp
```

Saída deve ser normalizada para:

```text
artifacts
timeline
locations
accounts
applications
communications
device information
```

quando o parser correspondente produzir essas categorias.

---

# 12. Pack: Detection & Hunting

## Componentes

```text
Sigma
pySigma
MITRE ATT&CK STIX
```

---

## Sigma

Tools:

```text
detection.sigma.search
detection.sigma.validate
detection.sigma.generate
detection.sigma.convert
```

---

## MITRE ATT&CK

Dataset local versionado.

Tools:

```text
attack.technique
attack.software
attack.group
attack.relationships
attack.map_findings
```

---

# 13. Pack: Malware Sandbox

## Componente

```text
CAPE Sandbox
```

CAPE não deve executar dentro do processo/container principal do Harness.

Arquitetura:

```text
PLEIADES
    ↓
CAPE CONNECTOR
    ↓
CAPE SERVER
    ↓
ISOLATED ANALYSIS ENVIRONMENT
```

Tools:

```text
sandbox.cape.submit
sandbox.cape.status
sandbox.cape.report
sandbox.cape.artifacts
```

---

# 14. Pack: Active Recon

## Componentes

```text
Nmap
Amass
```

Este Pack deve vir:

```text
installed: optional
enabled: false
```

---

## Nmap

Tools de alto nível:

```text
active.nmap.host_discovery
active.nmap.services
active.nmap.scan_profile
```

Evitar exposição irrestrita de parâmetros CLI diretamente ao agente.

---

## Amass

Tools:

```text
active.amass.passive
active.amass.enumerate
active.amass.assets
```

Operações ativas devem possuir classificação diferente das operações passivas.

---

# 15. Permission Model do Cyber Workspace

Definir classes de ação:

```text
L0 LOCAL_READ
L1 LOCAL_ANALYSIS
L2 PASSIVE_EXTERNAL
L3 EXTERNAL_SUBMISSION
L4 SANDBOX_EXECUTION
L5 ACTIVE_NETWORK
```

Configuração inicial recomendada:

| Classe | Default |
|---|---|
| LOCAL_READ | Allow |
| LOCAL_ANALYSIS | Allow |
| PASSIVE_EXTERNAL | Allow |
| EXTERNAL_SUBMISSION | Confirm |
| SANDBOX_EXECUTION | Confirm |
| ACTIVE_NETWORK | Confirm + Target Allowlist |

Operações de exploração ofensiva não fazem parte do Pack padrão.

---

# 16. Target Allowlist

Operações `ACTIVE_NETWORK` exigem que o alvo esteja previamente autorizado.

Projeto:

```yaml
network_scope:

  allowed:
    - 192.0.2.0/24
    - example.gov.br

  denied:
    - "*"
```

Uma Tool ativa deve receber do Harness um token de autorização derivado desse scope.

Não deve confiar apenas em instruções fornecidas pelo modelo.

---

# 17. External Submission

Submissões externas precisam ser diferenciadas de consultas.

Exemplo:

```text
VirusTotal hash lookup
    PASSIVE_EXTERNAL

VirusTotal file upload
    EXTERNAL_SUBMISSION
```

Antes de submissão:

```text
SERVICE
DATA TYPE
FILE NAME
HASH
SIZE
CLASSIFICATION
DESTINATION
```

devem ser apresentados na aprovação.

---

# 18. Assistant: Cyber Investigator

Criar assistente especializado:

```text
Cyber Investigator
```

Princípios de atuação:

1. Evidência antes de inferência.
2. Preferir Tools determinísticas para operações determinísticas.
3. Nunca modificar evidência original.
4. Separar:
   - observação;
   - inferência;
   - hipótese.
5. Associar cada achado à evidência correspondente.
6. Registrar execução das ferramentas utilizadas.
7. Evitar conclusão baseada exclusivamente na interpretação do LLM quando existir ferramenta técnica apropriada.
8. Respeitar permission gates.
9. Informar limitações da análise.
10. Preservar reprodutibilidade.

---

# 19. Skills principais

## 19.1 investigate-ip

Entrada:

```text
IP
```

Pipeline potencial:

```text
IP
 ↓
RDAP / ASN
 ↓
Reverse DNS
 ↓
Shodan
 ↓
VirusTotal
 ↓
MISP
 ↓
related infrastructure
 ↓
correlation
```

Outputs:

```text
IOC
Infrastructure
Findings
Relationships
Sources
```

---

# 20. investigate-domain

```text
Domain
 ↓
DNS
 ↓
RDAP
 ↓
IP addresses
 ↓
certificates
 ↓
Shodan
 ↓
VirusTotal
 ↓
urlscan
 ↓
MISP
 ↓
infrastructure graph
```

---

# 21. investigate-url

```text
URL
 ↓
parse
 ↓
defang
 ↓
domain/IP
 ↓
VirusTotal
 ↓
urlscan search
 ↓
MISP
 ↓
related infrastructure
```

Submissão de novo scan permanece separada e sujeita a aprovação.

---

# 22. investigate-hash

```text
HASH
 ↓
identify hash type
 ↓
VirusTotal
 ↓
MISP
 ↓
local evidence inventory
 ↓
related malware/intelligence
```

---

# 23. analyze-phishing

Pipeline potencial:

```text
Email
 ↓
MIME/header parsing
 ↓
sender infrastructure
 ↓
URLs
 ↓
attachments
 ↓
CyberChef
 ↓
oletools
 ↓
YARA-X
 ↓
capa/FLOSS when executable
 ↓
external enrichment
 ↓
ATT&CK mapping
```

Outputs:

```text
headers
IOCs
attachments
infrastructure
findings
timeline
ATT&CK
```

---

# 24. triage-file

Primeira Skill aplicada a artefatos desconhecidos.

```text
FILE
 ↓
SHA-256
 ↓
type identification
 ↓
metadata
 ↓
entropy
 ↓
strings
 ↓
format-specific dispatch
```

Pode encaminhar para:

```text
triage-malware
triage-document
analyze-firmware
```

---

# 25. triage-malware

```text
Binary
 ↓
hash
 ↓
file metadata
 ↓
YARA-X
 ↓
capa
 ↓
FLOSS
 ↓
IOC extraction
 ↓
VT / MISP
 ↓
ATT&CK mapping
 ↓
findings
```

Opcional:

```text
CAPE
Ghidra
```

somente quando necessário.

---

# 26. triage-document

```text
Document
 ↓
metadata
 ↓
oletools
 ↓
embedded objects
 ↓
macros
 ↓
URLs / domains / IPs
 ↓
YARA-X
 ↓
external enrichment
```

---

# 27. triage-pcap

Skill prioritária.

```text
PCAP
 ↓
SHA-256
 ↓
TShark
 ↓
Zeek
 ↓
Suricata
 ↓
normalize
 ↓
extract IOCs
 ↓
Shodan / VT / MISP / RDAP
 ↓
timeline
 ↓
findings
```

O agente pode decidir não executar todos os componentes quando redundantes.

---

# 28. analyze-memory

```text
Memory image
 ↓
Volatility
 ↓
system information
 ↓
processes
 ↓
command lines
 ↓
network connections
 ↓
modules
 ↓
suspicious artifacts
 ↓
IOC enrichment
 ↓
timeline/findings
```

---

# 29. build-forensic-timeline

```text
Evidence
 ↓
Plaso
 ↓
normalized timeline
 ↓
optional Timesketch
 ↓
event clustering
 ↓
investigative analysis
```

Perguntas naturais passam a ser possíveis:

```text
"O que aconteceu entre 02:10 e 02:30?"

"Quando esse executável surgiu pela primeira vez?"

"Correlacione download, execução, conexão externa e persistência."
```

---

# 30. analyze-mobile-extraction

```text
Extraction
 ↓
identify platform
 ↓
ALEAPP / iLEAPP
 ↓
normalize artifacts
 ↓
timeline
 ↓
IOC extraction
 ↓
findings
```

---

# 31. reverse-engineer-binary

```text
Binary
 ↓
capa
 ↓
FLOSS
 ↓
Ghidra
 ↓
function prioritization
 ↓
targeted decompilation
 ↓
findings
```

A Skill deve privilegiar análise orientada por perguntas em vez de despejar todo o código decompilado no contexto.

---

# 32. analyze-firmware

```text
Firmware
 ↓
Binwalk
 ↓
embedded filesystems
 ↓
file extraction
 ↓
entropy
 ↓
interesting binaries/configuration
 ↓
optional Ghidra/YARA-X
```

---

# 33. hunt-iocs

Entrada:

```text
IOC list
```

Correlacionar:

```text
local evidence
MISP
VirusTotal
Shodan
urlscan
PCAP-derived data
timeline
```

---

# 34. map-mitre-attack

Entrada:

```text
Findings
```

Saída:

```text
Technique
Sub-technique
Evidence
Confidence
Rationale
```

Nunca produzir mapeamento ATT&CK sem indicar o achado que o sustenta.

---

# 35. correlate-infrastructure

Entrada:

```text
domains
IPs
certificates
URLs
hashes
```

Construir grafo lógico:

```text
DOMAIN
   ↓ resolves
IP
   ↓ hosts
SERVICE

DOMAIN
   ↓ certificate
CERTIFICATE
   ↓ reused_by
OTHER DOMAINS

HASH
   ↓ communicates_with
DOMAIN/IP
```

Outputs adequados a visualização em grafo.

---

# 36. generate-cyber-report

Produzir relatório baseado exclusivamente em Findings selecionados.

Estrutura sugerida:

```text
Executive Summary
Scope
Evidence
Methodology
Findings
Timeline
IOCs
Infrastructure
ATT&CK Mapping
Limitations
Tool Execution Appendix
```

Cada Finding deve carregar referências a evidências e Tool Runs.

---

# 37. Modelo de dados normalizado

Integração agêntica depende de normalização.

Não basta entregar stdout das ferramentas ao LLM.

Criar schemas comuns.

---

## 37.1 IOC

```json
{
  "type": "ipv4",
  "value": "192.0.2.10",
  "first_seen": null,
  "last_seen": null,
  "sources": [],
  "confidence": 0.0
}
```

Tipos:

```text
ipv4
ipv6
domain
url
email
md5
sha1
sha256
certificate
asn
mutex
registry
filename
```

---

## 37.2 Finding

```json
{
  "id": "...",
  "title": "...",
  "category": "...",
  "severity": "...",
  "confidence": 0.0,
  "observation": "...",
  "inference": "...",
  "evidence_refs": [],
  "tool_runs": [],
  "iocs": [],
  "attack_techniques": []
}
```

---

## 37.3 EvidenceRef

```json
{
  "workspace_id": "...",
  "project_id": "...",
  "evidence_id": "...",
  "sha256": "...",
  "path": "...",
  "offset": null
}
```

---

## 37.4 TimelineEvent

```json
{
  "timestamp": "...",
  "timestamp_type": "...",
  "source": "...",
  "event_type": "...",
  "description": "...",
  "evidence_refs": []
}
```

---

## 37.5 ToolRun

```json
{
  "id": "...",
  "workspace_id": "...",
  "project_id": "...",

  "pack_id": "...",
  "pack_version": "...",

  "tool_id": "...",
  "tool_version": "...",

  "arguments": {},
  "input_hashes": [],
  "output_hashes": [],

  "network_access": [],
  "external_services": [],

  "started_at": "...",
  "finished_at": "...",

  "status": "success"
}
```

---

# 38. Evidência e artefatos derivados

Separar explicitamente:

```text
ORIGINAL EVIDENCE
        │
        └── READ ONLY
              ↓
        TOOL EXECUTION
              ↓
        DERIVED ARTIFACT
```

Diretórios lógicos de Project:

```text
evidence/
derived/
reports/
notes/
exports/
```

Arquivos originais não devem ser modificados por Tools.

---

# 39. Hashing

No ingresso de evidência:

```text
SHA-256
size
filename
timestamp
```

Antes da execução:

```text
verify SHA-256
```

Outputs relevantes recebem novo SHA-256.

---

# 40. Tool isolation

Cada execução recebe diretório temporário próprio:

```text
runtime/
  tool-run-UUID/
```

A Tool acessa somente:

```text
declared inputs
working directory
declared outputs
```

quando tecnicamente possível.

---

# 41. Proveniência

Todo Finding deve ser rastreável até:

```text
Finding
 ↓
Tool output
 ↓
Tool run
 ↓
Tool version
 ↓
Pack version
 ↓
Input evidence
 ↓
SHA-256
```

---

# 42. Knowledge do Workspace

Base inicial:

```text
MITRE ATT&CK STIX
Sigma rules
Cyber Pack documentation
Tool documentation
Local investigative playbooks
Internal procedures
```

Conteúdo externo deve possuir:

```text
source
version
updated_at
checksum
```

---

# 43. Secrets

Exemplo:

```text
SHODAN_API_KEY
VIRUSTOTAL_API_KEY
URLSCAN_API_KEY
MISP_API_KEY
TIMESKETCH_TOKEN
CAPE_API_TOKEN
```

UI:

```text
Cyber Investigation
  └── Secrets
      ├── Shodan        Configured
      ├── VirusTotal    Configured
      ├── urlscan       Missing
      └── MISP          Configured
```

---

# 44. Cyber Project Template

Criar template:

```text
Cyber Case
```

Metadata opcional:

```yaml
case_reference: ""
title: ""
description: ""
timezone: America/Sao_Paulo
classification: ""
network_scope: []
```

Estrutura:

```text
Evidence
Findings
IOCs
Infrastructure
Timeline
ATT&CK
Tool Runs
Reports
Conversations
```

---

# 45. UI específica

Home do Workspace:

```text
CYBER INVESTIGATION

Current Project
Operação Alfa

Quick actions
[Investigate IOC]
[Analyze File]
[Analyze PCAP]
[Analyze Memory]
[Build Timeline]

Evidence        12
Findings        27
IOCs            84
Tool Runs       53
```

---

# 46. Evidence View

```text
sample.exe

SHA-256
Type
Size
Added
Source

Analysis
✓ YARA-X
✓ capa
✓ FLOSS
○ Ghidra
○ CAPE

Findings
...
```

---

# 47. IOC View

```text
192.0.2.10

Sources
Local PCAP
Shodan
VirusTotal
MISP

Relationships
Domains
Certificates
Files
Connections

Timeline
...
```

---

# 48. Tool Run View

Mostrar:

```text
Tool
Version
Pack
Timestamp
Inputs
Parameters
Network access
Outputs
Hashes
Execution log
```

---

# 49. Approval View

Exemplo:

```text
External Submission

Service:
VirusTotal

File:
sample.exe

SHA-256:
...

Size:
284 KB

Action:
Upload file to external service

[Cancel] [Approve]
```

---

# 50. Capability Resolution

Exemplo:

```text
User:
"Veja se este executável contém comportamento de persistência."

Cyber Workspace
        ↓
Capability Resolver
        ↓

Skills:
triage-malware

Tools:
capa
YARA-X
FLOSS

Knowledge:
MITRE ATT&CK
```

Não carregar:

```text
TShark
Volatility
ALEAPP
Nmap
...
```

sem necessidade.

---

# 51. Instalação recomendada — v0.1

Primeiro release:

```text
CyberChef

Shodan
VirusTotal
urlscan
DNS/RDAP
MISP

TShark
Zeek

YARA-X
YARA compatibility
capa
FLOSS
oletools

Volatility 3
Plaso

Sigma
MITRE ATT&CK
```

Skills:

```text
investigate-ip
investigate-domain
investigate-url
investigate-hash

analyze-phishing

triage-file
triage-malware
triage-document
triage-pcap

analyze-memory
build-forensic-timeline

hunt-iocs
map-mitre-attack
correlate-infrastructure

generate-cyber-report
```

---

# 52. Segunda etapa

Adicionar:

```text
Suricata
Timesketch
Ghidra
Binwalk
ALEAPP
iLEAPP
CAPE
Nmap
Amass
```

Skills adicionais:

```text
reverse-engineer-binary
analyze-firmware
analyze-mobile-extraction
```

---

# 53. Terceira etapa

Evoluções:

```text
Infrastructure graph
Visual forensic timeline
IOC notebook
Automated case reports
Custom institutional YARA-X rules
Custom Sigma rules
Institutional MISP integration
Internal CTI feeds
Collaborative projects
Pack Gallery
Signed institutional Packs
```

---

# 54. Critérios de aceitação — Cyber v0.1

## CY-01

CyberChef pode ser usado por Skills sem interação com o site externo.

## CY-02

Um PCAP pode gerar automaticamente:

```text
protocol summary
connections
domains
IPs
files
IOCs
findings
```

## CY-03

Um executável pode ser analisado por:

```text
YARA-X
capa
FLOSS
```

com resultados normalizados.

## CY-04

Uma imagem de memória pode ser processada por Volatility.

## CY-05

Um documento Office pode ser analisado pelo pipeline documental.

## CY-06

IP, domínio, URL e hash possuem workflows de investigação.

## CY-07

Resultados externos mantêm identificação da fonte.

## CY-08

Uploads externos exigem aprovação.

## CY-09

Operações ativas exigem aprovação e allowlist.

## CY-10

Toda Tool Run registra versão, argumentos, inputs e outputs.

## CY-11

Toda evidência original permanece imutável.

## CY-12

Todo Finding referencia evidências ou resultados de Tool.

## CY-13

O relatório final pode ser reconstruído a partir dos Findings.

## CY-14

Ao trocar do Workspace Cyber para outro Workspace, suas Tools, Projects, Conversations e memória deixam de estar acessíveis ao agente.

---

# 55. Resultado esperado

O fluxo deixa de ser:

```text
Investigador
  ↓
escolhe ferramenta
  ↓
executa comando
  ↓
interpreta resultado
  ↓
abre outra ferramenta
  ↓
repete investigação
```

e passa a ser:

```text
Investigador
       ↓
Pergunta investigativa
       ↓
Pleiades Cyber
       ↓
Skill
       ↓
Capability Resolver
       ↓
Deterministic Tools
       ↓
Normalized Evidence
       ↓
Correlation
       ↓
Findings
       ↓
Provenance
       ↓
Relatório
```

O diferencial do Pleiades Cyber não é possuir CyberChef, Shodan, TShark, YARA-X ou Volatility.

O diferencial é **transformar ferramentas especializadas em capacidades agênticas compostas, governadas, reprodutíveis e orientadas a evidências**.
