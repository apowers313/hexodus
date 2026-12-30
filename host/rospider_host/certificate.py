"""The robot's own certificate, for HTTPS (ARCHITECTURE.md, section 14).

A signer is made, signs one certificate, and its key is deleted: it can never sign anything else, so an owner who
installs it in a browser trusts this one certificate and no other. `certificate.pem` holds both, the robot's first.
"""

import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rospider_host.files import Place, ToolFailed, run, write

DAYS = 825  # the most that Apple's systems accept
RENEW = timedelta(days=30)
OLDEST = datetime(2026, 12, 30, tzinfo=UTC)  # this program was written then, so an earlier clock is wrong
CONFIG = """
[ca]
default_ca = one
[one]
database = {folder}/index
new_certs_dir = {folder}
rand_serial = yes
default_md = sha256
policy = any
unique_subject = no
[any]
commonName = supplied
[signer]
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign
subjectKeyIdentifier = hash
[robot]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = DNS:{name}.local, DNS:{name}
[req]
distinguished_name = none
[none]
"""


def folder(place: Place) -> Path:
    return place.secrets / "web"


def today(released: datetime | None) -> datetime:
    """The clock, unless it is behind the release or absurdly far ahead: nothing may have set it yet."""
    now, least = datetime.now(UTC), max(OLDEST, released or OLDEST)
    return now if least <= now < least + timedelta(days=3650) else least


def ends(file: Path) -> datetime | None:
    """None when there is no certificate that can be read."""
    try:
        said = run("openssl", "x509", "-in", file, "-noout", "-enddate").strip().partition("=")[2]
    except ToolFailed:
        return None
    return datetime.strptime(said, "%b %d %H:%M:%S %Y %Z").replace(tzinfo=UTC)


def fits(file: Path, name: str, now: datetime) -> bool:
    end = ends(file)
    if end is None or end - RENEW < now or not (file.parent / "certificate-key.pem").exists():
        return False
    names = run("openssl", "x509", "-in", file, "-noout", "-ext", "subjectAltName").split()
    return f"DNS:{name}.local," in names


def ensure(place: Place, name: str, released: datetime | None = None) -> bool:
    """Makes a certificate where none fits. True when a new one was made."""
    file, now = folder(place) / "certificate.pem", today(released)
    if fits(file, name, now):
        return False
    key, both = make(name, now)
    # Without a certificate a new one is made, so a power cut from here on leaves no pair that does not fit.
    file.unlink(missing_ok=True)
    write(file.with_name("certificate-key.pem"), key, 0o600, "rospider-web")
    write(file, both, 0o600, "rospider-web")
    return True


def make(name: str, now: datetime) -> tuple[str, str]:
    start = now - timedelta(days=1)  # a computer whose clock is a little behind still accepts it
    dates = ["-startdate", f"{start:%Y%m%d%H%M%SZ}", "-enddate", f"{start + timedelta(days=DAYS):%Y%m%d%H%M%SZ}"]
    with tempfile.TemporaryDirectory(dir="/dev/shm") as memory:  # the signer's key never reaches the card
        at = Path(memory)
        (at / "index").touch()
        config = at / "config"
        config.write_text(CONFIG.format(folder=at, name=name), encoding="ascii")
        for who, title in (("signer", f"{name}, made by this robot"), ("robot", f"{name}.local")):
            run(
                "openssl",
                "genpkey",
                "-algorithm",
                "EC",
                "-pkeyopt",
                "ec_paramgen_curve:P-256",
                "-out",
                at / f"{who}.key",
            )
            run("openssl", "req", "-new", "-config", config, "-key", at / f"{who}.key", "-subj", f"/CN={title}",
                "-out", at / f"{who}.request")  # fmt: skip
        sign = ["openssl", "ca", "-batch", "-notext", "-config", config, *dates, "-keyfile", at / "signer.key"]
        run(*sign, "-selfsign", "-extensions", "signer", "-in", at / "signer.request", "-out", at / "signer.pem")
        run(
            *sign,
            "-cert",
            at / "signer.pem",
            "-extensions",
            "robot",
            "-in",
            at / "robot.request",
            "-out",
            at / "robot.pem",
        )
        key, robot, signer = ((at / file).read_text() for file in ("robot.key", "robot.pem", "signer.pem"))
    return key, robot + signer


def fingerprint(place: Place) -> str:
    """As browsers show it: SHA-256 of the robot's certificate."""
    said = run("openssl", "x509", "-in", folder(place) / "certificate.pem", "-noout", "-fingerprint", "-sha256")
    return said.strip().partition("=")[2]


def signer(place: Place) -> str:
    """The second certificate of the file: the one a browser takes."""
    text = (folder(place) / "certificate.pem").read_text()
    return text[text.index("-----BEGIN", 1) :]
