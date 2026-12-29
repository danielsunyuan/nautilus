"""Isolated rc12 evaluation. Use the pinned arm64 (Mac) or amd64 (Atlas) launcher."""
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
METADATA = "https://pypi.org/pypi/nautilus-trader/2.0.0rc12/json"


@dataclass(frozen=True)
class Platform:
    arch: str
    docker: Path
    plugins: Path
    socket: Path
    socket_uid: int
    base: str
    config: str
    wheel: str
    sha: str

    @property
    def host(self):
        return "unix://" + str(self.socket)

    @property
    def name(self):
        return "linux/" + self.arch

    @property
    def lock(self):
        return self.arch + ".lock"


PLATFORMS = {
    # Docker Desktop on the Mac. The socket belongs to the logged-in user.
    "arm64": Platform(
        arch="arm64",
        docker=Path("/Applications/Docker.app/Contents/Resources/bin/docker"),
        plugins=Path("/Applications/Docker.app/Contents/Resources/cli-plugins"),
        socket=Path("/Users/duan/.docker/run/docker.sock"),
        socket_uid=os.getuid(),
        base="python@sha256:251373b7c475f5f42f495b820558fab766b6fda7965d759d25db2f27ebbcc617",
        config="sha256:a39364cda98a913d543afff8ba0ac39a95dda1319a292fd937a31edfa543c9aa",
        wheel="nautilus_trader-2.0.0rc12-cp313-cp313-manylinux_2_34_aarch64.whl",
        sha="4452d5c537acb86b5e1f584ec099ad85725024f46e90eec5d309d32688c96441",
    ),
    # Docker Desktop's WSL integration on Atlas. The socket is root-owned, docker group.
    "amd64": Platform(
        arch="amd64",
        docker=Path("/usr/bin/docker"),
        plugins=Path("/usr/local/lib/docker/cli-plugins"),
        socket=Path("/run/docker.sock"),
        socket_uid=0,
        base="python@sha256:2250ab58be81eeb3fc8bf1aed26c0cf3f3067a82646d2d769e032613e7432d7f",
        config="sha256:11d0a42701dbd7d12a4548bc957e3993ccd34533aec2da16e5fba379fe9078ac",
        wheel="nautilus_trader-2.0.0rc12-cp313-cp313-manylinux_2_34_x86_64.whl",
        sha="61ecd2b0f2c8b3890532385325b969f7e9ac2d35354f615ed03680b689ec0fb7",
    ),
}
P = None  # Selected once in main from the launcher's fixed first argument.

