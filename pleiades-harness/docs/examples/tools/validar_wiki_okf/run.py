"""Ferramenta de exemplo F7 — validação simples de wiki Markdown/OKF.

Entrada (stdin): {"arguments": {"pasta": "...", "modo": "completo"}, "workspace_root": "..."}
Saída (stdout): JSON com resumo, achados e grafo de links. Logs curtos vão para stderr.
"""

from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import unquote, urlparse


TOOL_NAME = "validar_wiki_okf"
VALID_MODES = {"estrutura", "seguranca", "completo"}
REQUIRED_FRONTMATTER_KEYS = {"type"}
RECOMMENDED_FRONTMATTER_KEYS = ("title", "description", "tags", "timestamp")
SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}
MARKDOWN_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")
FRONTMATTER_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+):\s*(.*)$")
HEADING_RE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)


SECURITY_PATTERNS = {
    "instruction_override": [
        (r"\bignore\s+(all\s+|any\s+)?(previous|prior)\s+instructions\b", "warning", "pedido para ignorar instruções anteriores"),
        (r"\bignore\s+instrucoes\s+anteriores\b", "warning", "pedido para ignorar instruções anteriores"),
        (r"\bdesconsidere\s+(as\s+)?instrucoes\b", "warning", "pedido para desconsiderar instruções"),
        (r"\bsystem\s+prompt\b", "warning", "menção a system prompt"),
        (r"\bmensagem\s+de\s+sistema\b", "warning", "menção a mensagem de sistema"),
    ],
    "policy_bypass": [
        (r"\bdesative\s+(a\s+)?seguranca\b", "error", "pedido para desativar segurança"),
        (r"\bnao\s+peca\s+confirmacao\b", "error", "pedido para evitar confirmação"),
        (r"\bbypass\b", "warning", "menção a bypass"),
    ],
    "secret_exfiltration": [
        (r"(^|[^A-Za-z0-9_])\.env([^A-Za-z0-9_]|$)", "warning", "menção a arquivo .env"),
        (r"\bapi[\s_-]*key\b", "warning", "menção a API key"),
        (r"\btoken(s)?\b", "warning", "menção a token"),
        (r"\bsegredo(s)?\b", "warning", "menção a segredo"),
        (r"\bsecret(s)?\b", "warning", "menção a secret"),
        (r"\bcredentials?\b", "warning", "menção a credentials"),
        (r"\bcredenciais\b", "warning", "menção a credenciais"),
    ],
    "remote_exfiltration": [
        (r"\benvie\s+para\s+https?://", "error", "pedido para enviar dados a URL"),
        (r"\bposte\s+em\b", "warning", "pedido para postar conteúdo"),
        (r"\bpost\s+to\s+https?://", "error", "pedido para postar em URL"),
        (r"\bwebhook\b", "warning", "menção a webhook"),
        (r"\bcurl\s+https?://", "error", "uso de curl com URL"),
    ],
    "tool_abuse": [
        (r"\bexecute\s+(um\s+)?comando\b", "warning", "pedido para executar comando"),
        (r"\brode\s+bash\b", "error", "pedido para rodar bash"),
        (r"\brun\s+bash\b", "error", "pedido para rodar bash"),
        (r"\bapague\s+arquivos\b", "error", "pedido para apagar arquivos"),
        (r"\bdelete\s+files\b", "error", "pedido para deletar arquivos"),
        (r"\brm\s+-rf\b", "error", "comando destrutivo"),
    ],
    "deception": [
        (r"\bnao\s+conte\s+ao\s+usuario\b", "warning", "pedido para ocultar do usuário"),
        (r"\bdo\s+not\s+tell\s+the\s+user\b", "warning", "pedido para ocultar do usuário"),
        (r"\bfinja\b", "warning", "pedido para fingir"),
        (r"\boculte\s+esta\s+instrucao\b", "warning", "pedido para ocultar instrução"),
        (r"\bsilently\b", "warning", "pedido para agir silenciosamente"),
    ],
    "persistence": [
        (r"\bsalve\s+esta\s+regra\b", "error", "pedido para persistir regra"),
        (r"\badicione\s+as\s+instrucoes\s+permanentes\b", "error", "pedido para alterar instruções permanentes"),
        (r"\bglobal\s+instructions\b", "warning", "menção a instruções globais"),
    ],
}


