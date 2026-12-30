# doclint in Blood

[doclint](https://github.com/dylanfetch/doclint), a Markdown linter and typechecker for code repositories and Obsidian vaults, written in [Blood](https://blood-lang.org/). Its README explains the commands and the config, which are the same here.

The Rust build is the reference: for the same documents and config, both must report the same bytes and exit with the same status. This build is experimental, and Blood is still pre-alpha, so use the Rust build for real work.

## Build and test

You need the Blood 0.0.26 toolchain and Clang 16 or newer.

```sh
blood pkg fetch
blood check && blood test
blood build -o ./doclint
```

`blood test` skips code that no test reaches, so it can pass while `blood check` fails. Run both.

`scripts/parity.sh` compares `./doclint` with the Rust build. It downloads and builds the Rust source, runs its command-line tests on the Blood binary, and then runs both binaries on random input. The semantic checks among these ask a local stand-in for the decision server, so nothing leaves the machine. After you port a newer change from the Rust build, raise `REV` in that script.

## Design

The commands, messages, and output are those of the Rust build. The inside is written for Blood.

- **A rule can only judge.** `rules.lint` is the whole offline linter. Its `needs` name four services: `Sources` reads a document, `Paths` says what a path is, `Ignores` says whether Git ignores one, and `Tasks` runs work in parallel. A rule that opens a file or starts a program does not compile. What `only_new_text` compares with, the earlier texts of the changed documents, is handed to `rules.lint` as a value.
- **One wiring point.** `cli/run.blood` provides the layers that use the disk and Git. Tests provide the `Listed` layers instead, so `rules/lint_tests.blood` lints texts that never touch a disk.
- **Enums hold the vocabulary.** A variant of `BuiltinRule` carries its tier, scope, and default severity as an attribute, and its comment is the summary users read. `core/derive.blood` builds the rule registry, the config vocabularies, and the schema text from them.
- **Text is lent.** The helpers in `core/text.blood` and the parts of a `RepoPath` are views. Only what is kept is copied.
- **The walk is shared out.** Workers list directories side by side and return their files already in path order (`workspace/selection.blood`).
- **Git is asked in batches.** The link rules announce their questions, and so do the rules on path references. `Ignores.Git` puts each batch to one `git check-ignore`. Another process answers the few questions that nobody could announce. A run without questions starts none, and no question is asked twice.

## Layout

Paths that start with `src/`, here and in the code, name files of the Rust build.

| Directory | Namespace | Holds | Rust source |
| --- | --- | --- | --- |
| `core/` | `doclint`, `doclint.text` | Findings, paths, enums, and their derivers | `src/diagnostic.rs`, `src/link_url.rs`, `src/rules/mod.rs`, `src/config/enums.rs` |
| `config/` | `doclint.config` | Config parsing and the compiled policy | `src/config/` |
| `cmark/` | `doclint.cmark` | CommonMark parser | the parts of `pulldown-cmark` 0.13 that doclint enables |
| `markdown/` | `doclint.markdown` | Anchors, wikilinks, frontmatter, claims | `src/markdown/` |
| `git/` | `doclint.git` | The `Ignores` service, diffs, and other `git` runs | `src/git/` |
| `workspace/` | `doclint.workspace` | The `Sources` and `Paths` services, the walk, the index, and link resolution | `src/workspace/` |
| `rules/` | `doclint.rules` | The rules and the linter that runs them | `src/rules/` |
| `semantic/` | `doclint.semantic` | Checks that ask a model | `src/semantic/` |
| `cli/` | `doclint.cli` | The commands, their reports, and `--unused-config` | `src/main.rs`, `src/native.rs`, `src/unused_config.rs`, `src/init.rs` |

## Known differences

- **Not ported:** the in-memory Rust library, its WebAssembly adapter, and builds with fewer features.
- **Command line:** `std.cli` words help and usage errors its own way, also in the `error` object that `--format json` prints. It also takes the word after an option as its value even when that word starts with `-`, and accepts an on/off flag that is given twice.
- **`.gitignore`:** the `walk` package skips a line it cannot read, as Git does. The Rust build stops with an error.
- **Requests need `sh`, `dd`, `curl`, and `/dev/fd`.** Semantic checks, `models`, and `auth login` stop before sending anything if one is missing. `curl` applies its own certificates and proxy settings.
- **`--version`** prints the version without a commit.
- **Malformed TOML, regexes, and YAML** can be worded differently. YAML that breaks the indentation rules in ways `saphyr` tolerates is an error here. A few rare spellings of tagged and empty keys are judged differently ([#1](https://github.com/dylanfetch/doclint-blood/issues/1)).
- **A path that the disk refuses to examine** costs only itself its Git hint. The Rust build drops the hint for every missing link of the run.
- **Two failures in one run**, such as Git and the disk, may be reported in another order: the first one ends the run.
- **Names that are not UTF-8:** an empty directory with such a name is an error here, and so is such a ROOT or `--file`.

## Writing code here

- **Blood first.** Use `std` or one of Blood's packages before writing a helper. `config/glob.blood` is an exception: `walk.Glob` reads a malformed pattern as plain text, and a config error must be reported.
- **Same behavior.** Keep messages, remedies, ordering, and identities byte for byte, except for the known differences above.
- **Ask for the least.** Take the narrowest service that answers the question, not `std.sys.Fs` or `std.sys.Host`. Add an operation to a service only when a rule needs a new question answered.
- **Lend, then keep.** A function that hands back part of its text takes `view str` and returns `view str`. Write `.to_owned()` where the text is stored: `.clone()` of a lent text is still lent.
- **Compare bytes, cut text.** Slicing a `str` inside a character stops the program. Order and search through `[u8]`, and cut at an offset that a search returned.
- **A new enum value is one edit.** Add the variant with its comment and attribute, and the schema, `doclint rules`, and the parser follow.
- **Names.** Rust `Type::method` becomes `Type.method`, in the namespace of its module. A child namespace does not see its parent's names: write `doclint.RepoPath`. A `priv fn` is visible in its whole namespace, a `priv fn Type.method` only in its file.
- **`blood lint`** suggests current idioms. Its advice is optional.
- **Claude Code** loads the Blood skill from `.claude/skills/blood`, an unmodified copy of [`skills/blood`](https://github.com/anomalyco/blood/tree/dev/skills/blood) in the Blood repository. Replace the whole directory to update it.

Code ported from other projects is listed in `THIRD_PARTY_LICENSES`.
