"""What the scripts for boards and releases promise and can be tested without a board."""

import gzip
import hashlib
import importlib.util
import json
import lzma
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from collections.abc import Iterator
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from tests.host.conftest import Computer
from tests.host.test_releases import sign

from hexodus_host.releases import Failed, Releases
from patience import HANG

TREE = Path(__file__).parents[2]
NANO = TREE / "boards/jetson-nano"


def load(path: str) -> ModuleType:
    loader = SourceFileLoader(Path(path).stem, str(TREE / path))  # a program has no ".py"
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_script_is_free_of_mistakes_in_its_language() -> None:
    files = [f for folder in ("boards", "deploy", "host") for f in (TREE / folder).rglob("*") if f.is_file()]
    checked = 0
    for file in files:
        first = file.read_bytes()[:40].split(b"\n")[0]
        if first.startswith(b"#!") and first.endswith(b"sh"):
            shell = "bash" if b"bash" in first else "sh"
            subprocess.run([shell, "-n", str(file)], check=True)
            assert file.stat().st_mode & 0o111 or file.name.startswith("mkosi."), file
            checked += 1
    assert checked > 10


def test_only_what_other_computers_can_reach_counts() -> None:
    check = load("tests/board/check.py")
    lines = """LISTEN 0 128 0.0.0.0:22 0.0.0.0:*
LISTEN 0 128 127.0.0.53%lo:53 0.0.0.0:*
LISTEN 0 128 [::1]:631 [::]:*
LISTEN 0 128 [::]:22 [::]:*
LISTEN 0 128 *:8443 *:*"""
    assert check.reachable(lines) == {"22", "8443"}


@pytest.mark.parametrize("page", [False, True])
def test_the_board_check_passes_on_a_right_computer_with_the_page_on_or_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, page: bool
) -> None:
    check = load("tests/board/check.py")
    (tmp_path / "setup.json").write_text(json.dumps({"format": 1, "page": page, "ok": True}))
    monkeypatch.setattr(check, "RUN", tmp_path)
    base = "chain input {\ntype filter hook input priority filter; policy drop;\ntcp dport 22 accept\n"
    answers = {
        "ss": "LISTEN 0 128 0.0.0.0:22 0.0.0.0:*" + "\nLISTEN 0 128 *:8443 *:*" * page,
        "nft": base + "tcp dport 8443 accept\n" * page,
        "sshd": "passwordauthentication no",
        "systemctl": "active",
    }

    def ask(*command: str) -> str:
        return answers[command[0]]

    monkeypatch.setattr(check, "ask", ask)

    def failed() -> list[str]:
        return [point for point, wrong in check.check_network({}, {}) if wrong]

    assert failed() == []
    answers["ss"] += "\nLISTEN 0 128 0.0.0.0:80 0.0.0.0:*"
    answers["nft"] += "tcp dport 80 accept\n"
    assert len(failed()) == 2
    answers["nft"] = answers["sshd"] = ""
    assert len(failed()) == 4


def test_the_board_check_knows_every_account() -> None:
    check = load("tests/board/check.py")
    found = dict(check.accounts((TREE / "host/files/usr/lib/sysusers.d/hexodus.conf").read_text()))
    assert found["hexodus-guard"] == 870
    assert len(found) == 11


def test_every_board_says_its_status() -> None:
    for board in (TREE / "boards").glob("*/board.toml"):
        assert tomllib.loads(board.read_text())["name"] == board.parent.name
        assert "**Status:" in (board.parent / "README.md").read_text(), board


def test_downloads_are_https_and_have_a_checksum() -> None:
    lines = [x for x in (NANO / "gpu/parts.txt").read_text().splitlines() if not x.startswith("#")]
    assert len(lines) == 16
    for line in lines:
        assert re.fullmatch(r"[0-9a-f]{64}  https://\S+", line), line
    versions = (NANO / "versions.env").read_text()
    for name in re.findall(r"^(\w+)_URL=\S+(?<!\.git)$", versions, re.MULTILINE):
        assert re.search(rf"^{name}_SHA256=[0-9a-f]{{64}}$", versions, re.MULTILINE), name


def test_both_systems_get_the_same_room() -> None:
    a, b = ((NANO / f"card/repart.d/{name}.conf").read_text() for name in ("30-system-a", "40-system-b"))
    sizes = [re.findall(r"^Size\w+=(\S+)$", text, re.MULTILINE) for text in (a, b)]
    assert sizes[0] == sizes[1] == ["8G", "8G"]


def test_the_partition_of_the_owners_data_takes_what_is_left_and_cannot_keep_the_robot_from_starting() -> None:
    assert not re.search("^SizeMax", (NANO / "card/repart.d/50-data.conf").read_text(), re.MULTILINE)
    lines = [line.split() for line in owners_data()]
    assert [line[1] for line in lines] == ["/data", "/home", "/srv", "/var/lib/hexodus/recordings"]
    for _, _, _, options, *_ in lines:
        assert {"nofail", "x-systemd.before=local-fs.target"} <= {*options.split(",")}


def owners_data() -> list[str]:
    """Its lines in the fstab of every system."""
    text = (NANO / "card/mkosi.postinst.chroot").read_text().partition("/etc/fstab << 'END'\n")[2].partition("END\n")[0]
    return [line for line in text.splitlines() if re.search(r"(PARTLABEL=robot-|^/)data", line)]


def test_on_a_new_card_nothing_counts_as_changed_yet() -> None:
    """put-on-spare lists what changed after /etc/system-written. Writing an image gives every file a new time."""
    script = (NANO / "card/make-image").read_text()
    assert script.index("\nexport SOURCE_DATE_EPOCH\n") < script.index("\nsystemd-repart ")


def test_desktops_show_the_partition_of_the_setup_file_as_a_drive() -> None:
    """They hide one of the type `esp`. This is the type of an ordinary data partition."""
    text = (NANO / "card/repart.d/20-setup.conf").read_text()
    assert re.findall(r"^Type=(.*)$", text, re.MULTILINE) == ["EBD0A0A2-B9E5-4433-87C0-68B6B72699C7"]


def test_the_card_asks_for_an_address_on_a_cable() -> None:
    """Ubuntu itself has only an example for it, which systemd does not read."""
    found = [file.read_text() for file in (NANO / "card/mkosi.extra/etc/systemd/network").glob("*.network")]
    assert [text for text in found if "Type=ether\n" in text and "DHCP=yes\n" in text]


def test_actions_are_pinned_by_commit() -> None:
    for file in (TREE / ".github/workflows").glob("*.yml"):
        for line in re.findall(r"uses: .*", file.read_text()):
            assert re.search(r"@[0-9a-f]{40} # v[0-9.]+$", line), line


def test_the_python_packages_of_the_release_are_those_of_the_lock_file() -> None:
    export = "uv export --frozen --no-dev --extra mcp --no-emit-project --format requirements-txt -q --no-header"
    wanted = subprocess.run([str(TREE / "tools/dev"), *export.split()], capture_output=True, text=True, check=True)
    assert (TREE / "deploy/requirements.txt").read_text() == wanted.stdout


