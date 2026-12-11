#!/usr/bin/env python3
# skill_scout.py — 家のスキル探し＋検品道具（skill-scout）
#
# Vercel の find-skills（vercel-labs/skills）の発想を、家の作法で作り直したもの。
# 「探す → 検品レポート → 人が判断」の2機能だけを持ち、インストール機能は無い。
#
# - Python 標準ライブラリのみ。通信は通常の urllib で、環境のプロキシ設定に従う。
# - テレメトリなし。送るヘッダは User-Agent と GitHub API の Accept だけ。
# - 秘密情報は扱わない。GitHub API は未認証の範囲で使う。
# - audit は読み取りと静的検査だけを行う。対象コードは実行しない。
#
# 使い方:
#   skill_scout.py search <キーワード> [--limit N] [--json]
#   skill_scout.py audit <owner/repo | GitHub URL> [--path <サブディレクトリ>]
#
# 終了コード: 0=正常 / 2=使い方・対象の問題 / 3=通信・レート制限

import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
UA = "skill-scout (house tool; read-only)"
GITHUB_API = "https://api.github.com"
SKILLS_SH_SEARCH = "https://skills.sh/api/search"
TIMEOUT = 25


class ScoutError(Exception):
    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


def now_jst():
    return datetime.now(JST).strftime("%Y-%m-%d %H:%M JST")


def http_get(url, accept=None):
    req = urllib.request.Request(url)
    req.add_header("User-Agent", UA)
    if accept:
        req.add_header("Accept", accept)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.read(), resp.headers
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:500]
        remaining = e.headers.get("X-RateLimit-Remaining")
        if e.code == 403 and (remaining == "0" or "rate limit" in body.lower()):
            reset = e.headers.get("X-RateLimit-Reset")
            when = ""
            if reset and reset.isdigit():
                when = datetime.fromtimestamp(int(reset), JST).strftime("%H:%M JST")
            raise ScoutError(
                f"GitHub API のレート制限に当たった（未認証は60回/時）。リセット目安: {when}。本文: {body}",
                code=3,
            )
        raise ScoutError(f"HTTP {e.code}: {url}\n{body}", code=3)
    except urllib.error.URLError as e:
        raise ScoutError(f"通信に失敗した: {url} ({e.reason})", code=3)


def http_json(url):
    raw, _ = http_get(url, accept="application/vnd.github+json")
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ScoutError(f"JSONとして読めなかった: {url}", code=3)


# ---------------------------------------------------------------- search

def search_skills_sh(keyword):
    url = SKILLS_SH_SEARCH + "?q=" + urllib.parse.quote(keyword)
    data = http_json(url)
    out = []
    for s in data.get("skills", []):
        out.append(
            {
                "name": s.get("name") or s.get("skillId") or "",
                "skill_id": s.get("skillId") or "",
                "source": s.get("source") or "",
                "installs": s.get("installs"),
            }
        )
    return out


def search_github(keyword, limit):
    q = urllib.parse.quote(f"{keyword} skill in:name,description")
    url = (
        f"{GITHUB_API}/search/repositories?q={q}"
        f"&sort=stars&order=desc&per_page={limit}"
    )
    data = http_json(url)
    out = []
    for r in data.get("items", []):
        out.append(repo_summary(r))
    return out


def repo_summary(r):
    return {
        "full_name": r.get("full_name") or "",
        "url": r.get("html_url") or "",
        "stars": r.get("stargazers_count"),
        "description": r.get("description") or "",
        "pushed_at": (r.get("pushed_at") or "")[:10],
        "default_branch": r.get("default_branch") or "",
    }


def enrich_repo(full_name, cache):
    if full_name in cache:
        return cache[full_name]
    try:
        data = http_json(f"{GITHUB_API}/repos/{full_name}")
        cache[full_name] = repo_summary(data)
    except ScoutError:
        cache[full_name] = None
    return cache[full_name]


