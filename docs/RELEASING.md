# Releasing Perfboard Studio

Seven steps, in this order. `tests/test_version.py` enforces the parts that can be
enforced, so a half-done release fails the suite rather than shipping.

## The scheme

`MAJOR.MINOR.PATCH`, [SemVer](https://semver.org/spec/v2.0.0.html), with the pre-1.0
convention that **a minor bump is where breaking changes land**. While the major version
is 0:

| Bump | When |
|---|---|
| **minor** (`0.3.0` → `0.4.0`) | new capability, or anything that breaks a document, a command payload, an MCP tool signature or the CLI |
| **patch** (`0.4.0` → `0.4.1`) | fixes and internals only, nothing a caller can see |
| **major** (`0.x` → `1.0.0`) | once M7 ships and the `.perf` format, the command names and the MCP tool surface are committed to |

Between releases the version carries a `.devN` suffix — `0.4.0.dev0` means "0.4.0 is
being built and has not shipped". The suffix is what tells `test_version.py` to expect
an open `## [Unreleased]` section instead of a closed one.

The `.perf` **document format version** is separate and lives in `model.py`. Bump it
only when an older file needs migrating in order to load, and write the migration in the
same commit. It is at 1.

## Releasing

**1. Close the changelog section.** In `CHANGELOG.md`, rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD`
using today's real date, and add a fresh empty `## [Unreleased]` above it. Update the
link definitions at the bottom of the file.

**2. Bump the version.** In `src/perfboard_studio/version.py`, drop the `.devN` suffix:

```python
__version__ = "0.4.0"
```

Then re-record the two workflow GIFs the READMEs open with, and the stills `docs/FIRST_BOARD.md`
walks through, so the version Home shows in their first frame is the release and not a `.dev`
build, and so the stills show the window as this release has it (Pillow needed; on Windows, for
the font):
`python tools/make_workflow_demo.py && python tools/make_workflow_demo.py --lang tr && python tools/make_workflow_demo.py --stills docs/images/first-board`.
The stills come out named by step (`01-home.png`, `done-route.png`, ...), and the page uses
`1-home.png` to `7-overview.png`: copy them over by hand, and re-read the page's numbers (steps,
phases, checks) against the new guide.

**3. Verify, commit and push. No tag yet.**

```sh
pytest                       # test_version.py checks steps 1 and 2 agree
mypy --strict src             # `src` ONLY -- see CONTRIBUTING.md
ruff check src tests          # a gate since 0.5.0; `ruff format` deliberately is not
git commit -am "Release 0.4.0"
git push
gh run watch --exit-status $(gh run list --workflow=ci.yml --commit $(git rev-parse HEAD) --json databaseId -q '.[0].databaseId')
```

**The tag goes on a commit CI has passed**, not on one that passed here. A local run
checks against whatever versions this machine happens to have installed; CI installs
the newest ones `pyproject.toml` allows, which is what a `pip install` gets. v0.12.0 was
tagged green locally with PySide6 6.10 while CI had 6.11, whose stubs made
`QTreeWidget.currentItem()` optional, and `mypy --strict` failed there. Nothing in the
dry run type-checks, so this is the only step that would have seen it.

**4. Dry-run the release workflow on that commit, before the tag exists.**

```sh
gh workflow run release.yml --ref main -f dry_run=true -f version=0.4.0
# give it a few seconds to appear, then:
gh run watch --exit-status $(gh run list --workflow=release.yml --event workflow_dispatch --limit 1 --json databaseId -q '.[0].databaseId')
```

It runs on the commit just pushed, which is why it comes after the push and not before:
dispatched earlier it rehearses the previous tree. `version` makes it check what the tag
will -- that `version.py` says 0.4.0, that it is not a `.dev` build, that `CHANGELOG.md`
has the section -- then it builds and smoke-tests all three installers *and* the PyPI
distributions, runs the checksum job, and publishes nothing: every step that publishes
needs a tag ref, whatever `dry_run` says. **Read every job, not just the tick** -- PyPI,
Windows, Linux, macOS and the checksums -- and try a bundle: `gh run download <run id>`
fetches all of them.

Then rehearse the signing on that run, from the same commit, with SimplySign logged in:
`pwsh packaging/sign-release.ps1 -DryRun <run id>` signs the run's bundle and packs a
signed installer into `releases/`, and uploads nothing. Install that one: it is the
closest thing to the release there is before the tag.

**Do not skip this.** The tag is the only other thing that runs those jobs, and a tag that fails
halfway leaves a published release with some of its assets and a version number already
spent. v0.4.0's first dry run failed on all three platforms — an unbounded `mcp>=1.0`
had picked up a new major, and a Typer submodule the spec was collecting exited the
interpreter it was being collected in. Neither was visible from a passing local suite.
The macOS job has also failed once on `hdiutil detach` answering "resource busy" after
every check in it had passed, which is a flake, and a flake is exactly what you want to
meet here rather than on the tag.