def test_the_robot_takes_the_list_that_a_build_makes(computer: Computer, tmp_path: Path) -> None:
    release = tmp_path / "hexodus-robot-0.1.0-test-board.squashfs"
    release.write_bytes(b"release")
    command = [sys.executable, str(TREE / "deploy/make_list.py"), "test-board", str(release)]
    environment = os.environ | {"SOURCE_DATE_EPOCH": "1798600000"}
    listed, robot = tmp_path / "hexodus-robot-test-board.list", Releases(computer.place)
    own = {"signed": False, "by": "somebody"}
    for repository in ([], ["apowers313/hexodus"]):
        made = subprocess.run([*command, *repository], env=environment, capture_output=True, check=True).stdout
        listed.write_bytes(made)
        sign(listed)
        bundle = (tmp_path / "hexodus-robot-test-board.list.sigstore.json").read_bytes()
        if repository:
            found, origin = robot.check_list(made, bundle)
            assert (found["size"], origin["repository"]) == (len(b"release"), repository[0])
        else:  # built by hand: it does not say where
            with pytest.raises(Failed):
                robot.check_list(made, bundle)
        assert robot.check_list(made, None, own=own)[1] == own
    changed = made.replace(b'"size": 7', b'"size": 8')
    assert changed != made
    with pytest.raises(Failed):
        robot.check_list(changed, bundle)


def jobs_of_the_release() -> dict[str, str]:
    text = (TREE / ".github/workflows/release.yml").read_text()
    head, _, body = text.partition("\njobs:\n")
    assert "id-token" not in head and "actions/cache" not in text and "pull_request" not in text
    jobs = dict(re.findall(r"^  ([\w-]+):\n((?:(?:    .*)?\n)+)", body, re.M))
    assert "".join(f"  {name}:\n{steps}" for name, steps in jobs.items()) == body  # none was overlooked
    take = 'run: if boards/jetson-nano/kernel/finished take; then echo taken=yes >> "$GITHUB_OUTPUT"; fi\n'
    assert jobs["kernel"].count(take) == 1 and jobs["kernel"].count("taken=yes") == 1
    only = ["needs.kernel.outputs.taken != 'yes'", "github.event_name != 'schedule'", "github.ref == 'refs/heads/main'"]
    assert f"if: {' && '.join(only)}\n" in jobs["sign-kernel"]
    compared = '- run: echo "$SHA256  build/jetson-nano/$NAME" | sha256sum -c\n'
    assert -1 < jobs["sign-kernel"].find(compared) < jobs["sign-kernel"].index("actions/attest")
    assert "SHA256: ${{ needs.kernel.outputs.sha256 }}\n" in jobs["sign-kernel"]
    return jobs


def rights(text: str) -> list[str]:
    """Every line with the word, and what stands indented below it. Written in another way it fails the test too."""
    found = re.findall(r"^( *)(.*permissions.*\n(?:\1 +.*\n)*)", re.sub(r" +#.*", "", text), re.M)
    return [" ".join(block.split()) for _, block in found]


def test_only_the_signing_jobs_can_ask_for_a_signature_and_they_build_nothing() -> None:
    jobs = jobs_of_the_release()
    signing = {"sign", "sign-kernel", "sign-system"}
    wanted = {name: ["permissions: id-token: write attestations: write"] for name in signing}
    wanted["draft"] = ["permissions: contents: write"]
    wanted["kernel"] = ["permissions: contents: read actions: read attestations: read"]
    assert {name: given for name, body in jobs.items() if (given := rights(body))} == wanted
    head = (TREE / ".github/workflows/release.yml").read_text().partition("\njobs:\n")[0]
    assert rights(head + "\n") == ["permissions: contents: read"]
    for name in (*signing, "draft"):
        used = {line.split("@")[0] for line in re.findall(r"uses: (.*)", jobs[name])}
        assert used <= {"actions/download-artifact", "actions/upload-artifact", "actions/attest"}, name
        assert not re.search(r"build-|docker|\bapt|mkosi|sudo|npm|\./", jobs[name]), name
    for name in signing:
        assert "schedule" in jobs[name], name
        assert name == "sign-kernel" or '= "v$version"' in jobs[name], name
    assert "--draft" in jobs["draft"] and "refs/tags/v" in jobs["draft"]


def test_the_system_is_looked_through_before_it_is_packed_for_others() -> None:
    steps = jobs_of_the_release()["system"]
    words = ("gpu/get-parts --to-publish\n", "card/build-system", "card/may-be-published", "card/pack-system")
    order = [steps.index(word) for word in words]
    assert order == sorted(order)


