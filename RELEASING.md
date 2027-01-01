# Releasing a series and getting its DOI

Each blog series is released on its own: a git tag names the series and its version, continuous integration checks
that series, and Zenodo archives it under a DOI. This guide covers the one-time setup, the first release of a series,
every later release, what happens at each stage, and what to do when something goes wrong.

Two kinds of DOI come out of it, and they are used for different things:

- A **version DOI** names one release, such as `adoption-mechanics-v1.1`, and never changes. Cite it where a post
  quotes numbers, because it pins them.
- A **concept DOI** names the series' record as a whole and always resolves to its latest release. Use it for
  links that should keep working after the next release, such as the DOI badge on a post.

Adoption Mechanics, for example, has the concept DOI
[10.5281/zenodo.24702863](https://doi.org/10.5281/zenodo.24702863) and the version DOI
[10.5281/zenodo.24702864](https://doi.org/10.5281/zenodo.24702864) for v1.1.

## One-time setup

These settings live in GitHub and Zenodo, not in the repository, so they are made by hand once.

**1. A Zenodo token.** On [zenodo.org](https://zenodo.org), log in, open **Account → Applications → Personal access
tokens → New token**, give it a name, and tick the scopes `deposit:write` and `deposit:actions`. Copy the token;
Zenodo shows it once. For trial runs, make a second token the same way on
[sandbox.zenodo.org](https://sandbox.zenodo.org), Zenodo's test site, which has its own accounts.

**2. GitHub secrets.** In this repository, open **Settings → Secrets and variables → Actions → Secrets → New
repository secret**, and add:

| Secret | Value |
|---|---|
| `ZENODO_TOKEN` | the zenodo.org token |
| `ZENODO_SANDBOX_TOKEN` | the sandbox.zenodo.org token |

**3. The GitHub variable.** On the same page, under **Variables → New repository variable**, add `ZENODO_TARGET`.
Set it to `zenodo`, exactly and in lowercase, to publish release tags on zenodo.org. Any other value, or none, sends
release tags to the sandbox, which is the safe default.

**4. Zenodo's GitHub switch off.** On zenodo.org, open **Account → GitHub** and make sure this repository is
switched **off**. Zenodo's own integration archives the whole repository on every GitHub release; this repository
archives one series at a time instead, and the two would produce duplicate records.

## A series' first release

A series needs two things before it can be released.

**A `zenodo` block in its `experiment.json`.** It holds the record's metadata:

```json
"zenodo": {
  "description": "<p>What the experiment is and what it measures, in a paragraph or two of HTML.</p>",
  "creators": [{"name": "Polyulya, Yuriy"}],
  "keywords": ["reproducibility", "simulation"],
  "license": "Apache-2.0"
}
```

The title and the links to the posts come from the manifest's `title` and `posts`; the version comes from the tag.

**A `RELEASE_NOTES.md` at the top of its folder.** One section per release, newest first, each headed
`## v<major>.<minor> (YYYY-MM-DD)`. A `## Unreleased` section may collect notes in progress. The section of the
tagged version becomes the Zenodo version's notes, so write it for a reader of the record: what the release
contains, or what changed and which numbers moved. You do not write the commands that reproduce it: the release tool
appends a **Reproduce** section to every version's notes, with the exact commands for that version, from its archive
and from the repository at its tag:

```bash
unzip adoption-mechanics-v1.1.zip
cd adoption-mechanics-v1.1
python3 adoption-mechanics/reproduce.py --check                      # every result, byte for byte: prints "identical"
PYTHONHASHSEED=1 python3 adoption-mechanics/reproduce.py --check     # the same under a second hash seed
python3 adoption-mechanics/reproduce.py --simulation                 # the simulation tests: prints "tests: N pass"
python3 adoption-mechanics/reproduce.py --figures --check            # every figure: prints "figures identical"
```

followed by `git clone`, `git checkout <tag>` and the same check, so every version on Zenodo says how to rerun it.

```markdown
# Release notes

## v1.0 (2026-12-15)

The experiment behind the four posts of the series, as published.

- What it models and what it measures.
- How many result sections, tests, figures and falsification criteria.
```

Then release it as below. The first release creates the series' record; its run summary prints the record id, which
goes into the `zenodo` block as `"record_id": <id>` so that every later release becomes a new version of the same
record, under the same concept DOI.

## Releasing a version

**1. Write the notes.** Changes made since the last release collect under `## Unreleased` in the series'
`RELEASE_NOTES.md` and under the series' heading in the `## Unreleased` part of the repository's
[`CHANGELOG.md`](CHANGELOG.md). To release, rename the first to the version's section,
`## v<major>.<minor> (YYYY-MM-DD)` with the day of the tag, and move the second under a new
`## <slug>-v<major>.<minor> (YYYY-MM-DD)` heading. A published release
changes only by such dated entries ([CONVENTIONS.md](CONVENTIONS.md), section 7): say what changed, why, and which
numbers moved.

**2. Run the full check locally.** Continuous integration validates the code and runs no simulation, so the series'
simulation tests and its byte-for-byte reproduction under both hash seeds run here, and must pass before the tag:

```bash
python3 tools/check_all.py --full --tag adoption-mechanics-v1.2       # the tools and this series' checks, simulations included
python3 tools/zenodo_release.py adoption-mechanics-v1.2 --build-only   # build the archive and check it on its own
```

The full check takes under an hour for Adoption Mechanics and many hours for Seam-Aware Architecture.

**3. Commit and push.**

```bash
git add -A && git commit -m "Release notes for adoption-mechanics-v1.2"
git push origin main
```

A push to `main` runs the fast checks of every series and publishes nothing.

**4. Tag the version and push the tag.** The tag is `<slug>-v<major>.<minor>`: the series' folder name, then `-v`,
then two numbers. Raise the minor number for corrections and additions that keep the series' claims, and the major
number when a claim or the model changes.

```bash
git tag -a adoption-mechanics-v1.2 -m "Adoption Mechanics v1.2: <one line on what changed>"
git push origin adoption-mechanics-v1.2
```

The tag must point at the commit that holds the notes, so tag after pushing that commit. Other tag names, such as
`v2`, run the checks of every series and publish nothing.

## What happens after the tag is pushed

The tag starts the **checks** workflow, [`.github/workflows/checks.yml`](.github/workflows/checks.yml). Its jobs run in
this order, and nothing is published unless every check passes:

| Stage | Runs on | What it does | Time on GitHub's runners |
|---|---|---|---|
| **fast** | Python 3.10, 3.11, 3.12, 3.13 and 3.14, side by side | the tools' tests, the repository checks (layout, compile, lint), then only the tagged series' tests less its simulation tests, docs and figures | a few minutes |
| **lint** | one runner | ruff at the pinned version | under a minute |
| **release tag?** | one runner | asks the release tool whether the tag is a release tag `<slug>-v<major>.<minor>` (`zenodo_release.py --is-release-tag`); any other tag is checked and never archived | under a minute |
| **archive** | one runner, after the three above pass, for a release tag only | builds, checks and publishes the archive, through [`.github/workflows/zenodo.yml`](.github/workflows/zenodo.yml), which receives only the two Zenodo tokens | about 2 minutes |

The archive stage runs [`tools/zenodo_release.py`](tools/zenodo_release.py), which:

1. **Reads the notes.** It finds the version's section in the series' `RELEASE_NOTES.md`. Without one, it stops
   before building anything.
2. **Finds the tools the series needs.** It reads the imports of every Python file in the series' folder and takes
   the modules of `tools/` they import, then what those import in turn. A module the folder defines itself takes
   precedence over a tool of the same name. For each series today this is `harness.py`, `results.py`, `svg.py` and `cli.py`.
3. **Builds the archive** `<slug>-v<major>.<minor>.zip`: the folder's files that git tracks, the tools it needs, the
   `LICENSE`, and a generated `README.md` and `CITATION.cff` for the series. Nothing from another series. The zip is
   the same bytes every time it is built from the same commit.
4. **Checks it on its own.** It unpacks the zip into an empty directory and runs the series' tests, less its
   simulation tests, and its figure check there. This proves nothing the series needs lives outside the archive.
5. **Publishes it** through Zenodo's API, on zenodo.org when `ZENODO_TARGET` is `zenodo` and on the sandbox
   otherwise: a new record for a series' first release, or a new version of the record named by `record_id`. It
   uploads the zip, sets the metadata and the version's notes, with the Reproduce commands appended, and publishes.
   Before it creates anything, it lists every deposition of the account and stops if this version is already
   there, published or as a draft, or if the series already has a record but its `experiment.json` has no
   `record_id`. A second run of the same tag therefore fails instead of minting a second DOI.

The run keeps the zip as a downloadable artifact, and the archive job's summary shows the record id, the DOI and the
concept DOI. Its log ends with a line such as:

```
published on https://zenodo.org: record 24702864, DOI 10.5281/zenodo.24702864, concept DOI 10.5281/zenodo.24702863
```

A DOI that starts with `10.5072` comes from the sandbox and works only there.

## After the release

1. **The first release of a series only:** add `"record_id": <id>` to its `zenodo` block in `experiment.json`, so the
   next release becomes a version of this record.
2. **Record the DOIs.** In `experiment.json`, set `release` to the tag, the DOI and the concept DOI. Then cite them
   in every place below. [`tools/check_repo.py`](tools/check_repo.py) fails until the release section of
   `RELEASE_NOTES.md`, the series README (tag, version DOI and concept DOI), the README's Citing table row (tag and
   version DOI) and [`CITATION.cff`](CITATION.cff) (both DOIs) all name the release `experiment.json` records.
3. **Update the blog.** Each post of the series carries `series_doi` in its front matter, which draws the DOI badge
   beside the repository link; set it to the concept DOI, so it follows every release. Where a post cites the release
   whose numbers it quotes, cite the version DOI and the tag. In the blog's checkout,
   `python3 -m unittest discover -s tools/tests` fails while a post still cites a Zenodo DOI that is neither of the
   two `experiment.json` records.

Commit these, push the experiments repository first, then the blog with its updated `experiments` pointer.

## Trying a release on the sandbox

With `ZENODO_TARGET` unset or set to anything but `zenodo`, a release tag goes through every stage and publishes on
sandbox.zenodo.org. Its record shows exactly what the real one will: the files, the metadata and the notes. A sandbox
record never reaches zenodo.org, and a later real release under the same tag is unaffected by it.

## Publishing a tag by hand

A tag that has already passed its checks can be published without running them again. Open **Actions → zenodo → Run
workflow**, enter the tag, choose the target, `sandbox` or `zenodo`, and run it. The target chosen here overrides the
`ZENODO_TARGET` variable. This is the way to publish to zenodo.org a tag that went to the sandbox, or to retry after a
failure in the publish step. Do not start it while the tag's own checks run is still going: that run publishes the
same tag when its checks finish, a few minutes after the push. Whichever run reaches Zenodo second stops.

## When something goes wrong

**The checks fail.** Nothing is published. Fix the cause, commit and push, then move the tag to the new commit, which
is safe because the tag was never published:

```bash
git push origin :refs/tags/adoption-mechanics-v1.2    # delete it on GitHub
git tag -d adoption-mechanics-v1.2                    # and locally
git tag -a adoption-mechanics-v1.2 -m "..."           # on the new commit
git push origin adoption-mechanics-v1.2
```

**The run stopped for missing notes.** Add the version's section to `RELEASE_NOTES.md`, commit, push, and move the tag
as above.

**The record went to the sandbox.** `ZENODO_TARGET` was not exactly `zenodo`. Publish the same tag by hand with the
target `zenodo`; no need to rerun the checks.

**The publish step failed.** If Zenodo created the record but the run stopped before publishing it, an unpublished
draft is left under **Uploads** on Zenodo, visible only to its owner; delete it there. A 401 or 403 means a missing
token, a token from the wrong site, or missing scopes. Then publish the tag by hand.

**A published release has a mistake.** Published versions cannot be changed or deleted, and their DOIs stay valid.
Fix it in a new version: write a dated entry in `RELEASE_NOTES.md` and the CHANGELOG saying what was wrong and which
numbers moved, and release `v<major>.<minor + 1>`. The concept DOI then resolves to the corrected version.

**The run stopped because the version is already on Zenodo.** Another run published it first; the message names its
DOI. Nothing was created. If an unpublished draft of the version is named instead, publish or delete it on Zenodo.

**The run stopped because the series has a record but no `record_id`.** Add the `record_id` the message points to
in the `zenodo` block of `experiment.json`, commit, push, move the tag, and run again; the release then becomes a new
version of that record instead of a record of its own.

**Two records of one version.** Before the duplicate check existed, a manual run and the tag's checks run each
published `correct-in-isolation-v1.0`, as records 24805569 and 24808325 with the same bytes. The series references
the later one; only Zenodo's support can remove the other.

**A tag pushed by mistake.** If it has not been published, delete it as above. If it has, release the next version
with a note; do not reuse a published version's tag.

## Where each part lives

| Part | File |
|---|---|
| The release tool | [`tools/zenodo_release.py`](tools/zenodo_release.py), tested in [`tools/tests/test_zenodo_release.py`](tools/tests/test_zenodo_release.py) |
| The scoping of a tag's checks | [`tools/check_all.py`](tools/check_all.py) `--tag`, `--only`, `--seed`, `--full` |
| The checks and the release sequence | [`.github/workflows/checks.yml`](.github/workflows/checks.yml) |
| The archive and publish job | [`.github/workflows/zenodo.yml`](.github/workflows/zenodo.yml) |
| A series' record metadata | the `zenodo` block of its `experiment.json` |
| A series' release notes | its `RELEASE_NOTES.md` |
| The rules a release follows | [`CONVENTIONS.md`](CONVENTIONS.md), section 7 |
