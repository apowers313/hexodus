# Make a release

For maintainers. A release is one file for each type of computer, with a signed list; and for the Jetson Nano the whole system, for a robot that runs and as the image of a card. GitHub builds and signs all of it when a version tag is pushed. A robot takes a release from the page only with that signature ([why](../decisions/0025-releases-signed-by-github.md)).

**No release has been made yet.** The workflow has built and signed everything as a trial, for the first time on 2027-01-02; it takes between one and two hours. What was tried of the results: [the state of each part](../../boards/jetson-nano/README.md).

## Once, before the first release: settings at GitHub

- **Only the maintainer may make, move or delete tags that begin with `v`.** Settings, Rules, Rulesets, New tag ruleset: enforcement active; target `v*`; restrict creations, updates and deletions; on the bypass list only the repository admin. This rule is what guards the signature: whoever may push such a tag can change the workflow in the same commit, and GitHub signs what comes out. Set it before anybody else may write to the repository.
- **Immutable releases** on (Settings, General, Releases): a published release and its tag can then not be changed.
- Settings, Actions, General: allow only actions of GitHub, and only when they are named by commit; the token of a workflow may read only; approval for every pull request from outside. Add no computer of your own as a runner.
- Sign in to GitHub with a passkey. Whoever has this login can publish software that every robot accepts.
- Never rename the repository again. Robots look for releases under its name.
- **Say yes to NVIDIA's files in the system.** They are the firmware for USB inside the kernel of the Nano, without which the robot has no USB, and the libraries and firmware of the driver for the graphics processor. As we read [their licenses](../../boards/jetson-nano/README.md#licenses), all may be passed on unchanged, for an open operating system and with the texts of the licenses, which the system has. The owner said yes to the driver's libraries on 2026-12-31 and to the two kinds of firmware on 2027-01-01, and the variable below is set. Files that GitHub keeps from a run can be downloaded by others too, also from a trial. So GitHub builds neither kernel nor system until one variable says yes to all of them: Settings, Secrets and variables, Actions, Variables, New repository variable, `NVIDIA_FILES` with the value `yes`. Without it there is a release for the robots, and no system and no card image.

## The kernel is built once

The kernel of the Nano takes an hour, and no version changes it. So start the workflow once on `main` after a change in `boards/jetson-nano/kernel`, `common.sh` or `versions.env`. It signs the finished kernel, and GitHub keeps it for 90 days. The releases after it fetch it, check that signature, and only then unpack it. Without a good one they build the kernel themselves, which only takes longer. Every month the workflow builds the kernel anew, to see that it can.

So `main` decides the kernel of the releases after it. Before a second person may write to the repository, give `main` a rule like the one for the tags. To take a signed kernel back, delete its attestation at GitHub, or raise `KERNEL_REVISION`.

## Once, before the first release: try the signature

**Done on 2027-01-02**, except step 6 on the robot. Repeat it when the signing part of the workflow changes.

Nobody can have a signature of GitHub for a test. So GitHub signs once what is no release, and the small results stay in the tests. It costs about three hours of waiting. **The signatures stay in Sigstore's public log for good**, with the name of the repository and of the branch.

1. The variable `NVIDIA_FILES` of above must be `yes`, or there is no system to sign. The branch `main` must have `.github/workflows/release.yml`, or GitHub offers no button for it. Push what you want to try as the branch `trial-signature`. The test rule names this branch.
2. Start it, and wait for its end:

   ```text
   gh workflow run release.yml --repo apowers313/hexodus --ref trial-signature
   gh run list --repo apowers313/hexodus --workflow release.yml --limit 1
   gh run watch NUMBER --repo apowers313/hexodus
   ```

   All jobs must pass except `draft`, which is left out on a branch. Write down how long each took, and the sizes of the files: a job may take 6 hours, and a file on a release page must stay under 2 GiB.
3. Keep the lists with their signatures, and nothing else:

   ```text
   gh run download NUMBER --repo apowers313/hexodus --dir tmp/trial --pattern 'release-*'
   mkdir -p tests/host/trial/ours tests/host/trial/copy
   cp tmp/trial/release-jetson-nano/*.list tmp/trial/release-signatures/*-jetson-nano.list.sigstore.json tests/host/trial/ours/
   cp tmp/trial/release-system/*.list tmp/trial/release-system-signatures/*.list.sigstore.json tests/host/trial/ours/
   ```

