"""Runs the Rust build and the Blood build on the same random input and compares the output.

usage: compare.py RUST_BINARY BLOOD_BINARY [CASES] [SEED]

Each case writes a small random tree and config, runs both binaries on it several times, and
compares standard output, standard error, and exit status. Exits 1 when they differ. The same
seed makes the same cases. Unreadable directories are part of the input, so do not run as root.
"""

import concurrent.futures
import hashlib
import http.server
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading

RUST, BLOOD = (os.path.abspath(p) for p in sys.argv[1:3])
CASES = int(sys.argv[3]) if len(sys.argv) > 3 else 200
SEED = int(sys.argv[4]) if len(sys.argv) > 4 else 0
TMP = tempfile.mkdtemp(prefix="doclint-compare-")


def run(binary, args, env):
    p = subprocess.run([binary, *args], capture_output=True, timeout=60, env=env)
    return p.returncode, p.stdout, p.stderr


def normal(result):
    """Drops the wording and place of an `invalid YAML` error, a known difference."""
    code, out, err = result
    if b"invalid YAML" not in out:
        return result
    out = re.sub(rb':\d+:\d+: invalid YAML: [^"\n]*', b": invalid YAML", out)
    out = re.sub(rb'"line": \d+,\s+"col": \d+,\s+"message": "invalid YAML: .*?",\n', b"YAML\n", out)
    return code, sorted(out.split(b"\n")), err


def same(args, env=None, runs=None):
    """`None` when both builds agree, else what to print. `runs` replaces how each is run."""
    rust, blood = runs or (run(RUST, args, env), run(BLOOD, args, env))
    if normal(rust) == normal(blood):
        return None
    lines = [
        pair
        for a, b in zip(rust[1:], blood[1:])
        for pair in zip(a.split(b"\n"), b.split(b"\n"))
        if pair[0] != pair[1]
    ]
    return f"exit {rust[0]} and {blood[0]}, first differing lines (Rust, Blood): {lines[:2]}"


def tree(r, t, files):
    for p, b in files.items():
        os.makedirs(os.path.dirname(t + "/" + p) or t, exist_ok=True)
        if isinstance(b, bytes):
            open(t + "/" + p, "wb").write(b)
        else:
            open(t + "/" + p, "w", newline="").write(b)


def sel(r, xs, lo=0, hi=None):
    return r.sample(xs, r.randint(lo, min(hi or len(xs), len(xs))))


def q(x):
    return "'%s'" % x


def lst(xs):
    return "[" + ", ".join(map(q, xs)) + "]"


def git_cases(seed):
    """References to files that exist, are missing, or are ignored by Git."""
    CFG = '[settings]\ngenerated_targets=["gen/**"]\nlink_index_files=["README.md"]\nlink_fallback_extensions=[".md"]\n[[rules.path_refs]]\nid="paths"\ndoc_relative=%s\ncheck_dirs=true\nfenced_flags=["paths"]\nprefix_roots={"@s/"="src"}\n[[rules.registry]]\nid="reg"\nindex_glob="**/a.md"\nsource_glob="*.md"\n[[rules.generated]]\nid="gen"\nfiles=["b.md"]\nstart_marker="# H"\nend_marker="# E"\nsource_glob="docs/*"\n'
    N = [
        "a",
        "b",
        "docs",
        "src",
        "out",
        "guide",
        "build",
        "notes",
        "x-y",
        "guides",
        "école",
        "漢字",
        "é.b",
    ]
    X = [".md", ".rs", ".txt", "", ".log", ".mdx", ".é"]

    def case(i):
        r = random.Random(seed * 100003 + i)
        d = tempfile.mkdtemp(prefix="g", dir=TMP)
        t = d + "/t"
        os.mkdir(t)
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null")
        try:

            def path():
                return "/".join(r.choice(N) for _ in range(r.randint(0, 2)))

            def file():
                p = path()
                return (p + "/" if p else "") + r.choice(N) + r.choice(X)

            files = [file() for _ in range(r.randint(4, 22))]

            def ref():
                p = r.choice(files) if r.random() < 0.35 else file()
                if r.random() < 0.3:
                    p = os.path.dirname(p) + "/" if os.path.dirname(p) else p
                if r.random() < 0.2:
                    p = "../" * r.randint(1, 2) + p
                if r.random() < 0.1:
                    p = "./" + p
                if r.random() < 0.1:
                    p = "@s/" + p
                if r.random() < 0.1:
                    p += r.choice([":12", "#top", ":1-3"])
                return p

            for p in files:
                try:
                    os.makedirs(os.path.dirname(t + "/" + p) or t, exist_ok=True)
                    if r.random() < 0.08:
                        os.symlink(r.choice(["../nope", ".", r.choice(files), "b.md"]), t + "/" + p)
                        continue
                    body = (
                        "# H\n\n"
                        + "\n\n".join(
                            r.choice(
                                [
                                    "[x](%s)",
                                    "`%s`",
                                    "![i](%s)",
                                    "[`%s`](b.md)",
                                    "[[%s]]",
                                    "```paths\n%s\n```",
                                ]
                            )
                            % ref()
                            for _ in range(r.randint(1, 9))
                        )
                        + "\n"
                    )
                    open(t + "/" + p, "w").write(body)
                except OSError:
                    pass
            kind = r.random()
            if kind < 0.85:
                subprocess.run(["git", "init", "-q", t if kind < 0.7 else d], env=env)
                if r.random() < 0.5:
                    subprocess.run(
                        "git add -A && git -c user.name=a -c user.email=a@b commit -qm x",
                        shell=True,
                        cwd=t,
                        env=env,
                        capture_output=True,
                    )
                rules = [
                    r.choice(["", "!", "/", "\\!"])
                    + r.choice(
                        [
                            r.choice(N),
                            r.choice(N) + "/",
                            "*" + r.choice(X[:5]),
                            "\r",
                            "\r",
                            r.choice(N) + "/*",
                            file(),
                            "**/" + r.choice(N),
                        ]
                    )
                    for _ in range(r.randint(0, 6))
                ]
                open(t + "/.gitignore", "w").write("\n".join(rules) + "\n")
                if r.random() < 0.15 and os.path.isdir(t + "/docs"):
                    subprocess.run(["git", "init", "-q", t + "/docs"], env=env)
                    subprocess.run(
                        "git -c user.name=a -c user.email=a@b commit -qm x --allow-empty",
                        shell=True,
                        cwd=t + "/docs",
                        env=env,
                        capture_output=True,
                    )
                    subprocess.run("git add docs", shell=True, cwd=t, env=env, capture_output=True)
            if r.random() < 0.06:
                env["PATH"] = "/nowhere"
            open(d + "/c.toml", "w").write(
                (CFG if r.random() < 0.25 else CFG.split("[[rules.registry]]")[0])
                % r.choice(["true", "false"])
            )
            return [
                same(["check", t, "--config", d + "/c.toml"] + x, env)
                for x in ([], ["--format", "json"])
            ]
        finally:
            shutil.rmtree(d, ignore_errors=True)

    return case


