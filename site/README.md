# The PrivOS website

A static site: plain HTML files and one style sheet. **No JavaScript, no cookies, nothing loaded from other sites** (every page carries a
Content-Security-Policy that enforces it; the check below tests it). English at `/`, German at `/de/`. Building it needs Python 3 and
nothing else.

The page for a release says where to download, how to check the download, and how to start PrivOS in a virtual machine, from a USB stick
and on a disk. It also renders the documents of the repository (`README.md`, `README.de.md`, `docs/*.md`) as pages, so the site and the
repository never say different things.

## Build it

```bash
python3 -I site/build.py --preview            # into site/public/ (ignored by git); --preview: do not stop at a fill-in marker
python3 -I -m http.server 8000 --directory site/public    # look at it: http://127.0.0.1:8000/
```

For the real site:

```bash
python3 -I site/build.py --out /srv/www/privos \
    --release dist \
    --base-url https://example.org/privos/releases/download/0.1.0 \
    --site-url https://example.org/privos/ \
    --repo-url https://example.org/privos/code
```

| Option | What |
|---|---|
| `--out DIR` | where the site goes. A folder that this script made earlier is emptied and made again (`download/` is kept); any other non-empty folder is refused. |
| `--release DIR` | the folder of a release (`python3 -I lfs/tools/release.py dist ...` makes `dist/`). The download table shows the files, their sizes and **the checksums from its `SHA256SUMS`**; if `SHA256SUMS.asc` is there, the page says so and shows how to check the signature. Without a release the page says that the first one is not out yet (`dist/` is used when it has a `SHA256SUMS`). |
| `--base-url URL` | where the release files are, for the download links (for example the release page of a code host). Without it the links point to `download/` next to the pages. |
| `--copy-release` | puts the release files into `OUT/download/` (a big copy; `cp --reflink` where the file system can). |
| `--site-url URL` | the address of the site: makes canonical links, `hreflang`, link previews (`og:` tags) and `sitemap.xml`. |
| `--repo-url URL` | adds a link to the source code (and, in the questions, to the issues of the project). |
| `--gpg-fingerprint FPR` | shown next to the signature check, when the release is signed. |
| `--sizes FILE` | a JSON file `{"file name": bytes}`: the sizes of release files that are not in the `--release` folder (it then holds only `SHA256SUMS`, as on GitHub). `ghbuild.py` makes it from the file list of a release. |
| `--sources-url URL` | where the source archives are, when there is no `sources/` folder to link to (a code host has no folders: the page of the release). |
| `--preview` | build although the documents still contain a fill-in marker (text that only the maintainer can write: the word FILL-IN between two pairs of at-signs). Without it the build stops there, on purpose. |

## Publishing on GitHub

The repository has what GitHub needs: `.github/workflows/pages.yml` checks, builds and publishes this site with GitHub Pages, and
`.github/ISSUE_TEMPLATE/` has two forms for issues (a bug report and a hardware report). The images and the source archives are **files of a
release**: they are not in the repository and not on the site. Nothing in the repository names an account or a repository; every address
comes from the repository that the workflow runs in, so it works under any name.

### Once

1. Install GitHub's command-line program (Arch Linux: `pacman -S github-cli`) and log in:

   ```bash
   gh auth login
   ```

2. Make the git repository in the folder of the project (the one with `README.md`). **The name and the e-mail address of a commit are
   public from the first push on, for good.** Give this repository its own identity, with the address that GitHub keeps for this
   (`ID+LOGIN@users.noreply.github.com`); `gh` knows both parts:

   ```bash
   git init -b main
   git config user.name "$(gh api user --jq .login)"
   git config user.email "$(gh api user --jq '"\(.id)+\(.login)@users.noreply.github.com"')"
   ```

   On GitHub, Settings > Emails has two switches that catch a slip: *Keep my email addresses private* and *Block command line pushes that
   expose my email*. Switch both on.

3. Check, commit, look at the identity that the commit carries, push:

   ```bash
   python3 -I lfs/tools/release.py check
   git add -A
   git commit -m "PrivOS 0.1.0"
   git log -1 --format='%an <%ae>'
   gh repo create privos --public --source=. --push
   ```

   `release.py check` looks for private words and other leaks, and it compares what `git add -A` takes with the list of files that may be
   published (the `.gitignore` has to agree with it). `gh repo create` makes the repository `LOGIN/privos` and pushes; any other name will
   do, nothing depends on it.

4. Switch on what the files rely on, and start the site. Both settings are in the web interface too (Settings > Pages > Source: *GitHub
   Actions*; Settings > Code security > *Private vulnerability reporting*, which is the security contact in `docs/SECURITY.md`). The run that
   the push started stops at *Set up Pages* when Pages was not on yet, so start it again:

   ```bash
   gh api --method POST 'repos/{owner}/{repo}/pages' -f build_type=workflow
   gh api --method PUT 'repos/{owner}/{repo}/private-vulnerability-reporting'
   gh workflow run pages.yml
   ```

   `gh api 'repos/{owner}/{repo}/pages' --jq .html_url` prints the address of the site (`https://LOGIN.github.io/privos/`). Put it into the
   *Website* field of the *About* box on the front page of the repository.