def cmd_search(args):
    keyword = args[0]
    limit = 10
    as_json = False
    i = 1
    while i < len(args):
        if args[i] == "--limit" and i + 1 < len(args):
            limit = int(args[i + 1])
            i += 2
        elif args[i] == "--json":
            as_json = True
            i += 1
        else:
            raise ScoutError(f"不明な引数: {args[i]}")
    if limit < 1:
        limit = 1

    notes = []
    sh_results = []
    try:
        sh_results = search_skills_sh(keyword)
    except ScoutError as e:
        notes.append(f"skills.sh の検索に失敗: {e}")

    gh_results = []
    try:
        gh_results = search_github(keyword, limit)
    except ScoutError as e:
        notes.append(f"GitHub の検索に失敗: {e}")

    if not sh_results and not gh_results:
        raise ScoutError("候補が取れなかった。" + " / ".join(notes), code=3)

    # skills.sh の候補を、表示上限までリポジトリ情報で補う
    cache = {}
    sh_out = []
    seen_repos = set()
    for s in sh_results[:limit]:
        info = enrich_repo(s["source"], cache) if s["source"] else None
        row = dict(s)
        row["repo"] = info
        if info:
            row["url"] = info["url"]
        else:
            row["url"] = f"https://github.com/{s['source']}" if s["source"] else ""
        sh_out.append(row)
        if s["source"]:
            seen_repos.add(s["source"].lower())

    gh_out = [r for r in gh_results if r["full_name"].lower() not in seen_repos]

    if as_json:
        print(json.dumps(
            {"query": keyword, "searched_at": now_jst(),
             "skills_sh": sh_out, "github": gh_out, "notes": notes},
            ensure_ascii=False, indent=2))
        return

    print(f"# スキル候補: \"{keyword}\"")
    print(f"検索日時: {now_jst()} / 検索先: skills.sh、GitHub（未認証API）")
    print()
    if sh_out:
        print("## skills.sh の候補（スキル単位）")
        for n, row in enumerate(sh_out, 1):
            repo = row.get("repo") or {}
            stars = repo.get("stars")
            stars_s = f"{stars:,}" if isinstance(stars, int) else "不明"
            installs = row.get("installs")
            installs_s = f"{installs:,}" if isinstance(installs, int) else "不明"
            print(f"{n}. {row['name']} — {row['source']}")
            print(f"   - 出所: {row['url']}（スキルID: {row['skill_id']}）")
            print(f"   - スター: {stars_s} / 導入数(skills.sh): {installs_s}")
            desc = (repo.get("description") or "").strip()
            if desc:
                print(f"   - 説明: {desc[:160]}")
            if repo.get("pushed_at"):
                print(f"   - 最終更新(push): {repo['pushed_at']}")
        print()
    if gh_out:
        print("## GitHub の候補（リポジトリ単位、skills.sh 未掲載分）")
        for n, r in enumerate(gh_out, 1):
            stars_s = f"{r['stars']:,}" if isinstance(r["stars"], int) else "不明"
            print(f"{n}. {r['full_name']}")
            print(f"   - 出所: {r['url']}")
            print(f"   - スター: {stars_s}")
            if r["description"]:
                print(f"   - 説明: {r['description'][:160]}")
            if r["pushed_at"]:
                print(f"   - 最終更新(push): {r['pushed_at']}")
        print()
    print("注記: これは候補の一覧であり、導入の推薦ではない。"
          "入れる前に必ず `audit` で検品レポートを出すこと。")
    for note in notes:
        print(f"注記: {note}")


# ---------------------------------------------------------------- audit

TEXT_EXTS = {
    "", ".md", ".markdown", ".txt", ".py", ".sh", ".bash", ".zsh", ".fish",
    ".js", ".mjs", ".cjs", ".ts", ".json", ".yaml", ".yml", ".toml",
    ".rb", ".pl", ".php", ".ps1", ".bat", ".cmd", ".html", ".css",
    ".xml", ".csv", ".ini", ".cfg", ".r", ".lua", ".go", ".rs",
}
MAX_FILE_BYTES = 256 * 1024
MAX_FETCH_FILES = 40
MAX_FINDINGS_PER_CATEGORY = 40

SHELL_FENCE_LANGS = {"bash", "sh", "shell", "zsh", "console", "powershell", "ps1", "batch", "cmd"}