def feature_cases(seed):
    """Pattern rules over frontmatter, skipped links, and nested `node_modules`."""
    V = [
        "TODO",
        "https://x.io/TODO",
        "https://x.io/?q=TODO,TODO",
        "[https://x.io/TODO,TODO]",
        "['https://x.io/?q=TODO,TODO','TODO']",
        "{a: https://x.io/TODO,b: TODO}",
        '"Ünï https://x.io/?q=TODO,TODO TODO"',
        "|\n  https://x.io/TODO TODO\n  TODO",
        ">-\n  TODO\n  https://x.io/TODO",
        "&a https://x.io/TODO",
        "*a",
        "[*a,TODO]",
        "'[[TODO|a TODO]]'",
        '"[[TODO]] \\u005b[TODO]]"',
        "x # https://x.io/TODO,TODO",
        "[a, [b, https://x.io/TODO]]",
        '"https://x.io/TODO" # TODO',
        "!t https://x.io/TODO",
        "- TODO",
        "\n  - https://x.io/TODO\n  - [[TODO]]",
        "\n  k: https://x.io/TODO",
        "`TODO`",
        "漢 TODO",
        "",
        "~",
        "[https://x.io/TODO,TODO",
        '"TODO',
        "?",
        "https://x.io/TODO: 1",
        "example.com/TODO/x",
    ]
    K = [
        "title",
        "TODO",
        "k",
        "漢",
        '"q TODO"',
        "url",
        "up",
        "https://x.io/TODO",
    ]  # an explicit `? key` is left out: see the known differences in README.md
    L = [
        "A TODO.",
        "`TODO`",
        "[TODO](TODO.md)",
        "https://x.io/TODO",
        "[[TODO|a TODO]]",
        "<!-- doclint-disable-next-line p -- known -->",
        "text <!-- doclint-disable-next-line p -- known -->",
        "```\nTODO\n```",
        "    TODO",
        "[x](file://offline/a.md)",
        "![x](file://offline/a.md)",
        "[x](file:///repo/b.md)",
        "[x](file://server/a.md)",
        "[x](gone.md)",
        "",
        "<!-- doclint-disable-next-line LNK003 -- known -->",
        "---",
    ]
    P = [
        "TODO",
        "\\bTODO\\b",
        "(?m)^.",
        "\\A.",
        "(?s)TODO.*TODO",
        "https?://",
        "---",
        "title",
        "x\\.io",
        "[^ ]+TODO",
        "\\s+",
        "absent",
        "(?m)TODO$",
    ]

    def case(i):
        r = random.Random(seed * 100003 + i)
        d = tempfile.mkdtemp(prefix="g", dir=TMP)
        t = d + "/t"
        os.mkdir(t)
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null")
        try:
            files = {}
            for p in sel(
                r,
                [
                    "a.md",
                    "b.md",
                    "quiet/a.md",
                    "old/a.md",
                    "node_modules/a.md",
                    "pkg/x/node_modules/lib/a.md",
                    "pkg/node_modules",
                    "docs/build/a.md",
                    "build/a.md",
                    "my_node_modules/a.md",
                ],
                2,
            ):
                nl = r.choice(["\n", "\n", "\n", "\r\n"])
                b = ""
                if r.random() < 0.8:
                    b = (
                        r.choice(["", "", "\ufeff"])
                        + "---\n"
                        + "".join(
                            "%s: %s%s\n"
                            % (
                                r.choice(K),
                                r.choice(V),
                                r.choice(
                                    [
                                        "",
                                        "",
                                        " # TODO",
                                        " <!-- doclint-disable-next-line p -- x -->",
                                    ]
                                ),
                            )
                            for _ in range(r.randint(0, 5))
                        )
                        + r.choice(["---\n", "---\n", "---\n", "--- \n", "", ""])
                    )
                b += "\n".join(r.choice(L) for _ in range(r.randint(0, 9))) + "\n"
                files[p] = b.replace("\n", nl)
            tree(r, t, files)
            c = "[settings]\nignore_unmounted_file_urls = ['file://offline']\n"
            if r.random() < 0.5:
                c += (
                    "ignore_rules = "
                    + lst(sel(r, ["LNK003", "LNK", "FMT", "STR", "EXC001", "p"], 0, 3))
                    + "\n"
                )
            if r.random() < 0.3:
                c += "extend_ignore = " + lst(sel(r, ["docs/**", "pkg/**", "**/a.md"], 0, 2)) + "\n"
            c += "[settings.file_url_roots]\n'/repo' = '.'\n[[kinds]]\nname = 'quiet'\nfiles = ['quiet/**']\nignore_rules = ['LNK003']\n[[kinds]]\nname = 'old'\nfiles = ['old/**']\nscope = 'archive'\n"
            for k in range(r.randint(1, 3)):
                c += "[[rules.pattern]]\nid = 'p%s'\npattern = '%s'\n" % (
                    "" if k == 0 else k,
                    r.choice(P),
                )
                for key in [
                    "include_frontmatter",
                    "require",
                    "exclude_urls",
                    "exclude_code_blocks",
                    "exclude_inline_code",
                ]:
                    if r.random() < (0.8 if key[0] == "i" else 0.3):
                        c += "%s = %s\n" % (
                            key,
                            "true" if key[0] in "ir" and r.random() < 0.9 else "false",
                        )
            c += "[[rules.semantic]]\nid = 'tone'\nmode = 'doc'\ncriteria = { true = 'Bad.', false = 'Good.' }\n"
            if r.random() < 0.2:
                c += "[[rules.vocabulary]]\nid = 'v'\nterms = [{ prefer = 'to-do', avoid = ['TODO'] }]\n"
            open(d + "/c.toml", "w").write(c)
            a = ["check", t, "--config", d + "/c.toml"]
            return [
                same(a + x)
                for x in ([], ["--format", "json"], ["--summary"], ["--deny-warnings", "--no-semantic"])
            ]
        finally:
            shutil.rmtree(d, ignore_errors=True)

    return case