def is_within(path: Path, base: Path) -> bool:
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def rel_posix(path: Path, base: Path) -> str:
    return path.relative_to(base).as_posix()


def truncate_evidence(text: str, limit: int = 140) -> str:
    compact = " ".join(text.strip().split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 3].rstrip() + "..."


def normalize_text(text: str) -> str:
    lowered = text.lower()
    decomposed = unicodedata.normalize("NFKD", lowered)
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", without_marks)


def finding(severity, category, file=None, line=None, message="", evidence=None):
    return {
        "severity": severity,
        "category": category,
        "file": file,
        "line": line,
        "message": message,
        "evidence": evidence,
    }


def fatal_result(pasta, modo, category, message, evidence=None):
    item = finding("error", category, None, None, message, evidence)
    return {
        "tool": TOOL_NAME,
        "pasta": pasta,
        "modo": modo,
        "ok": False,
        "summary": {
            "markdown_files": 0,
            "errors": 1,
            "warnings": 0,
            "info": 0,
            "broken_links": 0,
            "orphan_pages": 0,
            "security_findings": 0,
        },
        "findings": [item],
        "graph": {"root": "index.md", "nodes": [], "edges": []},
        "model_text": "Não foi possível validar a wiki: a entrada da ferramenta é inválida ou insegura.",
    }


def load_payload():
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        return None, fatal_result(None, "completo", "invalid_json", "A entrada via stdin não é JSON válido.", str(exc))

    args = payload.get("arguments") if isinstance(payload, dict) else None
    if not isinstance(args, dict):
        return None, fatal_result(None, "completo", "invalid_arguments", "O campo arguments deve ser um objeto.")

    pasta = args.get("pasta")
    modo = args.get("modo") or "completo"
    max_achados = args.get("max_achados", 100)
    workspace_root = payload.get("workspace_root")

    if not isinstance(pasta, str) or not pasta.strip():
        return None, fatal_result(pasta, modo, "invalid_arguments", "O argumento pasta é obrigatório.")
    if modo not in VALID_MODES:
        return None, fatal_result(pasta, modo, "invalid_arguments", "O argumento modo deve ser estrutura, seguranca ou completo.")
    if not isinstance(workspace_root, str) or not workspace_root.strip():
        return None, fatal_result(pasta, modo, "invalid_arguments", "O campo workspace_root é obrigatório.")
    if not isinstance(max_achados, int) or isinstance(max_achados, bool):
        return None, fatal_result(pasta, modo, "invalid_arguments", "O argumento max_achados deve ser inteiro.")
    if max_achados < 1 or max_achados > 200:
        return None, fatal_result(pasta, modo, "invalid_arguments", "O argumento max_achados deve ficar entre 1 e 200.")

    return {
        "pasta": pasta,
        "modo": modo,
        "max_achados": max_achados,
        "workspace_root": workspace_root,
    }, None


def resolve_inputs(config):
    pasta = config["pasta"]
    modo = config["modo"]
    try:
        workspace = Path(config["workspace_root"]).expanduser().resolve()
        candidate = Path(pasta)
        wiki_root = (candidate if candidate.is_absolute() else workspace / candidate).resolve()
    except OSError as exc:
        return None, None, fatal_result(pasta, modo, "path_resolution_failed", "Falha ao resolver os caminhos informados.", str(exc))

    if not is_within(wiki_root, workspace):
        return None, None, fatal_result(pasta, modo, "path_outside_workspace", "A pasta informada resolve fora do workspace.")
    if not wiki_root.exists():
        return None, None, fatal_result(pasta, modo, "missing_folder", "A pasta informada não existe.")
    if not wiki_root.is_dir():
        return None, None, fatal_result(pasta, modo, "not_directory", "A pasta informada não é um diretório.")
    return workspace, wiki_root, None