DANGER_RULES = [
    ("ダウンロードして即実行（パイプ）", re.compile(r"(curl|wget)\b[^|\n]*\|\s*(sudo\s+)?(bash|sh|zsh|fish|dash)\b")),
    ("シェルへのパイプ", re.compile(r"\|\s*(sudo\s+)?(bash|sh)\b")),
    ("eval / 動的実行", re.compile(r"\beval\s*\(|\bexec\s*\(|Invoke-Expression|\biex\s*\(|__import__\s*\(")),
    ("コマンド実行API", re.compile(r"os\.system\s*\(|subprocess\.|child_process|shell\s*=\s*True|ProcessBuilder|Runtime\.getRuntime\(\)\.exec")),
    ("base64デコード", re.compile(r"base64\s+(--decode|-d|-D)\b|atob\s*\(")),
    ("破壊的操作", re.compile(r"rm\s+-[a-zA-Z]*r[a-zA-Z]*f|rm\s+-[a-zA-Z]*f[a-zA-Z]*r|\bmkfs\b|dd\s+if=|>\s*/dev/sd")),
    ("権限変更・特権実行", re.compile(r"\bsudo\b|\bchmod\s+[0-7]{3,4}\b|\bchown\b|\bsetuid\b")),
]
COMMAND_RULES = [
    ("パッケージ導入", re.compile(r"\b(npm\s+(install|i|add)|npx|pnpm\s+(add|install|dlx)|yarn\s+add|pip3?\s+install|brew\s+install|apt(-get)?\s+install|gem\s+install|cargo\s+install|go\s+install)\b[^\n]*")),
    ("ネットワーク取得コマンド", re.compile(r"\b(curl|wget)\b[^\n]*")),
    ("git操作", re.compile(r"\bgit\s+(clone|pull|push|checkout|reset)\b[^\n]*")),
]
SECRET_KEYWORDS = re.compile(
    r"(API_KEY|APIKEY|ACCESS_TOKEN|AUTH_TOKEN|PASSWORD|PASSWD|SECRET|PRIVATE_KEY|"
    r"OPENAI_API_KEY|ANTHROPIC_API_KEY|GITHUB_TOKEN|AWS_SECRET)"
)
SENSITIVE_MARKERS = [
    ".ssh", ".aws", ".gnupg", ".netrc", "credentials", "id_rsa", "id_ed25519",
    ".pem", ".env", "keychain", ".kube", ".config/gcloud", ".docker/config",
]
URL_RE = re.compile(r"https?://[^\s<>\)\]\"'`]+")
PATH_RE = re.compile(
    r"(?:~|/home/[^/\s\"'`]+|/Users/[^/\s\"'`]+|/etc|/usr|/var|/opt|/tmp|\$HOME|\$\{HOME\})"
    r"[^\s\"'`,;)\]]*"
)
WIN_PATH_RE = re.compile(r"\b[A-Za-z]:\\[^\s\"'`]+")


def parse_audit_target(target, path_opt):
    subpath = path_opt or ""
    if target.startswith("http://") or target.startswith("https://"):
        parsed = urllib.parse.urlparse(target)
        if parsed.netloc not in ("github.com", "www.github.com"):
            raise ScoutError(f"GitHub の URL だけを対象にする: {target}")
        segs = [s for s in parsed.path.split("/") if s]
        if len(segs) < 2:
            raise ScoutError(f"URL から owner/repo を読めなかった: {target}")
        owner, repo = segs[0], segs[1]
        rest = segs[2:]
        if rest and rest[0] in ("tree", "blob") and len(rest) >= 3:
            subpath = subpath or "/".join(rest[2:])
        elif rest:
            subpath = subpath or "/".join(rest)
    else:
        segs = [s for s in target.strip("/").split("/") if s]
        if len(segs) < 2:
            raise ScoutError(f"owner/repo の形で指定する: {target}")
        owner, repo = segs[0], segs[1]
        if len(segs) > 2:
            subpath = subpath or "/".join(segs[2:])
    repo = repo[:-4] if repo.endswith(".git") else repo
    subpath = subpath.strip("/")
    if subpath.endswith("SKILL.md"):
        subpath = subpath[: -len("SKILL.md")].rstrip("/")
    return owner, repo, subpath


def fetch_raw(owner, repo, branch, path):
    quoted = urllib.parse.quote(path, safe="/")
    url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{quoted}"
    raw, _ = http_get(url)
    return raw


def parse_frontmatter(text):
    meta = {}
    if not text.startswith("---"):
        return meta
    end = text.find("\n---", 3)
    if end == -1:
        return meta
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if m:
            meta[m.group(1)] = m.group(2).strip().strip("\"'")
    return meta


def add_finding(store, category, fname, lineno, snippet, label=""):
    key = (category, fname, lineno)
    if key in store["seen"]:
        return
    store["seen"].add(key)
    snippet = snippet.strip()[:140]
    store["items"].setdefault(category, []).append(
        {"file": fname, "line": lineno, "snippet": snippet, "label": label})