def test_the_files_of_the_system_arrive_where_github_takes_them(tmp_path: Path) -> None:
    """The steps at GitHub run without the rights of the administrator, who made the folder of the packed system."""
    found = re.search(
        r"- name: Make the image of a card\n        run: \|\n((?: {10}.*\n)+)", jobs_of_the_release()["system"]
    )
    assert found
    made, tools = tmp_path / "build/jetson-nano/packed", tmp_path / "tools"
    made.mkdir(parents=True)
    tools.mkdir()
    (made / "hexodus-system-jetson-nano.list").write_text('{"version": "1.3.0"}')
    (made / "hexodus-system-1.3.0-jetson-nano.squashfs").write_text("system")
    (tools / "sudo").write_text(f"""#!/bin/sh
case $1 in */make-image) echo image > build/jetson-nano/card.img; exit ;; esac
chmod 755 "{made}"; "$@"; code=$?; chmod 555 "{made}"; exit $code
""")
    (tools / "jq").write_text("#!/bin/sh\necho 1.3.0\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    made.chmod(0o555)
    try:
        path = {"PATH": f"{tools}:{os.environ['PATH']}"}
        done = subprocess.run(
            ["bash", "-ec", found[1]], cwd=tmp_path, env=os.environ | path, capture_output=True, text=True
        )
    finally:
        made.chmod(0o755)
    assert done.returncode == 0, done.stderr
    assert {file.name for file in tmp_path.glob("hexodus-*")} == {
        "hexodus-card-1.3.0-jetson-nano.img.xz",
        "hexodus-system-1.3.0-jetson-nano.squashfs",
        "hexodus-system-jetson-nano.list",
    }


def test_the_system_is_made_at_github_only_after_the_owner_has_said_yes_to_the_files_of_nvidia_in_it() -> None:
    """Without that the release for the robots is drafted alone."""
    jobs = jobs_of_the_release()
    assert "if: vars.NVIDIA_FILES == 'yes'\n" in jobs["kernel"]
    assert (
        "needs.kernel.result == 'success'" in jobs["system"]
        and "needs.system.result == 'success'" in jobs["sign-system"]
    )
    assert "needs.sign.result == 'success'" in jobs["draft"]
    assert "(needs.sign-system.result == 'success' || vars.NVIDIA_FILES != 'yes')" in jobs["draft"]


def test_only_what_decides_the_kernel_makes_it_be_built_anew(tmp_path: Path) -> None:
    nano = tmp_path / "nano"
    nano.mkdir()
    shutil.copytree(NANO / "kernel", nano / "kernel")
    for file in ("common.sh", "versions.env"):
        shutil.copy(NANO / file, nano)
    subprocess.run(["git", "init", "-q", nano], check=True)

    def name() -> str:
        subprocess.run(["git", "-C", nano, "add", "-A"], check=True)
        environment = os.environ | {"NANO_WORK": str(tmp_path / "work")}
        return subprocess.run(
            [nano / "kernel/finished", "name"], env=environment, capture_output=True, text=True
        ).stdout

    versions, first = (nano / "versions.env").read_text(), name()
    for line in versions.splitlines():
        assert re.fullmatch(r"#.*|(\w+=\S+( +#.*)?)?", line), "one version in a line, or the name overlooks the second"
    for word in re.findall(r"^(\w+)=", versions, re.M):
        (nano / "versions.env").write_text(re.sub(rf"^{word}=", f"{word}=9", versions, flags=re.M))
        starter = word.startswith(("KEXEC", "BUSYBOX", "LIBC", "E2FSCK", "ZLIB"))
        assert (name() == first) == starter, word
    (nano / "versions.env").write_text(versions)
    assert name() == first
    with (nano / "kernel/config").open("a") as settings:
        settings.write("# one more\n")
    assert name() != first


GH = """#!/usr/bin/env python3
import json, pathlib, subprocess, sys
here, given = pathlib.Path(__file__).parent, sys.argv[1:]
said = json.loads((here / "said.json").read_text())
ours = "repos/apowers313/hexodus/actions/artifacts"
if given[:2] == ["api", f"{ours}?name={said['file']}"]:
    subprocess.run(["jq", "-r", given[3]], input=json.dumps(said["artifacts"]), text=True, check=True)
elif given == ["api", f"{ours}/7/zip"]:
    sys.stdout.buffer.write((here / "zip").read_bytes())
elif given == ["api", f"{ours}/8/zip"]:
    sys.stdout.buffer.write((here / "unsigned").read_bytes())
elif pathlib.Path(given[2]).read_bytes() == b"unsigned":
    sys.exit(1)
elif given == ["attestation", "verify", said["file"], *said["rules"]] and said["answer"]:
    print(json.dumps(said["answer"]))
else:
    sys.exit(1)
"""
RULES = [
    "--repo",
    "apowers313/hexodus",
    "--signer-workflow",
    "apowers313/hexodus/.github/workflows/release.yml",
    "--source-ref",
    "refs/heads/main",
    "--deny-self-hosted-runners",
    "--format",
    "json",
]


@pytest.mark.parametrize(
    ("signed", "right"),
    [
        ({}, True),
        ({"ref": "refs/heads/trial"}, False),
        ({"ref": "refs/heads/main2"}, False),
        ({"repository": "77"}, False),
        ({"name": "kernel-older.tar"}, False),
        ({"digest": "0" * 64}, False),
        ({"built": "trial"}, False),
        ({"from": 77}, False),
        ({"newer": True}, True),
        ({"expired": True}, False),
        ({"answer": []}, False),
        ({"answer": None}, False),
    ],
    ids=[
        "good",
        "branch",
        "like main",
        "other repository",
        "older kernel",
        "other content",
        "built on a branch",
        "built in a fork",
        "behind an unsigned one",
        "expired",
        "no signature",
        "refused",
    ],
)
def test_a_finished_kernel_is_unpacked_only_with_our_signature_of_main(
    tmp_path: Path, signed: dict[str, Any], right: bool
) -> None:
    """Else whoever can lay a file into GitHub's stores would choose the kernel of every robot."""
    tools, work = tmp_path / "tools", tmp_path / "work"
    tools.mkdir()
    environment = os.environ | {"NANO_WORK": str(work), "PATH": f"{tools}:{os.environ['PATH']}"}
    environment |= {"GITHUB_REPOSITORY": "apowers313/hexodus", "GITHUB_REPOSITORY_ID": "1518876204"}

    def finished(word: str) -> "subprocess.CompletedProcess[str]":
        return subprocess.run([NANO / "kernel/finished", word], env=environment, capture_output=True, text=True)

    name = finished("name").stdout.strip()
    assert re.fullmatch(r"kernel-[0-9a-f]{32}\.tar", name)
    (tmp_path / "made/packages").mkdir(parents=True)
    (tmp_path / "made/packages/linux.deb").write_text("kernel")
    subprocess.run(["tar", "-cf", tmp_path / name, "-C", tmp_path / "made", "packages"], check=True)
    content = (tmp_path / name).read_bytes()
    with zipfile.ZipFile(tools / "zip", "w") as store:
        store.writestr(name, content)
        store.writestr("packages/planted.deb", "planted")  # beside the signed file
        store.writestr("../../planted", "planted")
    good: dict[str, Any] = {"ref": "refs/heads/main", "repository": "1518876204", "name": name, "built": "main"}
    made = good | {"digest": hashlib.sha256(content).hexdigest(), "expired": False} | signed
    certificate = {"sourceRepositoryRef": made["ref"], "sourceRepositoryIdentifier": made["repository"]}
    subject = {"name": made["name"], "digest": {"sha256": made["digest"]}}
    result = {"statement": {"subject": [subject]}, "signature": {"certificate": certificate}}
    with zipfile.ZipFile(tools / "unsigned", "w") as store:
        store.writestr(name, "unsigned")
    run = {
        "head_branch": made["built"],
        "repository_id": 1518876204,
        "head_repository_id": made.get("from", 1518876204),
    }
    artifacts = [{"id": 7, "expired": made["expired"], "workflow_run": run}]
    if "newer" in made:
        artifacts.insert(0, artifacts[0] | {"id": 8})
    said: dict[str, Any] = {"file": name, "rules": RULES, "artifacts": {"artifacts": artifacts}}
    said["answer"] = made.get("answer", [{"verificationResult": result}])
    (tools / "said.json").write_text(json.dumps(said))
    (tools / "gh").write_text(GH)
    (tools / "gh").chmod(0o755)
    done = finished("take")
    assert done.returncode == (0 if right else 1), done.stderr
    assert [file.name for file in (work / "packages").iterdir()] == (["linux.deb"] if right else [])
    assert not list(tmp_path.rglob("planted*"))


DRIVER = """NVIDIA Driver License Agreement
d. Distribute the SOFTWARE provided for use with operating systems distributed
under the terms of an OSI-approved open source license as listed by the Open
"""


def parts_of_nvidia(folder: Path, *words: str) -> Path:
    """What gpu/get-parts makes, from small packages with the names of the real ones."""
    nano, work = folder / "nano", folder / "work"
    shutil.copytree(NANO / "gpu", nano / "gpu")
    for file in ("common.sh", "versions.env"):
        shutil.copy(NANO / file, nano)
    libraries = ("libnvos.so", "libnvidia-rmapi-tegra.so.540.4.0", "libnvdla_runtime.so")
    firmware = re.findall(r"\w+\.bin", (NANO / "gpu/get-parts").read_text())
    contents = {
        "core": [f"usr/lib/aarch64-linux-gnu/nvidia/{name}" for name in libraries],
        "cuda": ["usr/lib/aarch64-linux-gnu/nvidia/libcuda.so.1.1"],
        "firmware": [f"lib/firmware/gm20b/{name}" for name in firmware],
    }
    (work / "downloads").mkdir(parents=True)
    listed: list[str] = []
    for part, files in contents.items():
        tree, documents = folder / part, f"usr/share/doc/nvidia-l4t-{part}"
        for name in (*files, f"{documents}/copyright", "DEBIAN/control"):
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(DRIVER)
        (tree / "DEBIAN/control").write_text(
            f"Package: nvidia-l4t-{part}\nVersion: 1\nArchitecture: arm64\nMaintainer: x\nDescription: x\n"
        )
        (tree / "usr/share/doc/nvidia-tegra").mkdir()
        (tree / "usr/share/doc/nvidia-tegra/LICENSE.tegra_sensors").write_text("libsensors_hal.nvs.so: Apache License")
        with gzip.open(tree / "usr/share/doc/nvidia-tegra/LICENSE.nvdla.gz", "wt") as text:
            text.write("libnvdla_runtime.so: Apache License")
        package = work / f"downloads/nvidia-l4t-{part}_1_arm64.deb"
        subprocess.run(["dpkg-deb", "--root-owner-group", "-b", tree, package], check=True, capture_output=True)
        listed.append(f"{hashlib.sha256(package.read_bytes()).hexdigest()}  https://nowhere.invalid/{package.name}\n")
    listed.append(f"{'0' * 64}  https://nowhere.invalid/cuda_nvcc-linux-sbsa-1-archive.tar.xz\n")
    (nano / "gpu/parts.txt").write_text("".join(listed))
    environment = os.environ | {"NANO_WORK": str(work)}
    done = subprocess.run([nano / "gpu/get-parts", *words], env=environment, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return work / "gpu-root"


def test_of_nvidia_only_what_its_license_lets_us_pass_on_is_published_and_only_with_that_license(
    tmp_path: Path,
) -> None:
    root = parts_of_nvidia(tmp_path, "--to-publish")
    there = {file.name for file in (root / "usr/lib").rglob("*") if file.is_file()}
    assert {"libcuda.so.1.1", "libnvos.so", "libnvdla_runtime.so", "fecs.bin"} <= there
    assert "libnvidia-rmapi-tegra.so.540.4.0" not in there and not (root / "opt").exists()
    look = load("boards/jetson-nano/card/may-be-published")
    assert look.nvidia(root) == []
    licenses = root / "usr/share/doc/nvidia-l4t"
    assert {file.name for file in licenses.iterdir()} == {
        *("copyright.core", "copyright.cuda", "copyright.firmware", "LICENSE.nvdla", "LICENSE.tegra_sensors")
    }
    for file in licenses.iterdir():
        if file.name == "LICENSE.tegra_sensors":  # of none of the files here
            continue
        text = file.read_text()
        file.write_text("Ask NVIDIA.")
        assert any(str(file) in line for line in look.nvidia(root)), file
        file.unlink()
        assert any(str(file) in line for line in look.nvidia(root)), file
        file.write_text(text)
    (root / "usr/lib/nvidia-l4t/libsensors_hal.nvs.so").touch()
    assert look.nvidia(root) == []
    (licenses / "LICENSE.tegra_sensors").unlink()
    assert len(look.nvidia(root)) == 1


def test_what_must_not_be_published_is_found(tmp_path: Path) -> None:
    look = NANO / "card/may-be-published"
    (tmp_path / "etc/hexodus-host/setup").mkdir(parents=True)
    (tmp_path / "etc/ssh/hexodus").mkdir(parents=True)
    (tmp_path / "etc/shadow").write_text("root:*:20000::::::\nubuntu:!:20000::::::\n")
    (tmp_path / "etc/machine-id").write_text("uninitialized\n")
    shutil.copy(TREE / "host/setup.toml", tmp_path / "etc/hexodus-host/setup")
    licenses = {"linux-nano": "GNU GENERAL PUBLIC LICENSE\nLicense For Customer Use of NVIDIA Software\n"}
    licenses["nvgpu-nano"] = "GNU GENERAL PUBLIC LICENSE\n"
    for package, text in licenses.items():
        (tmp_path / "usr/share/doc" / package).mkdir(parents=True)
        (tmp_path / "usr/share/doc" / package / "copyright").write_text(text)
    clean = subprocess.run([look, tmp_path], capture_output=True, text=True)
    assert clean.returncode == 0, clean.stdout
    bad = {
        "etc/shadow": "root:*:1::::::\nubuntu::1::::::\n",
        "etc/machine-id": "0123\n",
        "etc/hexodus-host/setup/setup.toml": "sign_in_password = 'it'\n",
        "etc/ssh/ssh_host_ed25519_key": "key",
        "etc/ssh/hexodus/ubuntu": "key",
        "etc/hexodus/secrets/web/password": "hash",
        "etc/netplan/60-hexodus-wifi.yaml": "{}",
        "home/ubuntu/.ssh/authorized_keys": "key",
        "opt/cuda/bin/nvcc": "nvcc",
        "usr/lib/firmware/gm20b/fecs.bin": "firmware",  # its license is missing
        "usr/lib/nvidia-l4t/libnvidia-rmapi-tegra.so.540.4.0": "not even with one",
        "opt/hexodus/compute/libhexodus_compute_cuda.so": "has a part of CUDA in it",
        "usr/lib/firmware/nvidia/tegra210/xusb.bin": "firmware",
        "usr/share/doc/linux-nano/copyright": "GNU GENERAL PUBLIC LICENSE\n",  # the one of NVIDIA is missing
    }
    for name, text in bad.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    done = subprocess.run([look, tmp_path], capture_output=True, text=True)
    licenses_of_the_libraries = 2
    assert done.returncode == 1, done.stdout
    assert len(done.stdout.splitlines()) == len(bad) + licenses_of_the_libraries, done.stdout
    for name in bad:
        named = "usr/share/doc/nvidia-l4t/copyright.firmware" if "gm20b" in name else "/".join(name.split("/")[:2])
        assert str(tmp_path / named) in done.stdout, name
    (tmp_path / "usr/share/doc/nvgpu-nano/copyright").unlink()
    done = subprocess.run([look, tmp_path], capture_output=True, text=True)
    assert f"{tmp_path}/usr/share/doc/nvgpu-nano/copyright: " in done.stdout


def test_the_licenses_lie_where_a_system_without_documentation_keeps_them() -> None:
    """mkosi leaves out everything below usr/share/doc but the files with this one name."""
    assert "WithDocs=no" in (NANO / "card/mkosi.conf").read_text()
    for script in ("build-kernel", "build-gpu-driver"):
        for line in (NANO / "kernel" / script).read_text().splitlines():
            if "COPYING" in line or 'usb_license"' in line:
                assert line.endswith('/copyright"'), line


# ---- the starter, and what it is told


STARTER_TOOLS = {
    # The first word is the tool, as with busybox. A partition is a folder in disks/; one that is not there is damaged.
    "busybox": """tool=$1; shift
case $tool in
  sleep | sync | devmem) ;;
  mount) for word; do from=$at; at=$word; done
    case "$*" in *remount*) exit ;; *tmpfs*) mkdir -p "$at"; exit ;; esac
    echo "$(basename "$from") $*" >> ROOT/mounted
    [ -d "ROOT/disks/$(basename "$from")" ] && rmdir "$at" && ln -s "ROOT/disks/$(basename "$from")" "$at" ;;
  umount) rm "$1" && mkdir "$1" ;;
  *) exec "$tool" "$@" ;;
esac""",
    "kexec": """case $1 in
  -l) echo "$@" > ROOT/loaded; cat ROOT/run/Image >> ROOT/loaded; echo 1 > ROOT/sys/kernel/kexec_loaded ;;
  -e) [ ! -s ROOT/loaded ] || echo started >> ROOT/loaded; kill $PPID ;;
esac""",
    # The real one, on a real file system. What it has repaired can be opened.
    "e2fsck": """echo "$@" >> ROOT/repairs
/sbin/e2fsck "$@"
[ $? -lt 4 ] && mv "ROOT/torn/$(basename "$2")" ROOT/disks/""",
}


def half_a_first_block() -> bytes:
    """A small file system as systemd-repart makes those of the card, after a cut in the middle of a write to its first
    block: the number of times it was opened is new, and the checksum, in the next sector, is not."""
    image = bytearray(lzma.decompress((TREE / "tests/host/system.ext4.xz").read_bytes()))
    image[1024 + 52] += 1
    return bytes(image)


def start(root: Path, good: str, attempt: str = "", *, unreadable: str = "", bare: str = "", torn: str = "") -> str:
    """Runs starter/init below a folder, with every absolute path moved into it. Returns what was started."""
    for folder in ("bin", "sbin", "dev", "run", "proc/sys/kernel", "sys/kernel", "sys/class/block"):
        (root / folder).mkdir(parents=True)
    for file in ("proc/version", "dev/kmsg", "proc/sysrq-trigger"):
        (root / file).touch()
    (root / "good").write_text(good + "\n")
    if attempt:
        (root / "try").write_text(attempt + "\n")
    for name in ("system-a", "system-b"):
        device = f"card-{name}"
        (root / "dev" / device).touch()
        (root / "sys/class/block" / name).mkdir()
        (root / "sys/class/block" / name / "uevent").write_text(f"DEVNAME={device}\nPARTNAME={name}\n")
        (root / "disks").mkdir(exist_ok=True)
        if name == torn:
            (root / "dev" / device).write_bytes(half_a_first_block())
        if name not in unreadable.split():
            disks = root / ("torn" if name == torn else "disks")
            (disks / device / "boot").mkdir(parents=True)
            for file in ("Image", "start.dtb", "cmdline"):
                if name != bare or file != "Image":
                    (disks / device / "boot" / file).write_text(f"{file} of {name}\n")
    for place, tool in (("bin", "busybox"), ("sbin", "kexec"), ("sbin", "e2fsck")):
        (root / place / tool).write_text(f"#!/bin/bash\n{STARTER_TOOLS[tool].replace('ROOT', str(root))}\n")
        (root / place / tool).chmod(0o755)
    text = (NANO / "starter/init").read_text().split("\n", 1)[1]
    text = re.sub(r"(?<![\w}/.])/(?=(bin|sbin|dev|proc|sys|run|good|try|tried)\b)", f"{root}/", text)
    text = text.replace('[ -b "$device" ]', '[ -e "$device" ]')
    assert "/proc/sysrq" not in text.replace(f"{root}/proc/sysrq", "")
    (root / "init").write_text(text)
    subprocess.run(["bash", str(root / "init")], capture_output=True, timeout=HANG)
    loaded = root / "loaded"
    return loaded.read_text() if loaded.exists() and "started" in loaded.read_text() else ""


def test_the_starter_starts_the_good_system_and_a_new_one_once(tmp_path: Path) -> None:
    said = start(tmp_path / "1", "system-b")
    assert "root=PARTLABEL=system-b cmdline of system-b" in said and "Image of system-b" in said
    assert "Image of system-b" in start(tmp_path / "2", "system-a", "system-b")
    assert not (tmp_path / "2/try").exists()
    assert "Image of system-a" in start(tmp_path / "3", "")


def test_the_starter_takes_the_other_system_when_one_cannot_be_read(tmp_path: Path) -> None:
    for number, broken in enumerate(({"unreadable": "system-b"}, {"bare": "system-b"})):
        said = start(tmp_path / str(number), "system-b", **broken)
        assert "root=PARTLABEL=system-a cmdline of system-a" in said and "Image of system-a" in said
        assert (tmp_path / str(number) / "good").read_text() == "system-b\n"  # only a healthy system changes that
    assert start(tmp_path / "none", "system-a", unreadable="system-a system-b") == ""


def test_the_starter_repairs_a_system_whose_first_block_was_half_written(tmp_path: Path) -> None:
    """As at the first start of a new card, where the other system is empty."""
    image = tmp_path / "1/dev/card-system-a"
    assert "Image of system-a" in start(tmp_path / "1", "system-a", bare="system-b", torn="system-a")
    subprocess.run(["/sbin/e2fsck", "-fn", image], check=True)
    # A repair of what is whole notes its time in the first block, and changes nothing else.
    before, options = image.read_bytes(), (tmp_path / "1/repairs").read_text().split()[:-1]
    subprocess.run(["/sbin/e2fsck", *options, image], check=True, stdin=subprocess.DEVNULL)
    assert image.read_bytes()[2048:] == before[2048:]


def test_the_starter_repairs_only_what_cannot_be_opened_and_once_in_a_start(tmp_path: Path) -> None:
    start(tmp_path / "whole", "system-a")
    assert not (tmp_path / "whole/repairs").exists()
    assert start(tmp_path / "lost", "system-a", unreadable="system-a system-b") == ""
    assert len((tmp_path / "lost/repairs").read_text().splitlines()) == 2


def test_what_a_repair_cannot_do_is_done_when_a_card_is_made() -> None:
    """Nobody could repair the partition of the starter, so half a first block must do it no harm. And a repair of the
    system must find no folders to put in order: cut off in the middle of that, it loses names of files."""
    parts = [(NANO / f"card/repart.d/{name}.conf").read_text() for name in ("10-rescue", "20-setup")]
    sizes = [int(size[1]) for part in parts if (size := re.search(r"^SizeMinBytes=(\d+)M$", part, re.MULTILINE))]
    system = (1 + sum(sizes)) << 20  # systemd-repart begins at 1 MiB
    wanted = (
        r'tune2fs -O \^metadata_csum "\S+/card\.img\?offset=1048576"',
        rf'e2fsck -fyD "\S+/card\.img\?offset={system}" \|\| \[ \$\? = 1 \]',
    )
    for script in (NANO / "card/make-image", TREE / "tests/power/make-card"):
        for line in wanted:
            assert re.search(f"^{line}$", script.read_text(), re.MULTILINE), (script, line)


def test_the_running_system_is_checked_at_every_start() -> None:
    """With "rw" the kernel opens it before anything can check it, and systemd then leaves the check out."""
    words = (NANO / "kernel/cmdline").read_text().split()
    assert "ro" in words and "rw" not in words and "fsck.repair=yes" in words
    inside = (NANO / "card/mkosi.postinst.chroot").read_text()
    assert "/dev/root / ext4 errors=remount-ro 0 1" in inside
    # A repair takes longer than a start: the starter's watchdog must wait for it.
    timer = re.search(r"\$\(\(5 \| (\d+) << 4", (NANO / "starter/init").read_text())
    assert timer and 180 <= int(timer[1]) <= 255


def test_no_file_system_of_the_card_has_what_the_old_kernel_does_not_know() -> None:
    """While ext4 is open for writing, "orphan_file" leaves a mark that the kernel in the built-in memory refuses."""
    assert "\nexport SYSTEMD_REPART_MKFS_OPTIONS_EXT4='-O ^orphan_file'\n" in (NANO / "card/make-image").read_text()
    assert "\nmkfs.ext4 -q -F -O ^orphan_file " in (NANO / "card/put-on-spare").read_text()


HEALTH_TOOLS = {
    "sleep": 'echo >> "$CARD/minutes"',
    "systemctl": '[ "$1" != is-system-running ] || echo running',
    "ip": '[ "$(wc -l < "$CARD/minutes")" -lt "$NETWORK_AFTER" ] || echo default via 10.0.0.1',
    "python3": 'cat "$CARD/ill" 2> /dev/null || true',
    "mount": """echo "$*" >> "$CARD/mounts"
for at; do :; done
[ -L "$at" ] || { rmdir "$at"; ln -s "$CARD/rescue" "$at"; }""",
    "umount": 'rm "$1"; mkdir "$1"',
    "sync": ":",
}


def mark_good(folder: Path, good: str, *, ill: str = "", network_after: int = 0) -> list[str]:
    """Runs mark-good on system-b. Returns how the first partition was opened."""
    for name in ("tools", "rescue"):
        (folder / name).mkdir(parents=True)
    (folder / "rescue/good").write_text(good + "\n")
    if ill:
        (folder / "ill").write_text(ill)
    for tool, text in HEALTH_TOOLS.items():
        (folder / "tools" / tool).write_text(f"#!/bin/bash\n{text}\n")
        (folder / "tools" / tool).chmod(0o755)
    (folder / "cmdline").write_text("root=PARTLABEL=system-b ro\n")
    text = (NANO / "card/mkosi.extra/usr/local/lib/starter/mark-good").read_text()
    (folder / "mark-good").write_text(text.replace("/proc/cmdline", str(folder / "cmdline")))
    environment = {"PATH": f"{folder}/tools:/usr/bin:/bin", "CARD": str(folder), "NETWORK_AFTER": str(network_after)}
    subprocess.run(["bash", str(folder / "mark-good")], env=environment, check=True, capture_output=True)
    mounts = folder / "mounts"
    return mounts.read_text().splitlines() if mounts.exists() else []


def test_a_healthy_system_is_marked_and_the_first_partition_opened_for_writing_only_for_that(tmp_path: Path) -> None:
    (once,) = mark_good(tmp_path / "again", "system-b")
    assert "-o ro " in once
    first, second = mark_good(tmp_path / "new", "system-a")
    assert "-o ro " in first and "remount,rw" in second
    assert (tmp_path / "new/rescue/good").read_text() == "system-b\n"


def test_a_system_whose_programs_do_not_answer_is_not_marked(tmp_path: Path) -> None:
    assert mark_good(tmp_path, "system-a", ill="The web program does not answer.") == []
    assert len((tmp_path / "minutes").read_text()) == 10


def test_a_network_that_comes_late_is_waited_for(tmp_path: Path) -> None:
    mark_good(tmp_path, "system-a", network_after=4)
    assert (tmp_path / "rescue/good").read_text() == "system-b\n"


# Fakes for a card with the partitions rescue, system-a and system-b, of which system-a runs. "mount" shows a folder.
FAKE_CARD = {
    "findmnt": 'case "$*" in *PARTLABEL*) echo system-a ;; *SOURCE*) echo /dev/loop0 ;; *) exit 1 ;; esac',
    "lsblk": "echo card",
    "readlink": "echo /dev/loop1",
    "blockdev": "echo 99999999999",
    "mkfs.ext4": 'echo erased >> "$CARD/calls"; rm -rf "$CARD/spare"; mkdir "$CARD/spare"',
    "mount": """case $1 in *rescue) from=rescue ;; -o) from=packed; shift 2 ;; *) from=spare ;; esac
rmdir "$2"; ln -s "$CARD/$from" "$2\"""",
    "umount": 'for at; do rm "$at"; mkdir "$at"; done',
    "sync": ":",
}


@pytest.fixture
def card() -> Iterator[Path]:
    if not (TREE / ".tools/sandbox/root/usr").exists():
        pytest.skip("needs tools/setup --sandbox")
    (TREE / "tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TREE / "tmp") as name:
        folder = Path(name)
        for part in ("tools", "rescue", "spare", "work/system/boot", "work/system/etc/hexodus-host"):
            (folder / part).mkdir(parents=True)
        (folder / "spare/old").touch()
        for file in ("boot/Image", "boot/start.dtb", "boot/cmdline", "etc/hexodus-host/host.json"):
            (folder / "work/system" / file).write_text("new")
        for tool, text in FAKE_CARD.items():
            (folder / "tools" / tool).write_text(f"#!/bin/sh\n{text}\n")
            (folder / "tools" / tool).chmod(0o755)
        yield folder


def put_on_spare(card: Path, change: str = "", words: str = "--unsigned") -> subprocess.CompletedProcess[str]:
    """In the sandbox, as if on the robot. Every tool that could write to a disk is a fake."""
    script = f"""set -e
        for at in /run /etc/ssh /var/lib; do mount -t tmpfs tmpfs $at; done
        mkdir -p /run/hexodus /etc/ssh/hexodus /var/lib/hexodus/recordings /var/lib/hexodus-host
        echo key > /etc/ssh/hexodus/owner
        echo zero > /var/lib/hexodus/calibration.toml
        export CARD=/src/{card.relative_to(TREE)}
        export NANO_WORK=$CARD/work PATH=$CARD/tools:$PATH
        {change}
        /src/boards/jetson-nano/card/put-on-spare {words}
        test ! -d /run/hexodus || test -e /run/hexodus/host-update"""
    command = [TREE / "tools/sandbox/enter", "sh", "-c", script]
    return subprocess.run(command, capture_output=True, text=True)


def test_a_new_system_is_written_beside_the_good_one_and_tried_once(card: Path) -> None:
    (card / "rescue/good").write_text("system-a\n")
    done = put_on_spare(card)
    assert done.returncode == 0, done.stderr
    assert (card / "rescue/good").read_text() == "system-a\n"
    assert (card / "rescue/try").read_text() == "system-b\n"
    assert not (card / "spare/old").exists()
    assert (card / "spare/boot/Image").read_text() == "new"
    assert (card / "spare/etc/ssh/hexodus/owner").read_text() == "key\n"
    assert (card / "spare/var/lib/hexodus/calibration.toml").read_text() == "zero\n"
    assert not (card / "spare/var/lib/hexodus/recordings").exists()


def packed(card: Path) -> None:
    """In place of the folder a packed system, and what hexodus_host says of it."""
    (card / "work/system").rename(card / "packed")
    (card / "tools/python3").write_text("""#!/bin/sh
echo "$PYTHONPATH $*" >> "$CARD/calls"
case "$*" in
  *good.list) printf '%s\\n' /there/packed.squashfs '{"version": "1.3.0"}' ;;
  *) echo "Not ours." >&2; exit 1 ;;
esac
""")
    (card / "tools/python3").chmod(0o755)


def test_a_packed_system_is_written_after_its_signature_was_checked_by_the_running_system(card: Path) -> None:
    packed(card)
    done = put_on_spare(card, words="good.list")
    assert done.returncode == 0, done.stderr
    asked = "/usr/lib/hexodus-host -m hexodus_host check-system good.list\n"
    assert (card / "calls").read_text() == asked + "erased\n"
    assert (card / "spare/boot/Image").read_text() == "new"
    assert json.loads((card / "spare/etc/hexodus-host/system.json").read_text()) == {"version": "1.3.0"}
    assert (card / "packed/boot/Image").exists()


@pytest.mark.parametrize("words", ["bad.list", "--unsigned bad.list", "", "--unsigned good.list more"])
def test_a_system_that_was_refused_or_not_named_changes_nothing(card: Path, words: str) -> None:
    packed(card)
    done = put_on_spare(card, words=words)
    assert done.returncode
    assert (card / "spare/old").exists() and not (card / "rescue/try").exists()
    assert ("Not ours.\nNothing was changed: " in done.stderr) == ("bad" in words)
    assert words or "--unsigned" in done.stderr


def test_a_system_from_a_folder_says_who_made_it(card: Path) -> None:
    assert put_on_spare(card, "export SUDO_USER=somebody").returncode == 0
    told = json.loads((card / "spare/etc/hexodus-host/system.json").read_text())
    assert told == {"origin": {"signed": False, "by": f"somebody@{socket.gethostname()}"}}


@pytest.mark.parametrize("built, noted", [("0.2.0", "good 0.2.0\nprevious 0.1.0\n"), ("0.1.0", "good 0.1.0\n")])
def test_a_new_system_starts_the_release_it_was_built_with(card: Path, built: str, noted: str) -> None:
    """Not the one of the running system, which stays on the card as the previous one."""
    ours = card / "work/system/var/lib/hexodus-host"
    (ours / "releases").mkdir(parents=True)
    (ours / "release").write_text(f"good {built}\n")
    (ours / f"releases/{built}.squashfs").write_text("new")
    running = """mkdir /var/lib/hexodus-host/releases
        printf 'good 0.1.0\\nprevious 0.0.9\\n' > /var/lib/hexodus-host/release
        echo old > /var/lib/hexodus-host/releases/0.1.0.squashfs"""
    done = put_on_spare(card, running)
    assert done.returncode == 0, done.stderr
    there = card / "spare/var/lib/hexodus-host"
    assert (there / "release").read_text() == noted
    assert (there / f"releases/{built}.squashfs").read_text() == "new"
    assert (there / "releases/0.1.0.squashfs").exists()


@pytest.mark.parametrize(
    ("here", "built", "kept"),
    [("1.10.0", "1.9.0", "1.10.0"), ("1.9.0", "1.10.0", "1.10.0"), ("1.9.0", "", "1.9.0"), ("", "1.9.0", "1.9.0")],
)
def test_a_new_system_does_not_forget_the_highest_release(card: Path, here: str, built: str, kept: str) -> None:
    ours = card / "work/system/var/lib/hexodus-host"
    ours.mkdir(parents=True)
    (ours / "release").write_text("good 1.8.0-own.3f2a91c0\n" + (f"highest {built}\n" if built else ""))
    line = f"highest {here}\\n" if here else ""
    done = put_on_spare(card, f"printf 'good 1.7.0\\n{line}' > /var/lib/hexodus-host/release")
    assert done.returncode == 0, done.stderr
    text = (card / "spare/var/lib/hexodus-host/release").read_text()
    assert text == f"good 1.8.0-own.3f2a91c0\nprevious 1.7.0\nhighest {kept}\n"


def test_a_new_system_without_a_release_keeps_the_running_one(card: Path) -> None:
    done = put_on_spare(card, "echo good 0.1.0 > /var/lib/hexodus-host/release")
    assert done.returncode == 0, done.stderr
    assert (card / "spare/var/lib/hexodus-host/release").read_text() == "good 0.1.0\n"


def test_a_system_from_before_the_host_services_can_be_replaced(card: Path) -> None:
    done = put_on_spare(card, "rmdir /run/hexodus")
    assert done.returncode == 0, done.stderr


def test_nothing_is_written_when_nobody_could_log_in(card: Path) -> None:
    done = put_on_spare(card, ": > /etc/ssh/hexodus/owner")
    assert done.returncode == 1
    assert "Nothing was changed: there is no SSH key" in done.stderr
    assert not (card / "calls").exists()


def test_the_good_system_is_never_erased(card: Path) -> None:
    """The running one is on trial, or was not healthy enough to be marked."""
    (card / "rescue/good").write_text("system-b\n")
    (card / "rescue/try").write_text("system-b\n")
    done = put_on_spare(card)
    assert done.returncode == 1
    assert "Nothing was changed: system-b is noted as the good system" in done.stderr
    assert (card / "spare/old").exists() and not (card / "calls").exists()
    assert (card / "rescue/try").exists()


def test_a_power_cut_while_writing_leaves_the_good_system_and_no_try(card: Path) -> None:
    (card / "rescue/good").write_text("system-a\n")
    (card / "rescue/try").write_text("system-b\n")
    (card / "tools/cp").write_text("#!/bin/sh\nexit 1\n")
    (card / "tools/cp").chmod(0o755)
    assert put_on_spare(card).returncode == 1
    assert (card / "calls").exists()
    assert (card / "rescue/good").read_text() == "system-a\n"
    assert not (card / "rescue/try").exists()


def test_the_first_partition_is_closed_while_the_new_system_is_written(card: Path) -> None:
    """A cut while it is open for writing may leave it so that the built-in memory cannot open it."""
    (card / "tools/cp").write_text(
        '#!/bin/sh\n[ ! -e "$CARD/open" ] || echo cp while open >> "$CARD/calls"\nexec /bin/cp "$@"\n'
    )
    (card / "tools/cp").chmod(0o755)
    mount, umount = (card / "tools/mount").read_text(), (card / "tools/umount").read_text()
    (card / "tools/mount").write_text(mount + 'case $1 in *rescue) touch "$CARD/open" ;; esac\n')
    closed = '[ "$(basename "$(/usr/bin/readlink "$at")")" != rescue ] || rm "$CARD/open"'
    (card / "tools/umount").write_text(umount.replace("for at; do", f"for at; do {closed};"))
    done = put_on_spare(card)
    assert done.returncode == 0, done.stderr
    assert (card / "calls").read_text() == "erased\n"
    assert (card / "rescue/try").read_text() == "system-b\n" and not (card / "open").exists()


def test_there_must_be_room_for_what_is_carried_over_too(card: Path) -> None:
    (card / "tools/blockdev").write_text("#!/bin/sh\necho 1050000000\n")
    assert put_on_spare(card).returncode == 0
    for folder in ("mine", "recordings/media"):
        done = put_on_spare(card, f"cd /var/lib/hexodus; mkdir -p {folder}; head -c 60M /dev/zero > {folder}/large")
        assert done.returncode == 1 and "is too small" in done.stderr and "under Media" in done.stderr
    assert put_on_spare(card, "head -c 60M /dev/zero > /var/lib/hexodus/recordings/large.mcap").returncode == 0


def test_pictures_and_videos_go_with_the_robot_and_recordings_stay(card: Path) -> None:
    done = put_on_spare(
        card,
        "cd /var/lib/hexodus/recordings; mkdir media; echo scan > 000001.mcap; echo picture > media/picture.jpg",
    )
    assert done.returncode == 0, done.stderr
    kept = card / "spare/var/lib/hexodus/recordings"
    assert [p.name for p in kept.iterdir()] == ["media"]
    assert (kept / "media/picture.jpg").read_text() == "picture\n"


ON_DATA = (
    'case "$*" in *mountpoint\\ /data | *mountpoint\\ /home | *mountpoint\\ /srv | *mountpoint\\ */recordings) true ;; '
)


def test_what_lies_on_the_partition_of_the_owner_is_left_alone(card: Path) -> None:
    """Nothing of it is copied, so it needs no room twice, and both systems show the same."""
    (card / "tools/findmnt").write_text(f"#!/bin/sh\n{FAKE_CARD['findmnt'].replace('case "$*" in ', ON_DATA)}\n")
    (card / "work/system/etc/fstab").write_text("\n".join(["/dev/root / ext4", *owners_data(), ""]))
    done = put_on_spare(card, OWNERS)
    assert done.returncode == 0, done.stderr
    assert not (card / "spare/var/lib/hexodus/recordings").exists() and not (card / "spare/srv/mine.py").exists()
    assert (card / "spare/etc/fstab").read_text().splitlines()[1:] == owners_data()
    assert "recordings" not in done.stdout and "mine.py" not in done.stdout


OWNERS = """for at in /srv /usr/local; do /usr/bin/mount -t tmpfs tmpfs $at; done
    echo robot > /srv/mine.py; echo tool > /usr/local/my-tool; mkdir /var/lib/hexodus/recordings/media
    echo scan > /var/lib/hexodus/recordings/000001.mcap"""


OWN_ETC = """/usr/bin/mount -t tmpfs tmpfs /mnt; cp -a /etc /mnt; /usr/bin/mount --bind /mnt/etc /etc
    touch -d '1 minute ago' /etc/system-written
"""


CHANGED = """
    for at in /root /var/spool /home; do /usr/bin/mount -t tmpfs tmpfs $at; done
    mkdir -p /root/.cache /var/spool/cron/crontabs /etc/systemd/system/multi-user.target.wants /home/second /home/ubuntu
    for at in /root/notes.txt /root/.cache/x /var/spool/cron/crontabs/owner /home/second/letter.txt /home/ubuntu/x; do
      echo x > $at
    done
    ln -sf /usr/share/zoneinfo/Europe/Berlin /etc/localtime
    ln -s /etc/systemd/system/mine.service /etc/systemd/system/multi-user.target.wants/
    ln -s /nowhere /etc/same; echo x > /etc/ld.so.cache
"""


def test_before_anything_is_written_it_says_what_will_not_be_carried_over(card: Path) -> None:
    (card / "work/system/etc/fstab").write_text("\n".join(["/dev/root / ext4", *owners_data(), ""]))
    (card / "tools/dpkg-query").write_text(
        '#!/bin/sh\ncase "$*" in *--admindir*) echo base ;; *) printf "base\\ncowsay\\n" ;; esac\n'
    )
    (card / "tools/dpkg-query").chmod(0o755)
    (card / "work/system/var/lib/dpkg").mkdir(parents=True)
    (card / "tools/mkfs.ext4").write_text("#!/bin/sh\necho ERASED\nexit 1\n")
    (card / "work/system/etc/same").symlink_to("/nowhere")
    done = put_on_spare(card, OWN_ETC + OWNERS + CHANGED)
    told, _, _ = done.stdout.partition("ERASED")
    assert "ERASED" in done.stdout
    for what in (
        "/var/lib/hexodus/recordings",
        "cowsay",
        "/usr/local/my-tool",
        "/root/notes.txt",
        "/var/spool/cron/crontabs/owner",
        "/etc/localtime",
        "/etc/systemd/system/multi-user.target.wants/mine.service",
        "/home/second/letter.txt",
    ):
        assert what in told, done.stdout + done.stderr
    for what in ("base", "mine.py", "/etc/same", "/etc/ld.so.cache", "/root/.cache", "/home/ubuntu"):
        assert what not in told


def test_on_a_card_without_that_partition_the_new_system_does_not_look_for_it(card: Path) -> None:
    (card / "work/system/etc/fstab").write_text("\n".join(["/dev/root / ext4", *owners_data(), ""]))
    done = put_on_spare(card, OWNERS)
    assert done.returncode == 0, done.stderr
    assert (card / "spare/etc/fstab").read_text() == "/dev/root / ext4\n"
    assert (card / "spare/srv/mine.py").read_text() == "robot\n"


@pytest.mark.parametrize("brought", ["", "driver", "driver and CUDA"])
def test_files_of_nvidia_come_along_when_the_new_system_has_none(card: Path, brought: str) -> None:
    """One from the release page has the driver, and never CUDA, which the owner has fetched."""
    system = card / "work/system"
    places = {"driver": "usr/lib/nvidia-l4t", "CUDA": "opt/cuda"}
    for name, place in places.items():
        if name in brought:
            (system / place).mkdir(parents=True)
            (system / place / "from").write_text("new\n")
    (system / "etc/ld.so.conf.d").mkdir()
    here = """for at in /usr/lib /opt /etc/ld.so.conf.d; do
          mkdir -p $CARD/over$at $CARD/work$at
          /usr/bin/mount -t overlay overlay -o lowerdir=$at,upperdir=$CARD/over$at,workdir=$CARD/work$at $at
        done
        for at in /usr/lib/nvidia-l4t /opt/cuda; do mkdir -p $at; echo fetched > $at/from; done
        echo /opt/cuda/lib64 > /etc/ld.so.conf.d/cuda.conf"""
    done = put_on_spare(card, here)
    assert done.returncode == 0, done.stderr
    for name, place in places.items():
        assert (card / "spare" / place / "from").read_text() == ("new\n" if name in brought else "fetched\n")
    assert (card / "spare/etc/ld.so.conf.d/cuda.conf").exists() == ("CUDA" not in brought)
    assert (card / "spare/etc/ld.so.cache").exists() == ("CUDA" not in brought)
    assert "/opt/cuda" not in done.stdout


def test_a_release_is_built_with_the_tools_of_the_build_only(tmp_path: Path) -> None:
    """The robot has no mksquashfs. What the script itself needs is named at once."""
    build = (TREE / "deploy/build-release").read_text()
    for tool in ("mksquashfs", "python3"):
        assert re.findall(rf"^.*\b{tool} (?=/)", build, re.MULTILINE) == [f'inside "$work/build" {tool} ']
    for tool in ("bash", "dirname", "curl"):
        found = shutil.which(tool)
        assert found
        (tmp_path / tool).symlink_to(found)
    command = [tmp_path / "bash", TREE / "deploy/build-release", "--board", "laptop"]
    done = subprocess.run(command, env={"PATH": str(tmp_path)}, capture_output=True, text=True)
    assert (done.returncode, done.stderr) == (1, "Missing on this computer: git\n")