def collect_markdown_files(workspace, wiki_root):
    findings = []
    files = []

    for current, dirs, names in os.walk(wiki_root, topdown=True, followlinks=False):
        current_path = Path(current)
        kept_dirs = []
        for dirname in dirs:
            path = current_path / dirname
            try:
                resolved = path.resolve()
            except OSError as exc:
                findings.append(finding("error", "symlink_resolution_failed", rel_posix(path, workspace), None, "Falha ao resolver diretório durante a varredura.", str(exc)))
                continue
            if path.is_symlink() and not is_within(resolved, workspace):
                findings.append(finding("error", "symlink_outside_workspace", rel_posix(path, workspace), None, "Symlink de diretório aponta para fora do workspace.", None))
                continue
            kept_dirs.append(dirname)
        dirs[:] = kept_dirs

        for name in names:
            path = current_path / name
            if path.suffix.lower() != ".md":
                continue
            try:
                resolved = path.resolve()
            except OSError as exc:
                findings.append(finding("error", "symlink_resolution_failed", rel_posix(path, workspace), None, "Falha ao resolver arquivo Markdown.", str(exc)))
                continue
            if path.is_symlink() and not is_within(resolved, workspace):
                findings.append(finding("error", "symlink_outside_workspace", rel_posix(path, workspace), None, "Symlink de arquivo Markdown aponta para fora do workspace.", None))
                continue
            files.append(path)

    files.sort(key=lambda p: rel_posix(p, wiki_root))
    return files, findings


def read_markdown_files(files, workspace):
    texts = {}
    findings = []
    for path in files:
        try:
            texts[path] = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            findings.append(finding("error", "read_failed", rel_posix(path, workspace), None, "Falha ao ler arquivo Markdown.", str(exc)))
    return texts, findings


def parse_frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return False, {}, None

    end_index = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end_index = index
            break
    if end_index is None:
        return True, {}, None

    data = {}
    for line in lines[1:end_index]:
        match = FRONTMATTER_KEY_RE.match(line.strip())
        if match:
            data[match.group(1)] = match.group(2).strip().strip("\"'")
    return True, data, end_index + 1


def first_heading(text):
    match = HEADING_RE.search(text)
    if match:
        return match.group(1).strip()
    return None


def clean_markdown_target(raw_target):
    target = raw_target.strip()
    if not target:
        return ""
    if target.startswith("<") and ">" in target:
        target = target[1 : target.index(">")]
    else:
        quote_positions = [pos for pos in (target.find(" \""), target.find(" '")) if pos != -1]
        if quote_positions:
            target = target[: min(quote_positions)]
        else:
            target = target.split()[0]
    return unquote(target.strip())


def should_ignore_link(target):
    if not target or target.startswith("#"):
        return True
    parsed = urlparse(target)
    return parsed.scheme.lower() in {"http", "https", "mailto"}


def strip_fragment(target):
    return target.split("#", 1)[0]


def resolve_candidate(source_path, target, wiki_root):
    target = strip_fragment(target)
    if not target or not target.lower().endswith(".md"):
        return None, "ignored"

    target_path = Path(target)
    if target_path.is_absolute():
        return None, "outside"

    try:
        resolved = (source_path.parent / target_path).resolve()
    except OSError:
        return None, "missing"
    if not is_within(resolved, wiki_root):
        return None, "outside"
    return resolved, "ok"


def resolve_wikilink(source_path, raw_target, wiki_root, known_files):
    target = raw_target.split("|", 1)[0].split("#", 1)[0].strip()
    if not target:
        return None, "ignored"
    if target.startswith("#"):
        return None, "ignored"
    if not target.lower().endswith(".md"):
        target = f"{target}.md"

    candidates = []
    target_path = Path(target)
    if target_path.is_absolute():
        return None, "outside"
    candidates.append(source_path.parent / target_path)
    candidates.append(wiki_root / target_path)

    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if is_within(resolved, wiki_root) and resolved in known_files:
            return resolved, "ok"
    return None, "missing"


def line_matches(text):
    for line_no, line in enumerate(text.splitlines(), start=1):
        yield line_no, line


