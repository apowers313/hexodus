# Make a release

For maintainers. A release is one file for each type of computer, and a signed list. GitHub builds and signs it when a version tag is pushed. A robot takes a release from the page only with that signature ([why](../decisions/0025-releases-signed-by-github.md)).

**No release has been made yet**, and the workflow has never run. Building for a PC and for the Nano was tried by hand.

## Once, before the first release: settings at GitHub

- Only the maintainer may make, move or delete tags that begin with `v` (Settings, Rules).
- **Immutable releases** on: a published release and its tag can then not be changed.
- Sign in to GitHub with a passkey. Whoever has this login can publish software that every robot accepts.
- Never rename the repository again. Robots look for releases under its name.

## 1. Decide the version

Three numbers, such as `1.4.2`. The first rises when something public was removed, the second when something was added, the third for repairs. Before
1.0 the second may also remove.

1. Write it into `pyproject.toml`, there also as the version of `hexodus` that is needed, and into `client/pyproject.toml`, and run `tools/dev uv lock`.
2. In `CHANGELOG.md`, turn "Not released yet" into the version and the day.

## 2. Test

```sh
tools/check all
```

If `guard/` or `motion/` changed, also on a real robot: first on a stand, with [the check of all joints](first-start.md#check-all-joints-before-every-new-version). That check runs without the safety program, so then, still on the stand and through it, `tests/robot/key_to_servo.py` ([how](first-start.md#is-it-fast-enough)) and [stand up, stop, clear, walk in the air and lie down](first-start.md#5-stand-up-still-on-the-stand). Then on a soft floor. Read `SAFETY.md`, `ARCHITECTURE.md` and the
status in `boards/*/README.md` once: is it all still true?

## 3. Build and sign

Commit, and give the commit a tag: `v` and the version. When the tag is pushed, GitHub builds the release for each board, signs the lists and makes a draft of the release page. Robots do not see drafts. It stops when tag and version differ.

**Build the same on a computer of your own**, and compare the `.txt` files, which name every package in the release:

```sh
deploy/build-release --board laptop
```

and `--board jetson-nano` on a computer with 64-bit ARM.

## 4. Look and publish

The draft has for each board the files that end in `.squashfs`, `.list`, `.list.sigstore.json` and `.txt`. Put it on your own robot first: download the files, and run [`deploy/side-load`](own-release.md) without `--unsigned`. The robot must show it as signed, with the commit of the tag.

Then press **Publish**. This cannot be undone. The robots ask that page for the newest release. Publish the Python packages that `tools/wheels` makes in `dist/`.

## Take away the program that the page leaves in browsers

The page leaves one small program in every browser, `page/public/worker.js`. It only says that the robot does not answer. If it ever does harm:

1. Copy `page/tools/no-worker.js` over `page/public/worker.js`. Browsers look at that address by themselves, take the new file, and it removes itself. A file that is
   just missing would not do that.
2. Take the lines with `serviceWorker.register` out of `page/src/ui/install.ts`.
3. Keep the file in all later releases: a browser may come back after years.

A person can do the same in one browser: on the page "does not answer", open "The robot is on, and this page stays".

## After a bad release

Somebody published a release that is not yours, or that harms.

1. Regain the login at GitHub, and end all other sessions there.
2. Take the release down, and say so on the page of the project.
3. Robots that did not install it are safe. A release has full rights on the computer, so every robot that did gets [a new card](repair.md).

## When the repository is lost

A deleted repository can be restored at GitHub for 90 days, but not while forks of it exist. A new one has another number, also under the old name, and robots refuse what it signs. Then:

1. Make the new repository under the same name, so that the address stays right, and put its number into `host/files/usr/lib/rospider-host/trusted-build.json`.
2. Say so in public. Each owner runs [the new `host/install`](own-release.md#a-release-that-needs-a-newer-host) over SSH, or writes a new card.