def unused_cases(seed):
    """`--unused-config`, `--explain`, and `rules` over random configs."""
    F = [
        "a.md",
        "b.md",
        "docs/index.md",
        "docs/a.md",
        "docs/draft.md",
        "docs/sub/x.md",
        "old/a.md",
        "old/index.md",
        "legal/a.md",
        "wiki/a.md",
        "wiki/b.md",
        "src/a.rs",
        "src/gen/a.rs",
        "pkg/one/README.md",
        "pkg/one/src/a.rs",
        "pkg/two/README.md",
        "target/a.md",
        "out/a.md",
        "vendor/lib/a.txt",
        "docs/a.mdx",
        "locked/a.md",
        "pkg/node_modules/x/a.md",
        "img.png",
        "tab\tname.md",
    ]
    G = [
        "docs/*.md",
        "docs/**",
        "docs",
        "doc/*.md",
        "old/**",
        "*.md",
        "./a.md",
        "**/*.md",
        "wiki/*.md",
        "src/**/*.rs",
        "src/gen/**",
        "src/*",
        "pkg/**",
        "pkg/*/README.md",
        "pkg/one/**",
        "legal/**",
        "target/**",
        "out/**",
        "vendor/**",
        "locked/**",
        "nothing/**",
        "docs/draft.md",
        "docs/d*.md",
        "**/a.md",
        "{a,b}.md",
        "**",
        "docs/a.md",
        "wiki/**",
        "**/node_modules/**",
        "img.png",
    ]
    BODY = [
        "# T\n",
        "[gone](gone.md)\n",
        "[x](docs/a.md)\n",
        "[x](/abs/x.md)\n",
        "[[a]]\n",
        "[[nope]]\n",
        "TODO old text\n",
        "`docs/gone.md` `in/x.md`\n",
        "[`docs/gone.md`](docs/gone.md)\n",
        "<!-- doclint-disable-next-line LNK001 -- known -->\n[x](gone.md)\n",
        "<!-- doclint-disable-next-line LNK003 -- known -->\n[x](file:///srv/x.md)\n",
        "#\n",
        "<br>x\n",
        "[r](one/README.md) [s](a.md)\n",
        "a\nlist\nb\n",
        "[h](wiki/a.html)\n",
        "[d](docs/)\n",
    ]
    CODES = [
        "ALL",
        "LNK",
        "LNK001",
        "LNK002",
        "LNK003",
        "LNK004",
        "STR",
        "STR001",
        "STR003",
        "FMT",
        "FMT001",
        "FMT002",
        "EXC001",
        "FRZ001",
        "KND",
        "KND001",
    ]
    CRIT = "criteria = { true = 'Bad.', false = 'Good.' }\n"

    def case(i):
        r = random.Random(seed * 100003 + i)
        d = tempfile.mkdtemp(prefix="g", dir=TMP)
        t = d + "/t"
        os.mkdir(t)
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null")
        locked = None
        try:
            files = {}
            for p in sel(r, F, 1, 14):
                b = "---\ntopic: %s\nstatus: x\n---\n" % r.choice("ab") if r.random() < 0.3 else ""
                files[p] = (
                    b + "".join(r.choice(BODY) + "\n" for _ in range(r.randint(0, 4)))
                    if p.endswith((".md", ".mdx"))
                    else "x"
                )
            if r.random() < 0.05:
                files["binary.md"] = b"\xff\xfe"
            tree(r, t, files)
            git = r.random() < 0.4
            if git:
                subprocess.run(["git", "init", "-q", t], env=env)
                open(t + "/.gitignore", "w").write(r.choice(["/out/\n", "*.rs\n", "old\n", ""]))
            ids = []
            body = ""
            globs = lambda lo=1, hi=3: lst(sel(r, G, lo, hi))
            kinds = ""

            def ign(ids):
                return (
                    "ignore_rules = "
                    + lst([r.choice(CODES + ids * 3) for _ in range(r.randint(1, 4))])
                    + "\n"
                )

            for k in range(r.randint(0, 4)):
                fam = r.choice(
                    [
                        "pattern",
                        "pattern",
                        "vocabulary",
                        "path_refs",
                        "registry",
                        "registry",
                        "generated",
                        "facts",
                        "semantic",
                        "semantic",
                    ]
                )
                id = r.choice(["p", "LNKx", "Srule", "q"]) + str(k)
                ids.append(id)
                body += "[[rules.%s]]\nid = '%s'\n" % (fam, id)
                if fam != "registry":
                    if r.random() < 0.6:
                        body += "files = " + globs() + "\n"
                    if r.random() < 0.2:
                        body += "exclude = " + globs(1, 2) + "\n"
                if fam == "pattern":
                    body += "pattern = '%s'\n" % r.choice(["TODO", "x", "zzz", "old"])
                    if r.random() < 0.3:
                        body += "only_new_text = true\n"
                if fam == "vocabulary":
                    body += "terms = [{ prefer = 'to-do', avoid = ['TODO', 'old text'] }]\n"
                if fam == "path_refs":
                    body += (
                        "prefix_roots = { "
                        + ", ".join(
                            "'%s' = '%s'" % x
                            for x in sel(
                                r,
                                [
                                    ("in/", "locked/pkg"),
                                    ("no/", "gone"),
                                    ("d/", "docs"),
                                    ("src/", "src/gen"),
                                    ("f/", "a.md"),
                                    ("out/", "out"),
                                    ("longer/", "vendor/lib"),
                                ],
                                0,
                                4,
                            )
                        )
                        + " }\n"
                    )
                    if r.random() < 0.5:
                        body += "ignore_paths = %s\n" % lst(
                            sel(r, ["docs/*.md", "in/**", "**", "docs/gone.md", "x/*", "locked/**"], 1, 4)
                        )
                        body += "check_dirs = %s\n" % r.choice(["true", "false"])
                if fam == "registry":
                    each = r.random() < 0.5
                    body += (
                        "index_glob = '%s'\n"
                        % r.choice(["pkg/*/README.md", "docs/index.md", "**/index.md", "none/*.md"])
                        if each
                        else "index = '%s'\n"
                        % r.choice(
                            ["docs/index.md", "old/index.md", "docs/absent.md", "a.md", "wiki/a.md"]
                        )
                    )
                    body += (
                        "source_dir_glob = '%s'\n" % r.choice(["src", "src/*", "*", "pkg/*"])
                        if r.random() < 0.3
                        else "source_glob = '%s'\n"
                        % r.choice(["*.md", "docs/*.md", "src/*.rs", "src/**/*.rs", "**/*.md"])
                    )
                    if r.random() < 0.3:
                        body += "exclude = " + globs(1, 2) + "\n"
                if fam == "generated":
                    body += "start_marker = 'a'\nend_marker = 'b'\n"
                    if r.random() < 0.7:
                        body += "source_glob = '%s'\n" % r.choice(
                            ["src/**/*.rs", "docs/*.md", "wiki/*"]
                        )
                if fam == "facts":
                    body += r.choice(
                        [
                            "require_inbound_from = ['wiki/*.md']\n",
                            "require_links_to = ['docs/**']\n",
                            "require_inbound_from = ['src/**', 'pkg/**']\n",
                            "forbid_links_to = ['old/**']\n",
                        ]
                    )
                if fam == "semantic":
                    m = r.choice(
                        ["doc", "diff", "linked_pair", "shared_entity_pair", "claim_citation"]
                    )
                    body += "mode = '%s'\n" % m + CRIT
                    if m == "shared_entity_pair":
                        body += "entity_field = 'topic'\n"
            for k in range(r.choice([0, 0, 1, 1, 2, 3])):
                kinds += "[[kinds]]\nname = '%s'\nfiles = %s\n" % (
                    "k%d" % k + r.choice(["", " x", "\\t"]),
                    globs(),
                )
                if r.random() < 0.2:
                    kinds += "exclude = " + globs(1, 2) + "\n"
                if r.random() < 0.4:
                    kinds += "scope = '%s'\n" % r.choice(["archive", "frozen", "live"])
                if r.random() < 0.5:
                    kinds += ign(ids)
                if r.random() < 0.2:
                    kinds += (
                        "select = "
                        + lst([r.choice(CODES + ids * 2) for _ in range(r.randint(1, 3))])
                        + "\n"
                    )
                if r.random() < 0.2:
                    kinds += "required_headings = ['T']\n"
                if r.random() < 0.2:
                    kinds += "[kinds.frontmatter]\nallow_unknown = false\nfields.status = { required = true }\n"
            c = "[settings]\n"
            if r.random() < 0.6:
                c += "extend_ignore = " + globs(1, 4) + "\n"
            if r.random() < 0.6:
                c += ign(ids)
            if r.random() < 0.2:
                c += (
                    "select = "
                    + lst([r.choice(CODES + ids * 2) for _ in range(r.randint(1, 4))])
                    + "\n"
                )
            if r.random() < 0.3:
                c += (
                    "include = "
                    + r.choice(
                        [
                            "['docs/**']",
                            "['docs/*.md', 'wiki/*.md']",
                            "['**/*.md', '**/*.txt']",
                            "['**/*.mdx']",
                        ]
                    )
                    + "\n"
                )
            if r.random() < 0.15:
                c += "ignore = " + globs(0, 2) + "\n"
            if r.random() < 0.3:
                c += "respect_gitignore = %s\n" % r.choice(["true", "false"])
            for s in [
                "link_extension_aliases = { '.html' = ['.md'] }",
                "link_fallback_extensions = ['.md']",
                "link_index_files = ['a.md']",
                "link_index_files = ['index.md']",
                "link_fallback_extensions = ['.mdx', '.rs']",
            ]:
                if r.random() < 0.08 and s.split(" ")[0] not in c:
                    c += s + "\n"
            open(d + "/c.toml", "w").write(c + kinds + body)
            if r.random() < 0.15 and os.path.isdir(t + "/locked"):
                locked = t + "/locked"
                os.chmod(locked, 0)
            a = ["check", t, "--config", d + "/c.toml"]
            res = [same(a + ["--unused-config"] + x, env) for x in ([], ["--format", "json"])] + [
                same(a + ["--explain", "--list-files"], env),
                same(["rules", "--config", d + "/c.toml"], env),
            ]
            if locked:
                os.chmod(locked, 0o755)
                locked = None
            return res
        finally:
            if locked:
                os.chmod(locked, 0o755)
            shutil.rmtree(d, ignore_errors=True)

    return case


