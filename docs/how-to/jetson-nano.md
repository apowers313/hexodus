# Put it on a Jetson Nano

At the end the robot starts this software from a new memory card and answers over SSH. The robot's old software stays on its old card: change
the cards back, and you have it again.

**What is known to work.** The system of this page runs in the project's own ROSpider: page, camera, lidar and graphics processor. It was put there
through a second partition, not with a card made from nothing. **Nobody has yet made a complete new card as below.**
`make-image` was tried in parts only.

## You need

- the Jetson Nano Developer Kit with 4 GB, revision B01, whose built-in memory holds the boot loader of JetPack 4. A ROSpider comes that way;
- a new memory card of 32 GB or more, and a reader for it. **Keep the old card as it is**;
- a computer with Linux, for about an hour;
- a computer with 64-bit ARM and Ubuntu 26.04, as administrator, for the second part, with git, curl, mkosi 26, systemd-repart 257 or newer, e2fsprogs,
  dosfstools and mtools. Until the Nano itself runs this system, that can be a rented one.

There is nothing ready to download yet. Do not give your own card image to others: it holds CUDA of NVIDIA, which is for whoever downloaded it.

## A card from the release page

From the first release on, the release page has `hexodus-card-VERSION-jetson-nano.img.xz`. It has NVIDIA's driver for the graphics processor, but not CUDA, so the ordinary processor computes the features of the pictures until you [fetch it](../../boards/jetson-nano/README.md#the-graphics-processor-with-a-system-from-the-release-page). A robot cannot check its own first card. So check it on your computer, with GitHub's program `gh` and the file `.sigstore.json` from the same page; no account is needed. For version 0.1.0:

```text
gh attestation verify hexodus-card-0.1.0-jetson-nano.img.xz --bundle hexodus-card-0.1.0-jetson-nano.img.xz.sigstore.json \
  --repo apowers313/hexodus --signer-workflow apowers313/hexodus/.github/workflows/release.yml \
  --source-ref refs/tags/v0.1.0 --deny-self-hosted-runners --format json \
  --jq '[.[].verificationResult.signature.certificate.sourceRepositoryIdentifier] | unique'
```

It must print `["1518876204"]`, the number of our repository. Then go on with [step 3](#3-write-the-card); Raspberry Pi Imager reads the packed file as it is. The steps before it are for who builds the card.

## 1. Build the parts

On the Linux computer, in this folder:

```sh
boards/jetson-nano/kernel/build-kernel
boards/jetson-nano/kernel/build-gpu-driver
boards/jetson-nano/gpu/get-parts
```

They name tools that are missing. With the third line you accept NVIDIA's license terms.

## 2. Build system and card image

Copy this folder, with its hidden folder `.git` and with `build/jetson-nano/`, to the ARM computer. There:

```sh
deploy/build-release --board jetson-nano
sudo boards/jetson-nano/card/build-system --power lipo-3s --release build/release/hexodus-robot-jetson-nano.list --unsigned
sudo boards/jetson-nano/card/make-image
```

`lipo-3s` is the battery of the robot. When a power supply feeds the servos, write `bench-supply`.

## 3. Write the card

For a card of 64 GB write `make-image 58G` above: the larger part is then room for your recordings and files.

1. Write `build/jetson-nano/card.img` to the new card, with Raspberry Pi Imager or a similar program.
2. For the next steps you need SSH. Take the card out and put it in again, open its drive `ROBOT-SETUP`, and put your key into `ssh_keys` in `setup.toml` ([how](setup-file.md#the-first-time)).
3. Put the body of the robot on a stand. Put the card into the robot, and switch it on.
4. [Set it up in a browser](first-start.md#1-set-it-up-in-a-browser). If something in `setup.toml` was wrong, the display names the line.

```console
$ ssh ubuntu@robot-7f3a.local
```

## 4. Add the camera

The library of the depth camera belongs to its maker, so you download it yourself.
[camera/sources/aurora930](../../camera/sources/aurora930/README.md) says from where, and has the one command that builds the connection to it. Run it on the robot, in a copy of this folder
(`git clone https://github.com/apowers313/hexodus`), as administrator. Until then everything but the camera works.

## 5. Use the graphics processor

Once, on the robot, in the same copy:

```sh
sudo boards/jetson-nano/gpu/build-compute
```

Until then the ordinary processor does the work. It gives the same results, more slowly.

## 6. Check it

On the robot, in the same copy:

```sh
sudo python3 tests/board/check.py
```

It changes nothing, moves nothing, and prints a line for every point.

Next: [first start](first-start.md). More about this board, with measurements: [boards/jetson-nano](../../boards/jetson-nano/README.md).

## When it does not start

- Wait five minutes, because a start after a power cut may repair the card first. Then switch the robot off and on. A new system is tried once; a second start takes the one before, if there is one.
- Put the old card back. Nothing on the robot was changed.
