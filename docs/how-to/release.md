# Make a release

For maintainers. A release is one file for each type of computer, and a signed list. A robot takes a release from the page only when a key of
the project has signed its list.

**No release has been made yet.** Building for a PC and for the Nano, and signing with a trial key, were tried. The automatic build on GitHub
and the publishing were not.

## Once, before the first release: make the keys

Two keys: one to use, and a spare that lies offline in another place. If the only key were lost, no robot could take a new release from the
page. Give both a password.

```sh
ssh-keygen -t ed25519 -C "rospider-os release" -f ~/rospider-release
ssh-keygen -t ed25519 -C "rospider-os release, spare" -f ~/rospider-release-spare
```

Put the two public keys into `host/files/etc/rospider-host/allowed-signers`, one line each:

```text
rospider-os namespaces="rospider-os release" ssh-ed25519 AAAA...
```

This file belongs to the host. `host/install` never replaces it on a robot that has one, so on robots that were set up before, the owner adds
the lines by hand to `/etc/rospider-host/allowed-signers`.

Never put a private key on GitHub, or on any computer that builds automatically.

## 1. Decide the version

Three numbers, such as `1.4.2`. The first rises when something public was removed, the second when something was added, the third for repairs. Before
1.0 the second may also remove.

1. Write it into `pyproject.toml` and `client/pyproject.toml`, and run `tools/dev uv lock`.
2. In `CHANGELOG.md`, turn "Not released yet" into the version and the day.

## 2. Test

```sh
tools/check all
```

If `guard/` or `motion/` changed, also on a real robot: first on a stand, with [the check of all joints](first-start.md#check-all-joints-before-every-new-version). That check runs without the safety program, so then, still on the stand and through it, `tests/robot/key_to_servo.py` ([how](first-start.md#is-it-fast-enough)) and [stand up, stop, clear, walk in the air and lie down](first-start.md#5-stand-up-still-on-the-stand). Then on a soft floor. Read `SAFETY.md`, `ARCHITECTURE.md` and the
status in `boards/*/README.md` once: is it all still true?

## 3. Build

Commit, and give the commit a tag: `v` and the version. When the tag is pushed, GitHub builds and keeps the results for you. **Build the same on a
computer of your own:**

```sh
deploy/build-release --board laptop
```

and `--board jetson-nano` on a computer with 64-bit ARM. Compare the `.txt` files, which name every package in the release.

## 4. Sign and publish

On your own computer:

```sh
deploy/sign-release ~/rospider-release build/release/rospider-os-*.list
```

Make a release on GitHub for the tag, with the change log as its text. Add for each board the files that end in `.squashfs`, `.list`, `.list.sig` and
`.txt`. The robots ask this page for the newest release.

Put it on your own robot from the page before you tell others. Then publish the Python packages that `tools/wheels` makes in `dist/`.

## Take away the program that the page leaves in browsers

The page leaves one small program in every browser, `page/public/worker.js`. It only says that the robot does not answer. If it ever does harm:

1. Copy `page/tools/no-worker.js` over `page/public/worker.js`. Browsers look at that address by themselves, take the new file, and it removes itself. A file that is
   just missing would not do that.
2. Take the lines with `serviceWorker.register` out of `page/src/ui/install.ts`.
3. Keep the file in all later releases: a browser may come back after years.

A person can do the same in one browser: on the page "does not answer", open "The robot is on, and this page stays".

## Replace a signing key

**The key in use is lost.** Sign the next release with the spare. Make a new spare, and change `allowed-signers` in the repository.

**Somebody else may have it.** They can then make a release that every robot accepts. A new release does not help, because it does not change the file on
the robots. So, at once:

1. Say it on the page of the project, and ask every owner to delete the line of that key in `/etc/rospider-host/allowed-signers`.
2. Take the key out of `allowed-signers` in the repository, and sign from now on with the spare.
3. Make a new spare. The owners add its line by hand.