**5. Tag the commit the dry run built.**

```sh
git tag -a v0.4.0 -m "Perfboard Studio 0.4.0"
git push --tags
```

Pushing the tag is what builds the installers: `.github/workflows/release.yml` refuses
to go on unless the tag, `version.py` and `CHANGELOG.md` agree, then builds and
smoke-tests a bundle on each of the three platforms. The release is created as a
**draft**, which nobody outside the repository sees and no update check reads, with the
notes and the AppImage and the disk image on it, and **the run ends there**. If a build
fails, re-run the failed job.

**5a. Sign the Windows installer and publish**, from a checkout of the tag, with SimplySign
Desktop logged in (see [Signing](#signing) below):

```powershell
git checkout v0.4.0
pwsh packaging/sign-release.ps1 v0.4.0            # sign, attach, check; still a draft
pwsh packaging/sign-release.ps1 v0.4.0 -Publish   # the same, then public
```

It signs the bundle the tag's Windows job built, packs the installer from it, writes
`SHA256SUMS` over the three files, attaches both to the draft, downloads them back to check
them, and with `-Publish` makes the release public once all four files are on it. It
prints the installer's SHA-256, which is what the winget and Scoop manifests need. The
bundle artifact is kept for fourteen days, which is how long a tag has to be signed. See
[Packaging](#packaging) below.

**6. Open the next cycle.** Set `__version__` to the next `.dev0` (`0.5.0.dev0`) and add
the empty `## [Unreleased]` heading if step 1 did not. Commit as `Open 0.5.0
development`. The empty section is expected here and the suite allows it — it did not
until 0.4.0, which is the first release anybody ran this far.

**6a. Before the FIRST release that publishes to PyPI**, the trusted publisher has to
exist — see [PyPI](#pypi) below. A tag whose upload is refused has already spent its
version number.

**7. Install what you published**, on at least one machine, and uninstall it again. Both
UAC prompts, the installer's and the uninstaller's, should name Medinstech as the
publisher. Nothing in CI does this: the jobs unpack the bundle and ask the binary its
version, so the installer *around* it is only ever built. v0.4.0's — the first anyone ran — put its
shortcuts in one profile on a machine-wide install and registered itself in the 32-bit
registry view.

## Why the test is strict in both directions

A version number duplicated across files is a version number that will disagree with
itself, usually inside a released artefact where it is expensive to notice. So there is
exactly one string, in `version.py`, and `pyproject.toml` reads it through
`[tool.setuptools.dynamic]` rather than repeating it.

The changelog check exists for the same reason in the other direction: a release with no
changelog entry is indistinguishable, six months later, from a release that changed
nothing. The test therefore fails if the version is bumped without closing a section
**and** if a section is closed without bumping the version.

## Checking a build

```sh
perfboard-studio --version
```

prints the app version, the document format version, and the Python and PySide6 it is
running on. That line is what a bug report should quote — "which Perfboard Studio wrote this
file" and "can this Perfboard Studio read that file" are different questions, and the second
is the one that produces a confusing failure when it goes unanswered.

## Packaging

Pushing a `v*` tag runs `.github/workflows/release.yml`, which builds four distributions.
It publishes the PyPI one itself; the other three go onto a draft release, which
[step 5a](#releasing) signs and publishes:

| | artefact | built on |
|---|---|---|
| PyPI | `perfboard_studio-X.Y.Z-py3-none-any.whl` and the sdist | `ubuntu-latest` |
| Windows | `PerfboardStudio_vX.Y.Z_Setup.exe`, an NSIS installer, signed | `windows-latest` |
| Linux | `perfboard-studio-X.Y.Z-x86_64.AppImage` | `ubuntu-22.04`, deliberately |
| macOS | `perfboard-studio-X.Y.Z-arm64.dmg` | `macos-15`, Apple silicon only |

Locally, on any of the three:

```sh
pip install -e ".[dev]"
python -m PyInstaller perfboard-studio.spec --noconfirm  # -> dist/
bash packaging/appimage.sh                               # Linux
bash packaging/macos.sh                                  # macOS
makensis packaging/perfboard-studio.nsi                  # Windows (needs NSIS)
```

Three things about that table are decisions rather than defaults, and each is written out
where it is made:

- **Ubuntu 22.04, not `latest`.** A PyInstaller bundle carries Python and Qt but links
  against the host's glibc, and glibc is forward compatible only. Built on 24.04 it
  requires 2.39, which rules out Debian 12 and every enterprise distribution in service.
- **Apple silicon only.** Every x86-64 macOS runner GitHub offers is a paid larger
  runner; the free Intel image was retired. An Intel Mac installs from source.
- **The version is read, never typed.** The spec, the NSIS script and both shell scripts
  all parse `__version__` out of `version.py`, and the workflow refuses to publish if the
  tag disagrees with it, if the version still carries a `.devN` suffix, or if
  `CHANGELOG.md` has no section for it.

The application icon (`src/perfboard_studio/ui/assets/`) is generated by `python
tools/make_assets.py` and committed, because the installer and the AppImage's desktop
entry need real files to point at. Regenerate it if the board palette changes.

### PyPI

The `pypi` job builds an sdist and a pure-Python wheel, checks them, installs the wheel
with its dependencies into a clean virtualenv and runs `perfboard-studio --version` out of it.
The wheel's examples are held to the source by `packaging/check-bundle-examples.sh`, as the
installers' are.
Everything up to that point runs on a dry run too; only the upload is gated on the tag.

It does **not** wait for the three installer jobs. A wheel has different failure modes
from a PyInstaller bundle, and hanging it off ninety minutes of Qt packing would mean a
broken sdist is the last thing anybody hears about. It also means the wheel can still be
published when an installer fails, which is the right way round — the wheel is what a
platform with no bundle falls back to, and `ui/updater.py` already sends a `pip` install
to `pip install -U perfboard-studio` rather than offering it a download.

**Uploading uses trusted publishing, so there is no API token anywhere in this
repository.** That has to be configured once, on PyPI, by an account that will own the
project. **Which of the two forms you want depends on whether the project exists yet, and
the first release is the case people get wrong** — there is no project to attach a
publisher to, so the project-scoped form is not the one:

> **Before the first release** — pypi.org → *Your account* → *Publishing* → **Add a new
> pending publisher**:
>
> | field | value |
> |---|---|
> | PyPI Project Name | `perfboard-studio` |
> | Owner | `medinstech` |
> | Repository name | `perfboard-studio` |
> | Workflow name | `release.yml` |
> | Environment name | `pypi` |
>
> **Afterwards** — pypi.org → *Your projects* → **perfboard-studio** → *Publishing* → **Add a
> new publisher**, which is the same four fields without the project name, because the
> project is the page you are on.

The pending publisher becomes the project's own on the first successful upload, so this is
done once either way. The **project name field is the tell**: if the form you are looking
at does not ask for one, you are on some existing project's page and the publisher will be
attached to that project instead — where it silently does nothing for this one.

The environment name is not optional here: the job declares `environment: pypi`, and a
publisher configured without one will refuse the token request. The GitHub environment
itself needs no configuration — it exists so the publish shows up in the repository's
deployment history and so required reviewers can be added later without touching the
workflow.

**There is no TestPyPI rehearsal, and that is a decision.** It needs a second trusted
publisher on a second index and proves nothing the dry run does not, except that an
upload succeeds — which is precisely the step that cannot be rehearsed anyway, because
PyPI never releases a version number back once it has been used. A wheel published by
mistake can be yanked; the number stays spent.

Two things the dry run checks that are easy to get wrong and invisible until published:
`twine check --strict`, because a `long_description` that does not render is a warning by
default and a permanently ugly project page in practice; and the contents of the wheel
against `[tool.setuptools.package-data]`, because that list is written out file by file
on purpose and a list nothing checks is a glob that stops matching when an icon is
renamed.

### Signing

**From 0.26.0 the Windows installer is signed by Medinstech**, with a Certum code-signing
certificate. Its private key is held in Certum's cloud and reached through SimplySign
Desktop with a token from a phone, so a signature can be made only on a maintainer's
machine while SimplySign is logged in, never on a runner. That is why release.yml stops at
a draft and `packaging/sign-release.ps1` finishes the release (step 5a above).

- **What is signed:** the two executables in the bundle, the uninstaller the installer
  embeds, and the installer. `packaging/sign.ps1` signs one file, timestamps it with
  Certum's server and checks that Windows accepts the result. `packaging/perfboard-studio.nsi`
  calls it through `/DSIGNCMD=...` for the uninstaller and the installer, and the build
  stops if it fails: an unsigned uninstaller shows "Unknown Publisher" at the UAC prompt
  even when the installer is signed.
- **What is signed is what CI built.** The script downloads the bundle the tag's Windows
  job built and smoke-tested (the artifact `perfboard-studio-windows-bundle`) instead of
  building one locally, so nothing about this machine's Python or Qt reaches the release.
- **Every signature is timestamped**, so it outlives the certificate. When the certificate
  is renewed, its thumbprint changes in `packaging/sign.ps1` and is added to
  `PUBLISHER_THUMBPRINTS` in `src/perfboard_studio/updates.py`.
- **`SHA256SUMS` is written after signing**, because a signature changes the installer's
  bytes. The script writes it in `sha256sum`'s format, in the order the `attach-bundles`
  job rehearses on every run.
- **When SimplySign has lapsed**, signtool does not ask for a login: it says "No
  certificates were found that met all the given criteria", or it waits. The script signs
  a scratch file first, so that is found in seconds, before the bundle downloads.

The macOS disk image is signed ad-hoc, which is not a trust decision — it is the minimum
Apple silicon will execute at all — and is not notarized; the AppImage is not signed. The
release notes say so along with the click-through each platform requires.