# Independent of working tree and Git index. Update only after source review.
LOCAL = {
    "stage": "f68ffda751d0d43881116a23a4b44e816c045c15fc7a0944b2c3dd6ff8362715",
    "arm64.lock": "0afd3e8d02661bea320ef70f48f67f3125ab8cbbf932762fcdf6b03ee1223eb7",
    "amd64.lock": "c4a3b473f951024eb3159317b65636cae68973da3993c18123a6c2ebb940edf9",
    "Dockerfile": "18ffed039f3f70c8d6573b5a4648f679f3f13957d97ae67058fb212d0aea13e1",
    "bridge.py": "e1b3d8e7ca3d7b15e4e9d24237c04d141bb0aef5516e48159de4931318e29fd2",
    "test_offline.py": "d34ff78594f0ef4a68cf4382deaa3e6e55edc3b44d7a600edd2128766943c1ed",
    "native.py": "1c3d5094d04f41af3952ee56e120459f67b8db6c0afb1022998448f99bf7b755",
}
CONTEXT = {k: v for k, v in LOCAL.items() if k.endswith(".py") or k == "Dockerfile"}
CONTEXT.update({
    "crypto_5m_strategy_library.py": "1875fda4cc87922e596216b34cce7744c79284db8b2c2c29c1ccfb218f55b49a",
    "sports_strategy_library.py": "3d6c97c6940a3b3a8609958512c7623fda9a2c4f58bcea71627ddf3113bd76f0",
    "weather_daily_temperature_strategy_library.py": "4c3321b18827c4f0859019802451f0ccf914d774b5f013b6dbe8b64c2299270b",
    "weather_ensemble_strategy_library.py": "8dbf099578022a3b9f350abf7fb99538714a834a524cfc829b2fbce848513df9",
    "sentinel_signal_models.py": "d7c98b8f648d53321958da4d2eac83d1a6c51195663aeed5a219785a3a23bc22",
    "sports_odds_client.py": "ed4c432e44feb10a0e718e813570c19e31414a2ea9808b4f5d6ef54368dd1556",
})


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def verify(path, expected):
    require(not path.is_symlink() and path.is_file(), f"Unsafe or absent file: {path.name}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    require(digest.hexdigest() == expected, f"SHA-256 mismatch: {path.name}")


def verify_tree(directory, pins):
    require(not directory.is_symlink() and {p.name for p in directory.iterdir()} == pins.keys(),
            "Unexpected staged files")
    for name, digest in pins.items():
        verify(directory / name, digest)


def isolated_env(tmp):
    # Nonempty anonymous auth map suppresses auto-discovery of the host credential store.
    # No helpers on PATH, no inherited HOME, registry settings, Git transport or proxies.
    config = tmp / "docker"
    config.mkdir()
    (config / "config.json").write_text(json.dumps({
        "auths": {"https://index.docker.io/v1/": {}},
        "cliPluginsExtraDirs": [str(P.plugins)],
    }))
    return dict(PATH="/usr/bin:/bin", HOME=str(tmp), TMPDIR=str(tmp), LC_ALL="C",
                DOCKER_CONFIG=str(config), BUILDX_CONFIG=str(tmp / "buildx"),
                GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
                GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")


def execute(env, *args, timeout=30, capture=True):
    with subprocess.Popen(args, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, text=True,
                          stdout=subprocess.PIPE if capture else None, start_new_session=True) as job:
        try:
            output, _ = job.communicate(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            if job.poll() is None:
                os.killpg(job.pid, signal.SIGKILL)
            raise
        require(job.returncode == 0, f"{Path(args[0]).name} exited with {job.returncode}")
        return (output or "").strip()


def stage(env):
    for name, digest in LOCAL.items():
        verify(ROOT / name, digest)
    ctx = Path(execute(env, "/bin/sh", "stage"))
    require(ctx.parent == Path(env["TMPDIR"]) and ctx.name.startswith("nautilus-rc12."),
            "Unexpected context location")
    verify_tree(ctx, CONTEXT)
    for path in ctx.iterdir():
        path.chmod(0o644)  # COPY keeps modes. Do not depend on the host umask or checkout.
    print("PASS source and staged context checksums", flush=True)
    return ctx


def docker(env, *args, **kwargs):
    return execute(env, P.docker, "--config", env["DOCKER_CONFIG"],
                   "--host", P.host, *args, **kwargs)


def preflight(env):
    require(not P.socket.is_symlink() and P.socket.is_socket()
            and P.socket.stat().st_uid == P.socket_uid, "Expected the local Docker Desktop socket")
    platform = docker(env, "version", "--format", "{{.Server.Os}}/{{.Server.Arch}}")
    require(platform == P.name, "Expected Docker Desktop server " + P.name)
    # This installed Buildx has no inspect --format. Never bootstrap or switch a builder.
    info = docker(env, "buildx", "inspect", "default", "--timeout", "15s")
    header, sep, node = info.partition("Nodes:")

    # Buildx lists indented device names underneath Devices, distinct from node names.
    node = re.sub(r"(?m)^Devices:[ \t]*\n(?:[ \t]+Name:[^\n]*\n[ \t]+Automatically allowed:[^\n]*\n)+", "", node)

    def fields(section, key):
        return re.findall(r"(?m)^[ \t]*" + key + r":[ \t]*(.*?)[ \t]*$", section)

    require(sep and fields(header, "Name") == ["default"] and fields(header, "Driver") == ["docker"]
            and len(fields(node, "Name")) == 1 and fields(node, "Endpoint") in (["default"], [P.host])
            and fields(node, "Status") == ["running"]
            and any(P.name in re.split(r"[,\s]+", line) for line in fields(node, "Platforms")),
            f"Expected one running local {P.name} node on the default docker driver")
    print("PASS local Docker Desktop builder", flush=True)


def wheel_url(release):
    matches = [item for item in release["urls"] if item["filename"] == P.wheel]
    require(len(matches) == 1, "Missing or ambiguous PyPI wheel")
    item = matches[0]
    require(item["digests"]["sha256"] == P.sha and item["yanked"] is False
            and item["packagetype"] == "bdist_wheel"
            and re.fullmatch(r"https://files\.pythonhosted\.org/packages/[a-f0-9/]+/"
                             + re.escape(P.wheel), item["url"]), "Unapproved PyPI artifact")
    return item["url"]


def download(env, url, path, seconds, limit):
    status = execute(env, "/usr/bin/curl", "-qfsS", "--proto", "=https", "--connect-timeout", "15",
                     "--max-time", str(seconds), "--max-filesize", str(limit), "--write-out",
                     "%{http_code}", "--output", path, url, timeout=seconds + 10)
    require(status == "200", "Unexpected HTTP response")


def fetch(env, dest):
    require(not any(dest.iterdir()), "Download directory must be empty")
    with tempfile.TemporaryDirectory(dir=dest) as partial:
        metadata = Path(partial) / "release.json"
        download(env, METADATA, metadata, 30, 2 * 1024 * 1024)
        url = wheel_url(json.loads(metadata.read_bytes()))
        wheel = Path(partial) / P.wheel
        download(env, url, wheel, 300, 100 * 1024 * 1024)
        verify(wheel, P.sha)
        os.link(wheel, dest / P.wheel)  # Atomic no-clobber on the same filesystem.
    print("PASS wheel SHA-256", flush=True)
    docker(env, "pull", "--platform", P.name, P.base, timeout=300, capture=False)


def verify_base(env):
    details = docker(env, "image", "inspect", "--format",
                     '{{.Os}}/{{.Architecture}}|{{.Id}}|{{join .RepoDigests ","}}', P.base)
    platform, image_id, refs = details.split("|")
    manifest = P.base.split("@")[1]
    require(platform == P.name and image_id in (P.config, manifest)
            and any(ref.endswith("@" + manifest) for ref in refs.split(",")),
            "Wrong base image digest or architecture")
    print("PASS pinned base " + P.name, flush=True)


def unused(env, tag):
    require(not docker(env, "image", "ls", "--all", "--quiet", tag), "Candidate tag exists")


def check(env, ctx, dest):
    verify(dest / P.wheel, P.sha)
    wheels = ctx / "wheels"
    wheels.mkdir()
    shutil.copyfile(ROOT / P.lock, wheels / "requirements.lock")
    shutil.copyfile(dest / P.wheel, wheels / P.wheel)
    tag = f"nautilus-eval:rc12-{P.arch}-" + secrets.token_hex(16)
    iidfile = Path(env["TMPDIR"]) / "image.id"
    unused(env, tag)
    verify_tree(wheels, {"requirements.lock": LOCAL[P.lock], P.wheel: P.sha})
    require({p.name for p in ctx.iterdir()} == CONTEXT.keys() | {"wheels"}, "Unexpected build input")
    for name, digest in CONTEXT.items():
        verify(ctx / name, digest)
    docker(env, "buildx", "build", "--builder", "default", "--load", "--iidfile", iidfile,
           "--platform", P.name, "--pull=false", "--network=none", "--shm-size=64m",
           "--no-cache", "--progress=plain", "--build-arg", "BASE=" + P.base, ctx,
           timeout=600, capture=False)
    iid = iidfile.read_text().strip()
    require(re.fullmatch("sha256:[a-f0-9]{64}", iid), "Unexpected image ID")
    print("Loaded candidate", iid, flush=True)
    unused(env, tag)
    docker(env, "image", "tag", iid, tag)
    print("Evaluation image", tag, flush=True)
    docker(env, "run", "--rm", "--pull=never", "--platform=" + P.name, "--network=none",
           "--read-only", "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m", "--cap-drop=ALL",
           "--security-opt=no-new-privileges", "--memory=1g", "--memory-swap=1g", "--cpus=2",
           "--pids-limit=128", "--ulimit=nofile=1024:1024", "--ulimit=core=0:0",
           "--log-driver=none", iid, timeout=160, capture=False)


def main(args):
    global P
    require(args and args[0] in PLATFORMS, "Use the arm64 or amd64 launcher")
    P, args = PLATFORMS[args[0]], args[1:]
    action = args[0] if args else "review"
    require((action in ("review", "run") and len(args) <= 1)
            or (action in ("fetch", "check") and len(args) == 2),
            f"usage: sh {P.arch} [review | run | fetch ABS_DIR | check ABS_DIR]")
    with tempfile.TemporaryDirectory(prefix="rc12-control-", dir="/tmp") as tmp:
        env = isolated_env(Path(tmp))
        ctx = stage(env)
        if action == "review":
            print(P.host, P.base, METADATA, P.wheel, P.sha, sep="\n")
            return
        preflight(env)
        dest = Path(tempfile.mkdtemp(prefix="nautilus-artifacts.", dir="/tmp") if action == "run"
                    else args[1])
        require(dest.is_absolute() and dest.is_dir() and not dest.is_symlink()
                and dest.stat().st_uid == os.getuid() and not dest.stat().st_mode & 0o077,
                "Expected a private, user-owned absolute scratch directory")
        print("Artifacts", dest, flush=True)
        try:
            if action in ("run", "fetch"):
                fetch(env, dest)
            verify_base(env)
            if action in ("run", "check"):
                check(env, ctx, dest)
        finally:
            if action == "run" and not any(dest.iterdir()):
                dest.rmdir()


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"STOP {exc}")