5. Optional, and worth it for a project like this:
   * **Immutable releases**: Settings > scroll to *Releases* > *Enable release immutability*. After a release is published, its files and
     its tag can no longer be changed or removed; a mistake then costs a new version number. It applies to the releases you make after
     you switched it on.
   * **A signature**: `gpg --detach-sign --armor dist/SHA256SUMS` (below) writes `SHA256SUMS.asc`, and the site shows how to check it. To
     show the fingerprint of your key next to it: `gh variable set GPG_FINGERPRINT --body 'THE FINGERPRINT'` (a variable of the repository,
     not a secret: it is public anyway).

6. **The key for updates**, before you build the image that you want to publish: people who installed PrivOS can download the next version in *Settings > Updates* then.
   The key is made once; `docs/BUILDING.md` ("Updates") says what it is and why you need a copy of it.

   ```bash
   python3 -I lfs/tools/release.py key "https://github.com/$(gh repo view --json nameWithOwner --jq .nameWithOwner)/releases"
   ```

   Commit the two files that it writes to `lfs/branding/update/` (the public half and the address), then build the image.

### For every release

Build the image together with its update file and the ISO (`cd lfs && IMG=privos-new.img UPDATE=privos-new.update STAGE=stage ./mkimage.sh 5G && ./mkiso.sh privos-new.iso`), and write what is new into a text file,
one line for each thing: people read these lines in Settings before they download.

```bash
python3 -I lfs/tools/release.py dist lfs/privos-new.img 0.1.0 --notes notes.txt --sign-later     # makes dist/: image, ISO, update, UPDATE, build tree, sources/, SHA256SUMS (takes a while)
python3 -I lfs/tools/release.py sign                                       # UPDATE.sig: asks for the passphrase of the release key
gpg --detach-sign --armor dist/SHA256SUMS                                  # optional: dist/SHA256SUMS.asc
gh release create v0.1.0 --draft --title "PrivOS 0.1.0" --notes "First public release. Not run on real computers yet: read the project page first."
gh release upload v0.1.0 dist/privos-0.1.0-x86_64.iso dist/privos-0.1.0-x86_64.img.zst dist/privos-0.1.0-build-tree.tar.zst dist/SHA256SUMS dist/SHA256SUMS.asc
gh release upload v0.1.0 dist/privos-0.1.0-x86_64.update dist/UPDATE dist/UPDATE.sig
gh release upload v0.1.0 dist/sources/*
gh release edit v0.1.0 --draft=false
```

The release is made as a **draft** first (nobody sees it), then everything is uploaded (about 250 files, 3 GB; an upload that broke off can
be repeated, `--clobber` replaces a file that is already there), and **only the last command makes it public**. That is also what starts the
site: the workflow takes `SHA256SUMS` from the release and the sizes from its list of files, and builds the download table. Leave out
`dist/SHA256SUMS.asc` when you did not sign. **Do not mark the release as a pre-release:** installed systems ask for the *latest* release, and GitHub leaves
pre-releases out of that. The tag (`v0.1.0`)
is made when you publish, on the last commit of the default branch: commit and push everything that went into the image before that.

**An ISO for a release that is out already** (0.1.0 got its ISO that way): make it from the same tree with `STAGE=... ./mkiso.sh NAME.iso`. Then
`python3 -I lfs/tools/release.py iso NAME.iso 0.1.0` compares every file of PrivOS on it with the update file of the release, puts it into `dist/` and adds its line to `SHA256SUMS`.
Upload the ISO first and `SHA256SUMS` after it (`--clobber` replaces the old one), and start the workflow by hand. A signature of `SHA256SUMS` has to be made again.

### What the workflow does

`.github/workflows/pages.yml` runs when a push to `main` changes the site, the documents, `LICENSE` or the workflow itself, when a release is
published, and by hand (`gh workflow run pages.yml`; do that after you have added files to a published release). It runs
`python3 -I site/build.py check` first, so a site that fails the check is not published. Then `site/ghbuild.py` builds the site:

* it asks `gh` for the newest published release (a pre-release counts, a draft does not), takes `SHA256SUMS` and `SHA256SUMS.asc` from it and
  the sizes of the files from its list of files: **nothing big is downloaded**;
* it calls `build.py` with the addresses of GitHub: the download links point to the files of the release, the source archives to the page of
  the release (GitHub has no folders: the archives are loose files there, and the page says that they belong into a folder `sources` next to
  `SHA256SUMS` for the check);
* without a release, or when the release has no `SHA256SUMS`, the page says that the first release is not out yet.

A run that a release starts has the tag as its ref, and the environment `github-pages` by default lets only the default branch deploy. So that run only
starts a second run on the default branch (the job `from-release`) and is over after a few seconds; the build is the run next to it.