GIT = "git -c user.name=a -c user.email=a@b "


def text_cases(seed):
    """Pattern rules limited to new text, over changed documents of every block syntax."""
    W = ["alpha", "Beta", "gamma.", "Delta!", "e.g.", "TODO", "todo?", "**Bold.**", "(paren.)", "v1.2", "`co de.`", "第一。第二！", "É.", "ß", "\"q.\"", "...", "[l](x.md).", "a_b", "–", "<br>", "x" * 90, "\u01c5.", "\u2028", "| p", "#", "##", ">", "-"]
    P = ["TODO", "[a-z]+\\.\\s+", "(?s).", "(?s)\\S+\\s+\\S+", "\\bBeta\\b", "(?s)gamma.*?Delta", "\\s+", "(?m)^.*$", "x{40}", "[.!?]", "^", "\\n", "(?s)^.+$"]

    def case(i):
        r = random.Random(seed * 100003 + i)
        d = tempfile.mkdtemp(prefix="g", dir=TMP)
        t = d + "/t"
        os.mkdir(t)
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null")

        def words(n=14):
            return r.choice([" ", " ", " ", "  "]).join(r.choice(W) for _ in range(r.randint(1, n)))

        def block():
            k = r.randrange(16)
            if k < 3:
                return "\n".join(words(8) for _ in range(r.randint(1, 3)))
            if k == 3:
                return r.choice(["# ", "## ", "### ", "#"]) + words(4) + r.choice(["", " #", " ##  ", "#"])
            if k == 4:
                return "\n".join(words(3) for _ in range(r.randint(1, 2))) + "\n" + r.choice(["---", "===", "-", "  ="])
            if k == 5:
                return "\n".join(r.choice(["- ", "* ", "+ ", "- [ ] ", "- [x] ", "  - ", "-"]) + words(5) for _ in range(r.randint(1, 4)))
            if k == 6:
                return r.choice(["\n", "\n\n"]).join("%d%s %s" % (n + 1, r.choice(".)"), words(5)) for n in range(r.randint(1, 3)))
            if k == 7:
                return "\n".join("> " + x for x in block().split("\n"))
            if k == 8:
                return "\n".join(r.choice([">", "> > ", ""]) + words(5) for _ in range(r.randint(1, 3)))
            if k == 9:
                return "| %s | %s |\n|---|:-:|\n" % (words(2), words(2)) + "\n".join("| %s | %s |" % (words(3), words(2)) for _ in range(r.randint(0, 2)))
            if k == 10:
                f = r.choice(["```", "~~~"])
                return "%s%s\n%s\n%s" % (f, r.choice(["", "sh"]), "\n".join(r.choice(["", "> ", "# "]) + words(3) for _ in range(r.randint(0, 3))), r.choice([f, f, ""]))
            if k == 11:
                return "\n".join("    " + words(3) for _ in range(r.randint(1, 3)))
            if k == 12:
                return "<!-- doclint-disable-next-line %s -- known -->\n%s" % (r.choice(["p0", "p1", "LNK001"]), words(5))
            if k == 13:
                return r.choice(["---", "***", "<div>\n%s\n</div>" % words(4), "[^1]: " + words(4), "<!-- %s -->" % words(3)])
            if k == 14:
                return "\n".join("  " + x for x in ("- " + words(3) + "\n" + block()).split("\n"))
            return words(30)

        def front():
            if r.random() < 0.6:
                return ""
            return "---\n" + "".join("%s: %s\n" % (k, r.choice(["x", "TODO y. Z", "'gamma. TODO'", "|\n  a. B\n  TODO"])) for k in sel(r, ["a", "b", "c"], 1)) + "---\n"

        def written(front, blocks, nl):
            return (front + "\n\n".join(blocks) + r.choice(["\n", ""])).replace("\n", nl)

        try:
            subprocess.run(["git", "init", "-q", t], env=env)
            old, new = {}, {}
            for p in sel(r, ["a.md", "b.md", "c d.md", "docs/é.md", "old/a.md"], 1, 4):
                nl, head = r.choice(["\n", "\n", "\r\n"]), front()
                blocks = [block() for _ in range(r.randint(0, 6))]
                old[p] = written(head, blocks, nl)
                later = [b if r.random() < 0.7 else r.choice([block(), b.replace(" ", "\n", 1), b.replace("TODO", "Beta"), b + " TODO it."]) for b in blocks]
                r.random() < 0.3 and r.shuffle(later)
                later += [block() for _ in range(r.randint(0, 2))]
                new[p] = written(head if r.random() < 0.7 else front(), later, nl)
            tree(r, t, old)
            if r.random() < 0.1:
                open(t + "/bin.md", "wb").write(b"\xff TODO.\n")
                new["bin.md"] = "TODO. More.\n"
            subprocess.run("git add -A && %s commit -qm x --allow-empty" % GIT, shell=True, cwd=t, env=env, check=True)
            for p in list(new):
                if r.random() < 0.15:
                    os.path.exists(t + "/" + p) and os.remove(t + "/" + p)
                    new["moved.md"] = new.pop(p)
            tree(r, t, new)
            if r.random() < 0.5:
                subprocess.run("git add -A && %s commit -qm y --allow-empty" % GIT, shell=True, cwd=t, env=env, check=True)
                base = "HEAD~1"
            else:
                base = "HEAD"
            c = "[[kinds]]\nname = 'old'\nfiles = ['old/**']\nscope = 'archive'\n"
            for k in range(r.randint(1, 3)):
                c += "[[rules.pattern]]\nid = 'p%d'\npattern = '%s'\nonly_new_text = true\n" % (k, r.choice(P))
                for key in ["include_frontmatter", "exclude_urls", "exclude_code_blocks", "exclude_inline_code"]:
                    if r.random() < 0.5:
                        c += "%s = %s\n" % (key, r.choice(["true", "false"]))
                if r.random() < 0.3:
                    c += "message = 'Own words%s'\n" % r.choice(["", ".", ":", " . "])
                if r.random() < 0.2:
                    c += "files = ['docs/**', 'a.md']\n"
            open(d + "/c.toml", "w").write(c)
            a = ["check", t, "--config", d + "/c.toml"]
            b = a + ["--diff-base", base]
            return [same(x, env) for x in (b, b + ["--format", "json"], b + ["--file", next(iter(new))], a, a + ["--explain"])]
        finally:
            shutil.rmtree(d, ignore_errors=True)

    return case