def scan_text(fname, text, store):
    lines = text.splitlines()
    in_fence = False
    fence_lang = ""
    for idx, line in enumerate(lines, 1):
        fence = re.match(r"^```(\w*)", line)
        if fence:
            if in_fence:
                in_fence = False
                fence_lang = ""
            else:
                in_fence = True
                fence_lang = fence.group(1).lower()
            continue
        if in_fence and fence_lang in SHELL_FENCE_LANGS and line.strip():
            add_finding(store, "実行コマンド（シェルコードブロック）",
                        fname, idx, line, fence_lang)
        for label, rule in DANGER_RULES:
            if rule.search(line):
                add_finding(store, "危険パターン", fname, idx, line, label)
        for label, rule in COMMAND_RULES:
            if rule.search(line):
                add_finding(store, "実行・導入コマンド", fname, idx, line, label)
        for m in PATH_RE.finditer(line):
            add_finding(store, "触るファイル・パス", fname, idx, m.group(0))
        for m in WIN_PATH_RE.finditer(line):
            add_finding(store, "触るファイル・パス", fname, idx, m.group(0))
        low = line.lower()
        for marker in SENSITIVE_MARKERS:
            if marker in low:
                add_finding(store, "触るファイル・パス", fname, idx, line,
                            f"機微マーカー: {marker}")
                break
        if SECRET_KEYWORDS.search(line):
            add_finding(store, "資格情報への言及", fname, idx, line)


