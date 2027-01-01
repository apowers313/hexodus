"""Who built a release: the real gh with a real signature of GitHub, that of gh's own release, and our part of the rule.

Nothing here uses a network. host/get-gh, which tools/setup runs, keeps the file that was signed.
"""

import json
import re
import runpy
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from tests.host.conftest import Computer

from rospider_host import origin
from rospider_host.files import Failed
from rospider_os.paths import TREE

GH = TREE / "build/gh"
SIGNED = Path(__file__).with_name("gh-itself.sigstore.jsonl")  # the second is of the public Sigstore
NUMBER = "212613049"  # of the repository cli/cli
RULE = {"repositories": [NUMBER], "workflow": ".github/workflows/deployment.yml", "ref": "refs/heads/trunk"}


def use_the_real_gh(computer: Computer) -> None:
    """The network is cut off, as the robot does it."""
    if not GH.exists():
        pytest.skip("needs tools/setup")
    (computer.place.lib / "gh").write_text(f'#!/bin/sh\nexec unshare --map-root-user --net {GH}/gh "$@"\n')


def real(computer: Computer, bundle: str, rule: dict[str, Any], hint: str = "cli/cli", more: bytes = b"") -> object:
    """What our check says to the archive of gh."""
    use_the_real_gh(computer)
    [archive] = GH.glob("*.tar.gz")
    (computer.place.lib / "trusted-build.json").write_text(json.dumps(RULE | rule))
    try:
        return origin.check(computer.place, archive.read_bytes() + more, bundle.encode(), hint, "1.3.0")
    except Failed as failed:
        return failed.message


def test_a_real_signature_of_github_is_accepted_and_read(computer: Computer) -> None:
    bundle = SIGNED.read_text().splitlines()[1]
    assert real(computer, bundle, {}) == {
        "signed": True,
        "repository": "cli/cli",
        "commit": "2f28d66fec4786d7e0fe6e549407932b73435b81",
        "run": "https://github.com/cli/cli/actions/runs/49898843460/attempts/3",
        "time": "2026-12-16T21:43:35Z",
    }


def test_the_real_gh_and_our_part_refuse_everything_else(computer: Computer) -> None:
    other_service, bundle = SIGNED.read_text().splitlines()
    not_logged = json.loads(bundle)
    not_logged["verificationMaterial"]["tlogEntries"] = []
    for what, said in {
        "a byte more": real(computer, bundle, {}, more=b"x"),
        "another workflow": real(computer, bundle, {"workflow": ".github/workflows/release.yml"}),
        "a branch and not the tag": real(computer, bundle, {"ref": "refs/tags/v{version}"}),
        "a false owner": real(computer, bundle, {}, hint="somebody/cli"),
        "a signature of another kind": real(computer, other_service, {}),
        "not in the public log": real(computer, json.dumps(not_logged), {}),
        "no signature": real(computer, "", {}),
    }.items():
        assert said == origin.NOT_OURS, what
    # gh compares names only, and so accepts this one.
    clone = real(computer, bundle, {"repositories": ["1518876204"]})
    assert clone == "Signed by GitHub, but built from cli/cli, which is not this project."


TRIAL = Path(__file__).with_name("trial")  # what docs/how-to/release.md says to keep of the trial at GitHub
BRANCH = "refs/heads/trial-signature"


@pytest.mark.parametrize("name", ["rospider-os-jetson-nano.list", "hexodus-system-jetson-nano.list"])
def test_what_our_workflow_signed_on_a_branch_is_ours_and_no_release(computer: Computer, name: str) -> None:
    listed = TRIAL / "ours" / name
    if not listed.exists():
        pytest.skip("nobody has made the trial at GitHub yet: docs/how-to/release.md")
    with pytest.raises(Failed, match=re.escape(origin.NOT_OURS)):
        checked(computer, listed)
    take_the_branch(computer)
    assert checked(computer, listed)["repository"] == "apowers313/hexodus"


def test_what_the_same_workflow_signed_in_a_copy_of_the_repository_is_not_ours(computer: Computer) -> None:
    listed = TRIAL / "copy/rospider-os-jetson-nano.list"
    if not listed.exists():
        pytest.skip("nobody has made the trial at GitHub yet: docs/how-to/release.md")
    take_the_branch(computer)
    with pytest.raises(Failed, match=r"Signed by GitHub, but built from .*, which is not this project"):
        checked(computer, listed)


def take_the_branch(computer: Computer) -> None:
    file = computer.place.lib / "trusted-build.json"
    file.write_text(json.dumps(json.loads(file.read_text()) | {"ref": BRANCH}))