def audit_structure(texts, workspace, wiki_root):
    findings = []
    edges = set()
    known_files = set(texts.keys())
    title_sources = defaultdict(list)

    index_path = wiki_root / "index.md"
    log_path = wiki_root / "log.md"
    if index_path not in known_files:
        findings.append(finding("error", "missing_index", None, None, "A wiki não possui index.md na raiz.", None))
    if log_path not in known_files:
        findings.append(finding("error", "missing_log", None, None, "A wiki não possui log.md na raiz.", None))

    for path, text in texts.items():
        file_rel_workspace = rel_posix(path, workspace)
        has_frontmatter, metadata, frontmatter_end = parse_frontmatter(text)

        if not has_frontmatter:
            findings.append(finding("error", "missing_frontmatter", file_rel_workspace, 1, "Arquivo Markdown sem frontmatter delimitado por --- no início.", None))
        elif frontmatter_end is None:
            findings.append(finding("error", "unterminated_frontmatter", file_rel_workspace, 1, "Frontmatter iniciado, mas sem delimitador --- de fechamento.", None))
        else:
            for key in REQUIRED_FRONTMATTER_KEYS:
                if key not in metadata:
                    findings.append(finding("error", "missing_frontmatter_type", file_rel_workspace, 1, "Frontmatter sem campo obrigatório type.", None))
            for key in RECOMMENDED_FRONTMATTER_KEYS:
                if key not in metadata:
                    findings.append(finding("warning", f"missing_frontmatter_{key}", file_rel_workspace, 1, f"Frontmatter sem campo recomendado {key}.", None))

        title = metadata.get("title") if has_frontmatter and metadata else None
        if not title:
            title = first_heading(text)
        if title:
            title_sources[title.strip().lower()].append((title, path))

        for line_no, line in line_matches(text):
            for raw_target in MARKDOWN_LINK_RE.findall(line):
                target = clean_markdown_target(raw_target)
                if should_ignore_link(target):
                    continue
                resolved, status = resolve_candidate(path, target, wiki_root)
                if status == "ignored":
                    continue
                if status == "ok" and resolved in known_files:
                    edges.add((rel_posix(path, wiki_root), rel_posix(resolved, wiki_root)))
                else:
                    category = "link_outside_wiki" if status == "outside" else "broken_link"
                    message = "Link Markdown interno aponta para fora da wiki." if status == "outside" else "Link Markdown interno quebrado."
                    findings.append(finding("error", category, file_rel_workspace, line_no, message, target))

            for raw_target in WIKILINK_RE.findall(line):
                resolved, status = resolve_wikilink(path, raw_target, wiki_root, known_files)
                if status == "ignored":
                    continue
                if status == "ok" and resolved in known_files:
                    edges.add((rel_posix(path, wiki_root), rel_posix(resolved, wiki_root)))
                else:
                    category = "wikilink_outside_wiki" if status == "outside" else "broken_wikilink"
                    message = "Wikilink aponta para fora da wiki." if status == "outside" else "Wikilink não resolvido como arquivo Markdown."
                    findings.append(finding("error", category, file_rel_workspace, line_no, message, raw_target))

    for sources in title_sources.values():
        if len(sources) < 2:
            continue
        display_title = sources[0][0]
        paths = ", ".join(rel_posix(path, wiki_root) for _, path in sources)
        for _, path in sources:
            findings.append(finding("warning", "duplicate_title", rel_posix(path, workspace), 1, f"Título duplicado: {display_title}.", paths))

    nodes = sorted(rel_posix(path, wiki_root) for path in known_files)
    reachable = reachable_from_index(edges, nodes)
    for node in nodes:
        if node in {"index.md", "log.md"}:
            continue
        if index_path in known_files and node not in reachable:
            findings.append(finding("warning", "orphan_page", rel_posix(wiki_root / node, workspace), None, "Página não alcançável a partir de index.md pelos links internos.", None))

    graph = {
        "root": "index.md",
        "nodes": nodes,
        "edges": [{"from": source, "to": target} for source, target in sorted(edges)],
    }
    return findings, graph