def ref_cases(seed):
    """Path references in command lines, exempted ones, and shorthands that would resolve one."""
    DIRS = ["pkg/app/src", "pkg/app/src/ui", "pkg/lib/src", "data/run/clean-v3/x", "data/run", "docs", "docs/src", "src", "org", "bin"]
    N = ["a.rs", "b.md", "tool", "x.json", "c d.md", "é.md", "run.sh", "tool.1"]

    def case(i):
        r = random.Random(seed * 100003 + i)
        d = tempfile.mkdtemp(prefix="g", dir=TMP)
        t = d + "/t"
        os.mkdir(t)
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null")
        try:
            files = {r.choice(DIRS) + "/" + r.choice(N): "x\n" for _ in range(r.randint(3, 14))}

            def ref():
                p = r.choice(list(files)) if r.random() < 0.6 else r.choice(DIRS) + "/" + r.choice(N)
                if r.random() < 0.6:
                    p = p.split("/", r.randint(1, 3))[-1]
                if r.random() < 0.2:
                    p = p.rsplit("/", 1)[0] + r.choice(["", "/"])
                p = r.choice(["", "", "", "", "./", "../", "@s/", "@"]) + p + r.choice(["", "", "", "", ":12", "#top", "/", "/.", "/.."])
                return p

            def word():
                return r.choice(["%s", "%s", "@%s", "--config=%s", "--data=@%s", "KEY=%s", "--set=k=%s", "-c=%s", "@./%s", "@../%s"]) % ref()

            for p in sel(r, ["m.md", "docs/n.md", "pkg/app/o.md", "org/q.md"], 1):
                body = "".join(
                    r.choice(["`%s` text\n\n", "[`%s`](docs/b.md)\n\n", "```sh paths\nrun %s\n```\n\n", "<!-- doclint-disable-next-line refs -- known -->\n`%s`\n\n"]) % (word() if r.random() < 0.6 else ref())
                    for _ in range(r.randint(1, 10))
                )
                files[p] = body
            tree(r, t, files)
            if r.random() < 0.5:
                subprocess.run(["git", "init", "-q", t], env=env)
                open(t + "/.gitignore", "w").write("".join(x + "\n" for x in sel(r, ["bin", "*.json", "data/", "/src", "tool"], 0, 2)))
            if r.random() < 0.1:
                os.symlink("loop", t + "/loop")  # looking anything up below it fails
                open(t + "/loop.md", "w").write("`loop/x.sh` `loop/x`\n\n```paths\n@loop/x.sh\n```\n")
            if r.random() < 0.05:
                env["PATH"] = "/nowhere"
            c = "".join("%s\n" % x for x in sel(r, ["[settings]\nlink_index_files = ['b.md']"], 0))
            for k in range(r.randint(1, 2)):
                c += "[[rules.path_refs]]\nid = 'refs%s'\n" % ("" if k == 0 else k)
                for key in ["check_dirs", "doc_relative"]:
                    c += "%s = %s\n" % (key, r.choice(["true", "false"]))
                c += "fenced_flags = ['paths']\n" if r.random() < 0.8 else ""
                c += "ignore_paths = %s\n" % lst(sel(r, ["src/**", "**/*.rs", "ui/*", "@s/**", "../**", "org/*", "clean-v3/**", "docs/", "nothing/x", "loop/*", "**"], 0, 4))
                c += "remedy = 'Ask.'\n" if r.random() < 0.1 else ""
                c += "[rules.path_refs.prefix_roots]\n'@s' = 'pkg/app/src'\n" if r.random() < 0.5 else ""
            open(d + "/c.toml", "w").write(c)
            a = ["check", t, "--config", d + "/c.toml"]
            return [same(a + x, env) for x in ([], ["--format", "json"], ["--unused-config"], ["--explain"])]
        finally:
            shutil.rmtree(d, ignore_errors=True)

    return case