def checked(computer: Computer, listed: Path) -> dict[str, Any]:
    use_the_real_gh(computer)
    about = json.loads(listed.read_bytes())
    bundle = listed.with_name(listed.name + origin.BUNDLE).read_bytes()
    return origin.check(computer.place, listed.read_bytes(), bundle, about["repository"], about["version"])


def test_the_delivered_keys_do_not_hold_those_of_the_service_for_private_repositories(tmp_path: Path) -> None:
    """It writes no public log. gh is asked for just what that service has signed here, so only the keys are missing."""
    if not GH.exists():
        pytest.skip("needs tools/setup")
    [archive] = GH.glob("*.tar.gz")
    (tmp_path / "it.sigstore.json").write_text(SIGNED.read_text().splitlines()[0])
    command = ["unshare", "--map-root-user", "--net", GH / "gh", "attestation", "verify", archive, "--owner", "cli",
        "--bundle", tmp_path / "it.sigstore.json", "--predicate-type", "https://in-toto.io/attestation/release/v0.2",
        "--cert-identity", "https://dotcom.releases.github.com",
        "--custom-trusted-root", TREE / "host/files/usr/lib/rospider-host/trusted-root.jsonl"]  # fmt: skip
    done = subprocess.run(command, capture_output=True, text=True)
    assert done.returncode == 1 and 'no custom verifier found for issuer "GitHub, Inc."' in done.stderr, done.stderr


def test_the_renewed_keys_are_used_until_others_are_delivered(computer: Computer) -> None:
    bundle = SIGNED.read_text().splitlines()[1]
    delivered = computer.place.lib / "trusted-root.jsonl"
    newer = delivered.read_text()
    log = json.loads(bundle)["verificationMaterial"]["tlogEntries"][0]["logId"]["keyId"]
    root = json.loads(newer)
    older = json.dumps({**root, "tlogs": [one for one in root["tlogs"] if one["logId"]["keyId"] != log]}) + "\n"

    delivered.write_text(older)
    assert real(computer, bundle, {}) == origin.NOT_OURS
    origin.renew(computer.place, newer)
    assert isinstance(real(computer, bundle, {}), dict)

    origin.renew(computer.place, older)  # long ago
    assert real(computer, bundle, {}) == origin.NOT_OURS
    delivered.write_text(newer)  # by a newer host/install, or a newer system
    assert isinstance(real(computer, bundle, {}), dict)
    origin.renew(computer.place, newer)
    assert len(list(computer.place.host_var.glob("trusted-root*"))) == 1


def test_keys_that_cannot_be_read_are_not_the_fault_of_the_signature(computer: Computer) -> None:
    bundle = SIGNED.read_text().splitlines()[1]
    keys = computer.place.lib / "trusted-root.jsonl"
    for damaged in ("", "half", "half\n"):
        keys.write_text(damaged)
        assert "cannot check signatures" in str(real(computer, bundle, {}))
    keys.unlink()
    assert "cannot check signatures" in str(real(computer, bundle, {}))


OURS = "https://github.com/apowers313/hexodus"
MADE = {
    "sourceRepositoryURI": OURS,
    "sourceRepositoryIdentifier": "1518876204",
    "sourceRepositoryRef": "refs/tags/v1.3.0",
    "sourceRepositoryDigest": "5f7a98c0" * 5,
    "buildSignerURI": f"{OURS}/.github/workflows/release.yml@refs/tags/v1.3.0",
    "runInvocationURI": f"{OURS}/actions/runs/49898843460/attempts/1",
}
SEEN = [{"timestamp": "2027-01-14T09:12:00Z"}]
THEIRS = "https://github.com/somebody/hexodus"


def record(seen: object = SEEN, **other: object) -> dict[str, Any]:
    made = {name: value for name, value in (MADE | other).items() if value is not None}
    return {"verificationResult": {"signature": {"certificate": made}, "verifiedTimestamps": seen}}


ANSWERS: dict[str, object] = {
    "another number": [record(sourceRepositoryIdentifier="77")],
    "no number": [record(sourceRepositoryIdentifier=None)],
    "a number that is no text": [record(sourceRepositoryIdentifier=1518876204)],
    "our workflow called from elsewhere": [record(sourceRepositoryURI=THEIRS)],
    "a workflow of theirs with our number": [record(buildSignerURI=MADE["buildSignerURI"].replace(OURS, THEIRS))],
    "a name that only begins with ours": [record(buildSignerURI=MADE["buildSignerURI"].replace(OURS, OURS + "2"))],
    "our workflow called from a branch": [record(sourceRepositoryRef="refs/heads/main")],
    "two that are each half right": [
        record(sourceRepositoryIdentifier="77"),
        record(buildSignerURI=MADE["buildSignerURI"].replace(OURS, THEIRS)),
    ],
    "a run elsewhere": [record(runInvocationURI=f"{THEIRS}/actions/runs/1")],
    "a commit that is none": [record(sourceRepositoryDigest="<b>")],
    "no time": [record(seen=[])],
    "a strange time": [record(seen=[{"timestamp": "today"}])],
    "nothing": [],
    "no list": {"verificationResult": 1},
    "a number": 7,
}