def cmd_audit(args):
    path_opt = None
    positional = []
    i = 0
    while i < len(args):
        if args[i] == "--path" and i + 1 < len(args):
            path_opt = args[i + 1]
            i += 2
        else:
            positional.append(args[i])
            i += 1
    if len(positional) != 1:
        raise ScoutError("使い方: audit <owner/repo | GitHub URL> [--path <サブディレクトリ>]")
    owner, repo, subpath = parse_audit_target(positional[0], path_opt)
    full = f"{owner}/{repo}"

    info = http_json(f"{GITHUB_API}/repos/{full}")
    branch = info.get("default_branch") or "main"
    tree_data = http_json(
        f"{GITHUB_API}/repos/{full}/git/trees/{urllib.parse.quote(branch)}?recursive=1")
    entries = [e for e in tree_data.get("tree", []) if e.get("type") == "blob"]
    truncated = tree_data.get("truncated", False)

    skill_mds = sorted(
        e["path"] for e in entries
        if e["path"] == "SKILL.md" or e["path"].endswith("/SKILL.md"))
    if subpath:
        wanted = f"{subpath}/SKILL.md"
        if wanted not in skill_mds:
            raise ScoutError(
                f"指定パス {subpath} に SKILL.md が無い。見つかった SKILL.md: "
                + (", ".join(skill_mds) if skill_mds else "なし"))
        skill_dir = subpath
    elif "SKILL.md" in skill_mds:
        skill_dir = ""
    elif len(skill_mds) == 1:
        skill_dir = skill_mds[0][: -len("SKILL.md")].rstrip("/")
    elif not skill_mds:
        raise ScoutError(f"{full} に SKILL.md が見つからなかった（スキル形式ではない可能性）。")
    else:
        raise ScoutError(
            "SKILL.md が複数ある。--path で対象スキルのディレクトリを指定すること:\n"
            + "\n".join(f"  - {p}" for p in skill_mds))

    prefix = f"{skill_dir}/" if skill_dir else ""
    dir_files = [e for e in entries if e["path"].startswith(prefix)]

    # 取得（読み取りのみ）
    fetched = {}
    skipped = []
    for e in sorted(dir_files, key=lambda x: x["path"]):
        path = e["path"]
        base = path.rsplit("/", 1)[-1]
        ext = ("." + base.rsplit(".", 1)[-1].lower()) if base.count(".") >= 2 or ("." in base and not base.startswith(".")) else ""
        size = e.get("size") or 0
        if ext not in TEXT_EXTS:
            skipped.append(f"{path}（テキスト対象外: {ext or '拡張子なしバイナリ扱い'}）")
            continue
        if size > MAX_FILE_BYTES:
            skipped.append(f"{path}（{size} bytes、上限超過）")
            continue
        if len(fetched) >= MAX_FETCH_FILES:
            skipped.append(f"{path}（取得ファイル数上限）")
            continue
        try:
            raw = fetch_raw(owner, repo, branch, path)
        except ScoutError as ex:
            skipped.append(f"{path}（取得失敗: {ex}）")
            continue
        if b"\x00" in raw[:1024]:
            skipped.append(f"{path}（バイナリと判定）")
            continue
        fetched[path] = raw.decode("utf-8", "replace")

    skill_md_path = f"{prefix}SKILL.md"
    skill_text = fetched.get(skill_md_path, "")
    meta = parse_frontmatter(skill_text)
    headings = [ln.strip() for ln in skill_text.splitlines()
                if ln.startswith("## ")][:15]

    store = {"seen": set(), "items": {}}
    url_counter = Counter()
    url_examples = {}
    for path, text in fetched.items():
        scan_text(path, text, store)
        for m in URL_RE.finditer(text):
            u = m.group(0).rstrip(".,;:")
            domain = urllib.parse.urlparse(u).netloc or "(不明)"
            url_counter[domain] += 1
            url_examples.setdefault(domain, u)

    lic = (info.get("license") or {}).get("spdx_id") or "不明"
    stars = info.get("stargazers_count")
    stars_s = f"{stars:,}" if isinstance(stars, int) else "不明"

    print(f"# 検品レポート: {meta.get('name') or full}")
    print()
    print(f"- 対象: {full}（{skill_dir or 'リポジトリ直下'}）")
    print(f"- URL: {info.get('html_url') or f'https://github.com/{full}'}")
    print(f"- スター: {stars_s} / 最終更新(push): {(info.get('pushed_at') or '')[:10]} / ライセンス: {lic}")
    print(f"- 検品日時: {now_jst()}")
    print("- 方式: 静的検査のみ。対象コードは実行していない。インストールもしていない。")
    if truncated:
        print("- 注意: リポジトリのファイル一覧が上限で切り捨てられた。対象範囲外に SKILL.md が残っている可能性がある。")
    print()
    print("## ファイル一覧（スキルディレクトリ内）")
    for e in sorted(dir_files, key=lambda x: x["path"]):
        print(f"- {e['path']}（{e.get('size') or 0} bytes）")
    if skipped:
        print()
        print("取得しなかったファイル:")
        for s in skipped:
            print(f"- {s}")
    print()
    print("## SKILL.md の概要")
    if meta.get("name"):
        print(f"- name: {meta['name']}")
    if meta.get("description"):
        print(f"- description: {meta['description'][:300]}")
    print(f"- 行数: {len(skill_text.splitlines())} / 文字数: {len(skill_text)}")
    if headings:
        print("- 見出し:")
        for h in headings:
            print(f"  - {h}")
    print()
    print("## 検出事項")
    order = ["危険パターン", "実行コマンド（シェルコードブロック）",
             "実行・導入コマンド", "触るファイル・パス", "資格情報への言及"]
    for cat in order:
        items = store["items"].get(cat, [])
        print(f"### {cat}")
        if not items:
            print("- 検出なし")
        else:
            shown = items[:MAX_FINDINGS_PER_CATEGORY]
            for it in shown:
                label = f"（{it['label']}）" if it["label"] else ""
                print(f"- [{it['file']}:{it['line']}] {label} {it['snippet']}")
            if len(items) > len(shown):
                print(f"- ほか {len(items) - len(shown)} 件（上限で省略）")
        print()
    print("### 通信先URL（ドメイン集計）")
    if not url_counter:
        print("- 検出なし")
    else:
        for domain, count in url_counter.most_common():
            print(f"- {domain} — {count}件（例: {url_examples[domain][:120]}）")
    print()
    print("## 総評")
    total = sum(len(v) for v in store["items"].values())
    danger = len(store["items"].get("危険パターン", []))
    print(f"- 走査したファイル: {len(fetched)} 件 / 検出事項の合計: {total} 件（うち危険パターン {danger} 件）")
    print("- このレポートは静的検査の結果である。難読化されたコードや、実行時に生成・取得される内容は検出できない。")
    print("- 「検出なし」は「安全」の証明ではない。導入の判断は、検出事項と SKILL.md 本文を読んだ上で人が行うこと。")
    print("- この道具はインストールを行わない。入れる場合は、家の通常の作法（人の承認）に従うこと。")


# ---------------------------------------------------------------- main

def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help", "help"):
        print(__doc__ or "")
        print("使い方:")
        print("  skill_scout.py search <キーワード> [--limit N] [--json]")
        print("  skill_scout.py audit <owner/repo | GitHub URL> [--path <サブディレクトリ>]")
        return 0
    cmd, args = argv[1], argv[2:]
    try:
        if cmd == "search" and args:
            cmd_search(args)
        elif cmd == "audit" and args:
            cmd_audit(args)
        else:
            raise ScoutError(f"不明なコマンド: {cmd}")
    except ScoutError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return e.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