`python3 -I site/ghbuild.py --selftest` tests the part around `gh` against a stand-in program (it is part of `python3 -I site/build.py
check`). When a run fails, its log says where: `gh run list`, `gh run view --log-failed`.

### When something does not work

* *Set up Pages* fails and the message says that the Pages site cannot be found: Pages is not switched on yet (step 4 above). Switch it on
  and start the workflow again.
* The page has no download table: the repository has no published release yet, or the release has no `SHA256SUMS`. A draft does not count
  until you publish it.
* You added a file to a published release by hand: `gh workflow run pages.yml`. (With immutable releases you cannot add files to a published
  release at all; that is the point.)
* The actions (`actions/checkout@v7` and so on) are used by their major version: their authors move that tag with every fix. Put the full
  commit hash in its place when you want it frozen.

## Publishing somewhere else

1. The security contact in `docs/SECURITY.md` is written for GitHub (private vulnerability reporting). On another host write what that host
   or you offer instead. The build and `release.py check` refuse to go on while a fill-in marker is in a document.
2. Make the release (`release.py dist`), sign `SHA256SUMS` if you can (`gpg --detach-sign --armor SHA256SUMS`), upload the files. **Do not
   put the image on a static-pages host** (they have size limits): use the release feature of the code host or a server of your own,
   and give its address as `--base-url`.
3. Build the site with the real `--release` and `--base-url`, then `python3 -I site/build.py check`.
4. Open the pages in a browser, in both languages, at a narrow width too.

Any web server that serves files will do: Codeberg Pages (put `site/public` on the branch they serve; `.nojekyll` is there), nginx, Caddy,
or a plain `rsync` to a shared host. The pages work in a sub-folder (all links are relative), except `404.html`,
which uses paths from the root of the address you give with `--site-url`. If you can set headers, add `X-Content-Type-Options: nosniff`,
`Referrer-Policy: no-referrer` and `Content-Security-Policy: frame-ancestors 'none'` (a `<meta>` tag cannot do the last one), and HSTS
on HTTPS.

## The check

```bash
python3 -I site/build.py check          # also part of: python3 -I lfs/tools/testall.py (the test "sitecheck")
```

It builds the site in a temporary folder (without a release; with a made-up release that is signed, with sources, with absolute
addresses; with the files copied next to the pages; with a release as GitHub has it, only `SHA256SUMS` and a list of sizes; and once more
without `--preview`, which says whether a fill-in marker is still in the documents) and looks at the result: every link and picture leads somewhere (and every `#anchor`
exists), one `<h1>` per page, `lang`, title and description, alt text, picture size given (no jumping), no script, no inline style, no
form, nothing loaded from another site, English and German in step (same sections, pictures, questions, headings), the checksums on the page
equal those of `SHA256SUMS`, no picture over 400 KB, the whole site under 4 MB, enough contrast for the text colours, and every document
converts without leftovers of Markdown. It also runs `ghbuild.py --selftest`.

## What is in the folder

| Path | What |
|---|---|
| `build.py` | the generator (Python standard library only) and the check |
| `ghbuild.py` | the build on GitHub: asks `gh` for the newest release and calls `build.py` with the addresses of GitHub (`--selftest` runs it against a stand-in for `gh`) |
| `mdconv.py` | a small Markdown converter for the documents; it knows what they use and raises an error for what it does not know |
| `texts.py` | the texts of the generated parts (menu, footer, download table, document titles), English and German |
| `pages/index.en.html`, `pages/index.de.html` | the two start pages: plain HTML with `{{names}}` for what the generator fills in (version, download table, ...) and `@/` for "the root of the site" |
| `style.css` | the only style sheet |
| `assets/` | icons, the link-preview picture, and `shots/`, the screenshots (WebP, 1280x800) |
| `make-assets.py` | makes `assets/` (needs Pillow; the build does not) |

The workflow and the forms for issues are in `.github/`, at the root of the repository.

## The pictures

The screenshots show the English interface. They come from the real system, and none shows a mouse pointer or the name of the computer
that made it:

* `lfs/tools/sitepics.py` boots a test copy of the image in QEMU and takes the desktop pictures **inside** the virtual machine (grim), with
  a made-up processor name;
* `start` is the start screen (`lfs/tools/starttest.py`, picture `menu-0.png`);
* `installer` and `installer-crypt` are renders of the installer pages (`lfs/tools/installpreview.py`: `i-method-en` and `i-crypt-en`);
* `gateway` and `private` are renders of the real shell with sample data (`lfs/tools/shellpreview.py --scenario gateway` and
  `--scenario private`); the page says so under the picture.

The two `README` files show some of them too: what stands between `<!-- pictures -->` and `<!-- /pictures -->` there is for the page of the
repository on a code host, and the site leaves it out.

`python3 -I site/make-assets.py --shot NAME=FILE.png ...` turns them into `assets/shots/NAME.webp`. Look at every picture before you
publish it.