@pytest.mark.parametrize("answer", ANSWERS.values(), ids=ANSWERS)
def test_an_answer_that_is_not_right_in_one_record_is_refused(computer: Computer, answer: object) -> None:
    says(computer, json.dumps(answer))
    with pytest.raises(Failed) as failed:
        origin.check(computer.place, b"list", b"bundle", "apowers313/hexodus", "1.3.0")
    assert failed.value.code == "bad_signature" and failed.value.message


def says(computer: Computer, answer: str) -> None:
    (computer.place.lib / "gh").write_text(f"#!/bin/sh\ncat <<'END'\n{answer}\nEND\n")


def test_the_right_record_counts_beside_others_and_what_is_no_answer_does_not(computer: Computer) -> None:
    def check() -> object:
        return origin.check(computer.place, b"list", b"bundle", "apowers313/hexodus", "1.3.0")

    says(computer, json.dumps([record(sourceRepositoryIdentifier="77"), record()]))
    assert check()
    for wrong in ("", "ok"):
        says(computer, wrong)
        with pytest.raises(Failed):
            check()
    (computer.place.lib / "gh").unlink()
    with pytest.raises(Failed, match="cannot check signatures"):
        check()


def test_a_rule_that_is_no_list_takes_nothing(computer: Computer) -> None:
    """In a text, every part of the number would count as the number."""
    file = computer.place.lib / "trusted-build.json"
    file.write_text(json.dumps(json.loads(file.read_text()) | {"repositories": "1518876204"}))
    says(computer, json.dumps([record(sourceRepositoryIdentifier="8")]))
    with pytest.raises(Failed, match="no rule"):
        origin.check(computer.place, b"list", b"bundle", "apowers313/hexodus", "1.3.0")


@pytest.mark.parametrize("lost", ["trusted-build.json", "trusted-root.jsonl"])
def test_without_the_rule_or_the_keys_everything_is_refused(computer: Computer, lost: str) -> None:
    (computer.place.lib / lost).unlink()
    listed = computer.root / "list"
    listed.write_text('{"version": "1.3.0"}')
    subprocess.run([computer.place.lib / "gh", "sign", listed], check=True)
    bundle = (computer.root / "list.sigstore.json").read_bytes()
    with pytest.raises(Failed):
        origin.check(computer.place, listed.read_bytes(), bundle, "apowers313/hexodus", "1.3.0")


def test_the_rule_as_delivered() -> None:
    """A change here decides whose programs every robot takes."""
    folder = TREE / "host/files/usr/lib/rospider-host"
    assert json.loads((folder / "trusted-build.json").read_text()) == {
        "repositories": ["1518876204"],
        "workflow": ".github/workflows/release.yml",
        "ref": "refs/tags/v{version}",
    }
    [root] = (folder / "trusted-root.jsonl").read_text().splitlines()
    assert {one["uri"] for one in json.loads(root)["certificateAuthorities"]} == {origin.PUBLIC}


def test_host_install_names_the_missing_gh_and_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    program = runpy.run_path(str(TREE / "host/install"))
    used = program["main"].__globals__
    used["GH"] = tmp_path / "gh"
    used["missing"] = lambda root, board: []  # pyright: ignore[reportUnknownLambdaType]
    root = tmp_path / "root"
    words = ["install", "--root", str(root), "--board", "laptop", "--robot", "rospider", "--power", "lipo-3s"]
    monkeypatch.setattr("sys.argv", words)
    assert program["main"]() == 1
    assert "host/get-gh" in capsys.readouterr().err
    assert not root.exists()


def test_get_gh_takes_no_file_with_another_checksum(tmp_path: Path) -> None:
    if not GH.exists():
        pytest.skip("needs tools/setup")
    (tmp_path / "host").mkdir()
    (tmp_path / "build/gh").mkdir(parents=True)
    shutil.copy(TREE / "host/get-gh", tmp_path / "host")
    [archive] = GH.glob("*.tar.gz")
    (tmp_path / "build/gh" / archive.name).write_bytes(archive.read_bytes() + b"x")
    done = subprocess.run([tmp_path / "host/get-gh"], capture_output=True, text=True)
    assert done.returncode == 1 and "Delete" in done.stderr
    assert not (tmp_path / "build/gh/gh").exists()
    shutil.copy(archive, tmp_path / "build/gh")
    assert subprocess.run([tmp_path / "host/get-gh"]).returncode == 0
    assert (tmp_path / "build/gh/gh").stat().st_size > 10**7