4. The same from a copy, to see that robots refuse it. Make a new **public** repository, such as `hexodus-copy-trial`; for a private one GitHub signs with another service. Push the same commit to it as `trial-signature` and as its main branch, and start the workflow there. When the job `sign` has ended you can cancel the rest. Put `hexodus-robot-jetson-nano.list` and its signature into `tests/host/trial/copy/`, as in step 3. Then delete this repository.
5. Run the tests. None about the trial may be skipped any more:

   ```text
   tools/dev python -m pytest -rs tests/host/test_origin.py
   ```

   They ask that the robot's rule refuses all of it, because it is no version tag; that a rule which names the branch takes ours; and that even this rule refuses the copy, by its number. If one fails, make no release. Commit `tests/host/trial/`.
6. On a robot that lies down. If its host part is older than this, run [`host/install`](own-release.md#a-release-that-needs-a-newer-host) first. Put the files of `release-system` and of `release-system-signatures` into one folder there: without the signature beside the list the robot refuses for that reason alone, and shows nothing. First `sudo boards/jetson-nano/card/put-on-spare hexodus-system-jetson-nano.list`, which must refuse with "The signature is not this project's for this release"; then the same with `--unsigned` before the name, and restart. Write the image to a spare card and start the robot from it. Both for the first time, so keep the old card.
7. Delete the branch.

## 1. Decide the version

Three numbers, such as `1.4.2`. The first rises when something public was removed, the second when something was added, the third for repairs. Before
1.0 the second may also remove.

1. Write it into `pyproject.toml`, there also as the version of `hexodus` that is needed, and into `client/pyproject.toml`, and run `tools/dev uv lock`.
2. In `CHANGELOG.md`, turn "Not released yet" into the version and the day.

## 2. Test

```sh
tools/check all
```

If `guard/` or `motion/` changed, also on a real robot: first on a stand, with [the check of all joints](check-on-the-robot.md#check-all-joints-before-every-new-version). That check runs without the safety program, so then, still on the stand and through it, `tests/robot/key_to_servo.py` ([how](check-on-the-robot.md#is-it-fast-enough)) and [stand up, stop, clear, walk in the air and lie down](first-start.md#3-stand-up-still-on-the-stand). Then on a soft floor. Read `SAFETY.md`, `ARCHITECTURE.md` and the
status in `boards/*/README.md` once: is it all still true?

## 3. Build and sign

Commit, and give the commit a tag: `v` and the version. When the tag is pushed, GitHub builds the release for each board and, [once you allowed it](#once-before-the-first-release-settings-at-github), the system of the Nano, signs the lists and the card image, and makes a draft of the release page. Robots do not see drafts. It stops when tag and version differ. Tag only a commit of `main` that you have looked at.

**Build the same on a computer of your own**, and compare the `.txt` files, which name every package in the release:

```sh
deploy/build-release --board laptop
```

and `--board jetson-nano` on a computer with 64-bit ARM.

## 4. Look and publish

The draft has for each board the files that end in `.squashfs`, `.list`, `.list.sigstore.json` and `.txt`. Put it on your own robot first: download the files, and run [`deploy/side-load`](own-release.md) without `--unsigned`. The robot must show it as signed, with the commit of the tag.

For the Nano there are also `hexodus-system-...`, for [the spare partition](../../boards/jetson-nano/README.md#a-newer-system-on-the-running-robot); `hexodus-card-...img.xz`, which you check [as its owner will](jetson-nano.md#check-that-the-file-is-ours) and start once; and `source-...`, the sources of kernel and graphics driver. The GPL asks for these: leave them there as long as the system.

**Of NVIDIA only what its licenses let us pass on may be in it**, each with its license: the firmware for USB, and the libraries and firmware of the driver. `card/may-be-published` stops the build when one of these texts is missing, or when it finds CUDA. A newer driver can come with other terms: then it stops too, and somebody has to read them.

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

1. Make the new repository under the same name, so that the address stays right, and put its number into `host/files/usr/lib/hexodus-host/trusted-build.json`.
2. Say so in public. Each owner runs [the new `host/install`](own-release.md#a-release-that-needs-a-newer-host) over SSH, or writes a new card.
