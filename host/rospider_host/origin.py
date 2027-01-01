"""Who built a release: GitHub's signature, checked with GitHub's own program (ARCHITECTURE.md, 15.1).

`gh` checks the signature, the workflow, the tag and the public log, without a network. It compares repositories only
by name, and a name can be taken by somebody else. So the number of the repository is compared here.
"""

import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, cast

from rospider_host.files import Failed, Place, ToolFailed, read_json, run, write

KEYS = "trusted-root.jsonl"  # the public keys of Sigstore, as host/install delivers them
BUNDLE = ".sigstore.json"  # the signature lies beside the list, under its name and this ending. gh insists on .json
OWNER = re.compile(r"([A-Za-z0-9][A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
# What is stored and shown, in the shapes that GitHub gives it.
REPOSITORY = re.compile(r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100})")
COMMIT = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?")
RUN = re.compile(r"/actions/runs/[0-9]{1,20}(/attempts/[0-9]{1,9})?")
TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,9})?Z")
NOT_OURS = "The signature is not this project's for this release, or it is damaged. Nothing was installed."
# What gh says, with the same exit code as for a wrong signature, when the file with the keys is damaged or empty.
NO_KEYS = re.compile(r'creating Sigstore verifier|no custom verifier found for issuer "sigstore\.dev"')
PUBLIC = "https://fulcio.sigstore.dev"  # signs for public repositories, and everything it signs is in the public log


def check(place: Place, data: bytes, bundle: bytes, hint: str, version: str) -> dict[str, Any]:
    """Where `data` comes from. Raises Failed unless our workflow has built it for the tag of this version.

    `hint` is a repository named in the list: gh asks for its owner. A false one only makes the check fail.
    """
    rule, owner = read_json(place.lib / "trusted-build.json"), OWNER.fullmatch(hint)
    if not isinstance(rule.get("repositories"), list) or not rule.get("workflow") or not rule.get("ref"):
        raise Failed("bad_signature", "This robot has no rule whose releases it takes. Run host/install again.")
    if not owner:
        raise Failed("bad_signature", NOT_OURS)
    built_by = f"/{rule['workflow']}@{rule['ref'].format(version=version)}"
    root = newer if (newer := renewed(place)).exists() else place.lib / KEYS
    # In a folder of its own that only the administrator can open: what is checked is what is used afterward.
    place.host_run.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=place.host_run) as folder:
        file, signature = Path(folder) / "list", Path(folder) / f"list{BUNDLE}"
        file.write_bytes(data)
        signature.write_bytes(bundle)
        alone = ["unshare", "--net"] if os.geteuid() == 0 else []
        try:
            said = run(*alone, place.lib / "gh", "attestation", "verify", file, "--bundle", signature,
                "--custom-trusted-root", root, "--owner", owner[1],
                "--cert-identity-regex", rf"^https://github\.com/[^/@]+/[^/@]+{re.escape(built_by)}$",
                "--deny-self-hosted-runners", "--format", "json",
                env={"PATH": os.defpath, "HOME": folder, "GH_TELEMETRY": "false", "TZ": "UTC"})  # fmt: skip
        except ToolFailed as error:
            print(error, file=sys.stderr)
            answered = error.code == 1 and not NO_KEYS.search(error.said)  # else it did not even look
            why = NOT_OURS if answered else f"This robot cannot check signatures: {error.said}"
            raise Failed("bad_signature", why) from None
    return _ours(said, rule, built_by)


def _ours(said: str, rule: dict[str, Any], built_by: str) -> dict[str, Any]:
    """Everything must hold in one and the same record of the answer."""
    others: list[str] = []
    try:
        for record in cast(list[Any], json.loads(said)):
            result = record["verificationResult"]
            made = result["signature"]["certificate"]
            name = REPOSITORY.fullmatch(made["sourceRepositoryURI"])
            if not name or made["buildSignerURI"] != name[0] + built_by:
                continue
            if made["sourceRepositoryRef"] != built_by.partition("@")[2]:
                continue
            if made["sourceRepositoryIdentifier"] not in rule["repositories"]:
                others.append(name[1])
                continue
            commit, address = made["sourceRepositoryDigest"], made["runInvocationURI"]
            time = result["verifiedTimestamps"][0]["timestamp"]
            in_run = address.startswith(name[0]) and RUN.fullmatch(address[len(name[0]) :])
            if in_run and COMMIT.fullmatch(commit) and TIME.fullmatch(time):
                return {"signed": True, "repository": name[1], "commit": commit, "run": address, "time": time}
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
        print(f"The answer of gh is not understood: {error!r}", file=sys.stderr)
        raise Failed("bad_signature", NOT_OURS) from None
    if others:
        raise Failed("bad_signature", f"Signed by GitHub, but built from {others[0]}, which is not this project.")
    raise Failed("bad_signature", NOT_OURS)


def renewed(place: Place) -> Path:
    """Where newer keys than the delivered ones are kept. The name holds the checksum of the delivered ones: when a
    newer host brings others, what was fetched before them no longer counts."""
    try:
        delivered = (place.lib / KEYS).read_bytes()
    except OSError as error:
        raise Failed("bad_signature", f"This robot cannot check signatures: {error}") from None
    return place.host_var / f"trusted-root-{hashlib.sha256(delivered).hexdigest()[:16]}.jsonl"


def renew(place: Place, said: str) -> None:
    """Keeps the public one of the roots that `gh attestation trusted-root` has fetched and checked."""
    for line in said.splitlines():
        try:
            root = json.loads(line)
            if {one["uri"] for one in root["certificateAuthorities"]} == {PUBLIC} and root["tlogs"] and root["ctlogs"]:
                write(kept := renewed(place), line + "\n")
                for old in place.host_var.glob("trusted-root*.jsonl"):
                    if old != kept:
                        old.unlink()
                return
        except (ValueError, KeyError, TypeError):
            continue
    print("No new keys of Sigstore were found. The last good ones stay in use.", file=sys.stderr)


def told(version: str, origin: dict[str, Any]) -> list[tuple[str, str]]:
    """What a person reads about a release, line by line."""
    if not origin:
        return [("Version", version), ("Origin", "not recorded")]
    if not origin["signed"]:
        when = f", {origin['time']}" if origin.get("time") else ""
        return [("Version", f"{version}, not signed"), ("Put on by", origin["by"] + when)]
    built = [
        ("Built by GitHub from", "repository"),
        ("Commit", "commit"),
        ("Workflow run", "run"),
        ("Signed on", "time"),
    ]
    return [("Version", f"{version}, signed"), *((name, origin[key]) for name, key in built)]