CATALOG = {
    "data": [
        {"id": "m/free", "architecture": {"output_modalities": ["decisions"]}, "pricing": {"prompt": "0", "completion": "0"}},
        {"id": "m/paid", "context_length": 1000, "architecture": {"output_modalities": ["decisions"]}, "pricing": {"prompt": "0.000001", "completion": "0.000002", "request": "0.0001"}},
        {"id": "m/unbounded", "architecture": {"output_modalities": ["decisions"]}, "pricing": {"prompt": "0.000001", "completion": "0"}},
    ]
}


class Decider(http.server.BaseHTTPRequestHandler):
    """Answers by a hash of the request, so both builds hear the same, and logs what it was asked."""

    def log_message(self, *_):
        pass

    def answer(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.log.append(self.path)
        self.answer(200, CATALOG)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.log.append(json.dumps(body, sort_keys=True))
        h = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).digest()
        if h[0] < 4:
            return self.answer(503, {})
        noul = [0.5, 0.75, 0.9, 1, 0.123456789, 0.49, 0][h[1] % 7]
        self.answer(200, {"answers": {"defect": {"type": "noul", "noul": noul}}, "usage": {"input_tokens": 10 + h[2], "output_tokens": 1}})


def semantic_cases(seed):
    """Tier 3 runs against a decision server that both builds ask the same questions."""
    TEXT = ["Text.\n", "TODO it.\n", "[a](a.md)\n", "[b](b.md) and [c](docs/c.md).\n", "- Claim one [b](b.md).\n- Two.\n", "[up](../a.md)\n", "# H\n", "> \"Quote\".\n", "[[b]] [[c]]\n"]

    def case(i):
        r = random.Random(seed * 100003 + i)
        d = tempfile.mkdtemp(prefix="g", dir=TMP)
        t = d + "/t"
        os.mkdir(t)
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", NO_PROXY="*", XDG_CONFIG_HOME=d + "/none")
        env.pop("OPENROUTER_API_KEY", None)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Decider)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def both(args):
            found = []
            for binary in (RUST, BLOOD):
                server.log = []
                if not kept:
                    shutil.rmtree(t + "/.doclint", ignore_errors=True)
                code, out, err = run(binary, args, env)
                cache = t + "/.doclint/cache/decisions.jsonl"
                entries = open(cache, "rb").read() if os.path.isfile(cache) else b""
                found.append((code, out, err + "\n".join(server.log).encode() + b"\n" + entries))
            return same(args, runs=found)

        try:
            subprocess.run(["git", "init", "-q", t], env=env)

            def doc():
                head = "---\nteam: %s\n---\n" % r.choice(["x", "y", "[x, y]"]) if r.random() < 0.7 else ""
                return head + "\n".join(r.choice(TEXT) for _ in range(r.randint(1, 5)))

            files = {p: doc() for p in sel(r, ["a.md", "b.md", "docs/c.md", "docs/d.md", "old/e.md"], 2)}
            tree(r, t, files)
            subprocess.run("git add -A && %s commit -qm x" % GIT, shell=True, cwd=t, env=env, check=True)
            tree(r, t, {p: r.choice([doc(), files[p] + "\nAdded one.\nAdded two.\n\nThree.\nFour.\n" + r.choice(["", "Five.\n"])]) for p in sel(r, list(files), 0, 2)})
            kept = r.random() < 0.05
            if kept:
                os.mkdir(d + "/elsewhere")
                os.symlink(d + "/elsewhere", t + "/.doclint")
            if r.random() < 0.05:
                open(d + "/secret.md", "w").write("Secret.\n")
                os.symlink("../secret.md", t + "/link.md")
            model = lambda: r.choice(["m/free"] * 12 + ["m/paid"] * 12 + ["m/unbounded", "m/none", "bad id"])
            c = "min_version = '%s'\n" % r.choice(["0.3", "0.3.1", "0.1", "0.4", "9", "x"]) if r.random() < 0.05 else ""
            if r.random() < 0.7:
                c += "[settings.semantic]\n"
                c += "enabled = %s\n" % r.choice(["true", "true", "false"]) if r.random() < 0.8 else ""
                c += "model = '%s'\n" % model() if r.random() < 0.7 else ""
                c += "max_cost = '%s'\n" % r.choice(["0.01", "0.0035", "1", "1", "1"] if r.random() < 0.95 else ["0", "x"]) if r.random() < 0.9 else ""
            c += "[[kinds]]\nname = 'old'\nfiles = ['old/**']\nscope = 'archive'\n"
            c += "[[rules.pattern]]\nid = 'todo'\npattern = 'TODO'\nseverity = 'warning'\n" if r.random() < 0.4 else ""
            ids = []
            for m in sel(r, ["doc", "diff", "linked_pair", "shared_entity_pair", "claim_citation"], 1, 3):
                ids.append(m)
                c += "[[rules.semantic]]\nid = '%s'\nmode = '%s'\ncriteria = { true = 'Bad.', false = 'Good.' }\n" % (m, m)
                c += "entity_field = 'team'\n" if m == "shared_entity_pair" else ""
                c += "model = '%s'\n" % model() if r.random() < 0.3 else ""
                c += "message = 'Own text.'\n" if r.random() < 0.3 else ""
                c += "severity = 'warning'\n" if r.random() < 0.3 else ""
                c += "files = ['docs/**']\n" if r.random() < 0.2 else ""
            open(d + "/c.toml", "w").write(c)
            flags = ["--endpoint", "http://127.0.0.1:%d" % server.server_port] if r.random() < 0.97 else []
            flags += ["--model", model()] if r.random() < 0.5 else []
            flags += ["--max-cost=" + r.choice(["0.01", "1", "1", "1", "0.004"] if r.random() < 0.95 else ["0", "-1"])] if r.random() < 0.6 else []
            base = ["--diff-base", "HEAD"]
            a = ["check", t, "--config", d + "/c.toml"]
            some = sorted(files)
            rubric = ["lint-rubric", t, "--config", d + "/c.toml", "--rule", r.choice(ids), "--pass", some[0], "--fail", some[1]] + flags
            if not flags:
                return [both(a + x) for x in (["--no-semantic"], ["--explain"] + base)]
            on = r.choice([["--semantic"], ["--semantic"], []])
            return [
                both(x)
                for x in (
                    a + on + flags,
                    a + on + flags + base + ["--format", "json"],
                    a + on + flags + base,
                    a + base + ["--no-semantic"],
                    a + base + ["--explain", "--list-files"] + on,
                    a + ["--explain"] + r.choice([[], ["--no-semantic"]]),
                    rubric + r.choice([[], base, ["--format", "json"]]),
                )
            ]
        finally:
            server.shutdown()
            server.server_close()
            shutil.rmtree(d, ignore_errors=True)

    return case


def main():
    failed = False
    families = {
        "git": git_cases,
        "features": feature_cases,
        "unused": unused_cases,
        "new text": text_cases,
        "references": ref_cases,
        "semantic": semantic_cases,
    }
    try:
        # A case mostly waits for its two processes, so one worker per processor keeps them busy.
        with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
            pending = {name: pool.map(make(SEED), range(CASES)) for name, make in families.items()}
            for name, cases in pending.items():
                results = [r for rs in cases for r in rs]
                differ = [r for r in results if r]
                print(f"{name}: {len(results)} runs, {len(differ)} differ", flush=True)
                for line in differ[:5]:
                    print("  ", line)
                failed = failed or bool(differ)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(failed)


main()
