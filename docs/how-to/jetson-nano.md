# Put it on a Jetson Nano

The robot's software lies on a memory card. Here you make a second card with this software, and change the cards. The robot's old software stays on its old
card: change the cards back, and you have it again. Nothing else in the robot is changed.

It takes about an hour, most of it waiting. Then the [first start](first-start.md) follows.

**What is known to work.** The system of this page runs in the project's own ROSpider: website, camera, lidar and graphics processor. It was put there from a
running system, not with a card made from nothing. **A complete new card has started only in an emulated computer so far.** Keep the old card, and
[tell us](../../CONTRIBUTING.md#report-a-fault) how it went.

## You need

- a ROSpider with the Jetson Nano, 4 GB. The Nano in the project's robot is the Developer Kit, revision B01, **with built-in memory**, and that memory holds the
  first programs of every start. If yours has none, it will not start from our card, and the old card still works;
- a new memory card (microSD) of 32 GB or more. **Keep the old card as it is**;
- a computer with a reader for the card, and a program that writes a card image, such as [Raspberry Pi Imager](https://www.raspberrypi.com/software/). It works for other
  computers than the Raspberry Pi, too.

## 1. Get the card image

Open the [newest release](https://github.com/apowers313/hexodus/releases/latest). Under "Assets" download two files: the one that ends in `-jetson-nano.img.xz`, and the one of the same name that
ends in `.img.xz.sigstore.json`. Do not unpack them. No release there? Then none has been made yet, and you have to [build the card yourself](#build-the-card-yourself).

### Check that the file is ours

The second file is a signature. It proves that GitHub made the image from this project, and that nobody changed it. Later updates are checked by the robot itself, but
nobody else can check its first card. You can leave this out when you trust the download.

Install GitHub's program [`gh`](https://cli.github.com). You need no account. Open a terminal in the folder with the two files. For version 0.1.0 it is as follows; put in the
version that you downloaded, in all three places:

```text
gh attestation verify hexodus-card-0.1.0-jetson-nano.img.xz --bundle hexodus-card-0.1.0-jetson-nano.img.xz.sigstore.json \
  --repo apowers313/hexodus --signer-workflow apowers313/hexodus/.github/workflows/release.yml \
  --source-ref refs/tags/v0.1.0 --deny-self-hosted-runners --format json \
  --jq '[.[].verificationResult.signature.certificate.sourceRepositoryIdentifier] | unique'
```

It must print `["1518876204"]`, the number of our repository. If it prints anything else, do not use the file.

## 2. Write the card

1. Put the new card into your computer. Writing erases it: make sure that it is not the robot's old one.
2. Start Raspberry Pi Imager. As the operating system choose "Use custom", and then the file that ends in `.img.xz`. Choose the card. If it asks about settings such as a Wi-Fi, leave
   them out: they are for the Raspberry Pi.
3. Let it write and check the card.

**For the camera you also need a key for SSH**, the way to type commands on the robot from your computer. Best do it now; [later is possible too](#the-key-for-ssh).
Without it the robot can walk, but you see no camera picture.

### The key for SSH

1. Open a terminal on your computer. On Windows it is called Terminal or PowerShell. Type `ssh-keygen -t ed25519` and press Enter at every question. If it says that the file exists, answer `n`: you have
   a key already.
2. Show the public part. Mac and Linux: `cat ~/.ssh/id_ed25519.pub`. Windows: `type $env:USERPROFILE\.ssh\id_ed25519.pub`. It is one long line that begins with `ssh-ed25519`.
3. Take the written card out of your computer and put it in again. A drive with the name `ROBOT-SETUP` appears. Open the file `setup.toml` on it with a simple text editor: Notepad on Windows, TextEdit on a Mac.
4. Find the line that begins with `# ssh_keys`. Take away the `#` and the space, and put your long line between the quotes, so that it looks like this:

   ```toml
   ssh_keys = ['ssh-ed25519 AAAA...your-own-key... laptop']
   ```

5. Save the file, and eject the card as your computer wants it.

To do this later, switch the robot off and put its card into your computer. What else the file can do: [the setup file](setup-file.md).

## 3. Change the cards

1. Turn the robot's power switch off, and unplug the battery charger.
2. Take the old card out of the slot at the robot's computer, and mark it. Put the new one in.

Go on with the [first start](first-start.md). When the robot has its password and its Wi-Fi, come back for the camera.

## 4. Add the camera

The camera needs a small library that belongs to its maker. We may not pass it on, so you download it yourself. Until then everything but the camera works, and the
website says "The camera library is not installed".

1. Download the file `deptrum-ros-driver-aurora930-aarch64-0.2.1001-source.tar.gz` from [the maker's folder](https://drive.google.com/drive/folders/1rrcmmeSR_RMuhvtFnmy8zZQXzp5e3sA0).
2. On your computer, in the folder with this file. Put in the name of your robot, which its display shows:

   ```sh
   scp deptrum-ros-driver-aurora930-aarch64-0.2.1001-source.tar.gz ubuntu@robot-7f3a.local:
   ssh ubuntu@robot-7f3a.local
   ```

   At the first time it asks whether you trust this computer: type `yes`. The second line brings you to the robot. What you type now happens there, until you type `exit`.
3. On the robot:

   ```sh
   git clone https://github.com/apowers313/hexodus
   mkdir camera-library
   tar xzf deptrum-*.tar.gz -C camera-library
   library=$(find ~/camera-library -type d -name deptrum-stream-aurora900-linux-aarch64-v1.1.19-18.04)
   sudo env CXX=g++-14 hexodus/camera/sources/aurora930/build "$library" /opt/hexodus/camera
   ```

4. Lay the robot down and turn off its motors. On the website press **Settings**, **System**, **Restart programs**.

The checksum of the file, and what is known about this camera: [Aurora 930](../../camera/sources/aurora930/README.md).

## 5. Use the graphics processor

You can leave this out. The Nano's graphics processor finds the marked points in a picture faster; your own programs may want them. The ordinary processor gives the same results, more slowly.

- **With the card from the release page:** [fetch CUDA first](../../boards/jetson-nano/README.md#the-graphics-processor-with-a-system-from-the-release-page). It is NVIDIA's, and not on our card.
- **With a card that you built:** once, on the robot, in the folder `hexodus`: `sudo boards/jetson-nano/gpu/build-compute`.

## When it does not start

- Wait five minutes, because a start after a power cut may repair the card first. Then switch the robot off and on.
- If nothing shows on the display even then, write the card once more, or try another card.
- Put the old card back. Nothing on the robot was changed.

More: [when something does not work](trouble.md).

## Build the card yourself

For those who change the system, or do not want to wait for a release. You need

- a computer with Linux, for about an hour;
- a computer with 64-bit ARM and Ubuntu 26.04, as administrator, with git, curl, mkosi 26, systemd-repart 257 or newer, e2fsprogs, dosfstools and mtools. It can be a rented one.

**Do not give your own card image to others:** it holds CUDA of NVIDIA, which is for whoever downloaded it.

On the Linux computer, in a copy of this repository:

```sh
boards/jetson-nano/kernel/build-kernel
boards/jetson-nano/kernel/build-gpu-driver
boards/jetson-nano/gpu/get-parts
```

They name tools that are missing. With the third line you accept NVIDIA's license terms. Copy the folder, with its hidden folder `.git` and with `build/jetson-nano/`, to the ARM computer. There:

```sh
deploy/build-release --board jetson-nano
sudo boards/jetson-nano/card/build-system --power lipo-3s --release build/release/hexodus-robot-jetson-nano.list --unsigned
sudo boards/jetson-nano/card/make-image
```

`lipo-3s` is the battery of the robot. When a power supply feeds the servos, write `bench-supply`. For a card of 64 GB write `make-image 58G`: the larger part is then room for your recordings and files.

Write `build/jetson-nano/card.img` to a card [as above](#2-write-the-card). To see afterward whether the robot's computer does all it should, run `sudo python3 tests/board/check.py` on the robot, in a copy of this repository. It changes
nothing, moves nothing, and prints a line for every point. More about this board, with measurements: [boards/jetson-nano](../../boards/jetson-nano/README.md).