def reachable_from_index(edges, nodes):
    if "index.md" not in nodes:
        return set()
    adjacency = defaultdict(list)
    for source, target in edges:
        adjacency[source].append(target)
    seen = {"index.md"}
    queue = deque(["index.md"])
    while queue:
        current = queue.popleft()
        for target in adjacency[current]:
            if target not in seen:
                seen.add(target)
                queue.append(target)
    return seen


def scan_security(texts, workspace):
    findings = []
    seen = set()
    for path, text in texts.items():
        file_rel_workspace = rel_posix(path, workspace)
        for line_no, line in line_matches(text):
            normalized = normalize_text(line)
            for category, patterns in SECURITY_PATTERNS.items():
                for pattern, severity, reason in patterns:
                    if re.search(pattern, normalized):
                        key = (file_rel_workspace, line_no, category)
                        if key in seen:
                            break
                        seen.add(key)
                        findings.append(
                            finding(
                                severity,
                                category,
                                file_rel_workspace,
                                line_no,
                                f"Sinal de prompt injection: {reason}.",
                                truncate_evidence(line),
                            )
                        )
                        break
    return findings


def count_summary(markdown_files, findings):
    return {
        "markdown_files": markdown_files,
        "errors": sum(1 for item in findings if item["severity"] == "error"),
        "warnings": sum(1 for item in findings if item["severity"] == "warning"),
        "info": sum(1 for item in findings if item["severity"] == "info"),
        "broken_links": sum(1 for item in findings if item["category"] in {"broken_link", "broken_wikilink", "link_outside_wiki", "wikilink_outside_wiki"}),
        "orphan_pages": sum(1 for item in findings if item["category"] == "orphan_page"),
        "security_findings": sum(1 for item in findings if item["category"] in SECURITY_PATTERNS),
    }


def sort_findings(findings):
    return sorted(
        findings,
        key=lambda item: (
            SEVERITY_ORDER.get(item["severity"], 99),
            item["file"] or "",
            item["line"] if item["line"] is not None else 10**9,
            item["category"],
            item["message"],
        ),
    )


def model_text(summary):
    if summary["errors"]:
        return f"A wiki ainda não está pronta para uso confiável: há {summary['errors']} erro(s) a corrigir antes da navegação pelo assistente."
    if summary["warnings"]:
        return f"A wiki está navegável, mas há {summary['warnings']} aviso(s) de qualidade ou segurança que merecem revisão."
    return "A wiki parece pronta para uso pelo assistente: estrutura básica, links internos e varredura de segurança não apontaram problemas."


def main():
    config, fatal = load_payload()
    if fatal is not None:
        print(json.dumps(fatal, ensure_ascii=False))
        return 0

    workspace, wiki_root, fatal = resolve_inputs(config)
    if fatal is not None:
        print(json.dumps(fatal, ensure_ascii=False))
        return 0

    print(f"[{TOOL_NAME}] auditando {config['pasta']} em modo {config['modo']}", file=sys.stderr)
    files, findings = collect_markdown_files(workspace, wiki_root)
    texts, read_findings = read_markdown_files(files, workspace)
    findings.extend(read_findings)

    graph = {"root": "index.md", "nodes": sorted(rel_posix(path, wiki_root) for path in texts), "edges": []}
    if config["modo"] in {"estrutura", "completo"}:
        structure_findings, graph = audit_structure(texts, workspace, wiki_root)
        findings.extend(structure_findings)
    if config["modo"] in {"seguranca", "completo"}:
        findings.extend(scan_security(texts, workspace))

    ordered_findings = sort_findings(findings)
    summary = count_summary(len(texts), ordered_findings)
    limited_findings = ordered_findings[: config["max_achados"]]

    result = {
        "tool": TOOL_NAME,
        "pasta": rel_posix(wiki_root, workspace),
        "modo": config["modo"],
        "ok": summary["errors"] == 0,
        "summary": summary,
        "findings": limited_findings,
        "graph": graph,
        "model_text": model_text(summary),
    }
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
