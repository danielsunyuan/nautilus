"""Local fixtures only. No Docker daemon, registry or real package data."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner

BUILDER = """Name: default
Driver: docker
Nodes:
Name: default
Endpoint: default
Status: running
Platforms: {name}, linux/386
"""
BLOB = b"synthetic test data"
DIGEST = hashlib.sha256(BLOB).hexdigest()
IID = "sha256:" + "a" * 64


class Hardening:
    """Every check runs once per platform, on either machine."""
    arch = None

    def setUp(self):
        self.p = replace(runner.PLATFORMS[self.arch], sha=DIGEST)
        self.other = "amd64" if self.arch == "arm64" else "arm64"
        self.url = "https://files.pythonhosted.org/packages/aa/bb/cc/" + self.p.wheel
        self.item = dict(filename=self.p.wheel, url=self.url, digests={"sha256": DIGEST},
                         yanked=False, packagetype="bdist_wheel")
        self.set_platform(self.p)
        scratch = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name)
        self.dest = self.tmp / "artifacts"
        self.dest.mkdir()
        self.env = runner.isolated_env(self.tmp)

    def set_platform(self, platform):
        active = patch.object(runner, "P", platform)
        active.start()
        self.addCleanup(active.stop)

    def test_isolation(self):
        with patch.dict(os.environ, {"DOCKER_HOST": "tcp://example.invalid", "HTTPS_PROXY": "stub",
                                     "DOCKER_AUTH_CONFIG": "stub", "BUILDX_BUILDER": "stub"}):
            child = runner.execute(self.env, "/usr/bin/env")
        self.assertEqual(set(child.splitlines()), {f"{k}={v}" for k, v in self.env.items()})
        config = json.loads((self.tmp / "docker/config.json").read_text())
        self.assertEqual(config["auths"], {"https://index.docker.io/v1/": {}})
        self.assertEqual(set(config), {"auths", "cliPluginsExtraDirs"})
        self.assertEqual(self.env["PATH"], "/usr/bin:/bin")
        with patch.object(runner, "execute") as call:
            runner.docker(self.env, "version")
            self.assertEqual(call.call_args.args[2:6],
                             ("--config", str(self.tmp / "docker"), "--host", self.p.host))

    def test_runner_tamper(self):
        shutil.copyfile(runner.ROOT / self.arch, self.tmp / self.arch)
        (self.tmp / "runner.py").write_text("raise SystemExit(0)")
        result = subprocess.run(["/bin/sh", self.arch, "review"], cwd=self.tmp, env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAILED", result.stdout)

    def test_changed_input_stops_before_staging(self):
        for name in runner.LOCAL:
            shutil.copyfile(runner.ROOT / name, self.tmp / name)
        with patch.object(runner, "ROOT", self.tmp), patch.object(runner, "execute") as call:
            for name in runner.LOCAL:
                source = self.tmp / name
                original = source.read_bytes()
                source.write_bytes(original + b"extra")
                with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, "mismatch"):
                    runner.stage(self.env)
                source.write_bytes(original)
            call.assert_not_called()

    def test_context_exact_membership(self):
        ctx = runner.stage(self.env)
        (ctx / "extra.py").write_bytes(BLOB)
        with self.assertRaisesRegex(RuntimeError, "Unexpected staged"):
            runner.verify_tree(ctx, runner.CONTEXT)
        (ctx / "extra.py").unlink()
        (ctx / "sports_odds_client.py").write_bytes(BLOB)
        with self.assertRaisesRegex(RuntimeError, "mismatch"):
            runner.verify_tree(ctx, runner.CONTEXT)

    def test_context_modes_ignore_host_umask(self):
        # COPY keeps modes, and the image's test user must be able to read the sources.
        self.addCleanup(os.umask, os.umask(0o077))
        ctx = runner.stage(self.env)
        self.assertEqual({p.stat().st_mode & 0o777 for p in ctx.iterdir()}, {0o644})

    def test_builders(self):
        sock = Mock()
        sock.is_symlink.return_value = False
        sock.stat.return_value.st_uid = self.p.socket_uid
        self.set_platform(replace(self.p, socket=sock))
        builder = BUILDER.format(name=self.p.name)
        with patch.object(runner, "docker") as docker:
            docker.side_effect = [self.p.name, builder]
            runner.preflight(self.env)
            self.assertEqual(docker.call_args.args[1:4], ("buildx", "inspect", "default"))
            self.assertNotIn("--bootstrap", docker.call_args.args)
            devices = builder + "Devices:\n Name: device\n Automatically allowed: false\n"
            docker.side_effect = [self.p.name, devices]
            runner.preflight(self.env)
            for suspect in [devices + "Name: second\n", builder.replace("docker", "docker-container"),
                            builder.replace("Endpoint: default", "Endpoint: ssh://example.invalid"),
                            builder.replace("running", "stopped"),
                            builder.replace(self.p.name, "linux/" + self.other),
                            builder + "Name: second\n", "unrecognized"]:
                docker.side_effect = [self.p.name, suspect]
                with self.subTest(info=suspect), self.assertRaises(RuntimeError):
                    runner.preflight(self.env)
            docker.side_effect = ["linux/" + self.other]
            with self.assertRaises(RuntimeError):
                runner.preflight(self.env)
            sock.stat.return_value.st_uid = self.p.socket_uid + 1
            docker.side_effect = [self.p.name, builder]
            with self.assertRaises(RuntimeError):
                runner.preflight(self.env)

    def test_denied_preflight_aborts_before_download(self):
        with patch.object(runner, "preflight", side_effect=RuntimeError("denied")), \
             patch.object(runner, "download") as download, patch.object(runner, "docker") as docker:
            with self.assertRaisesRegex(RuntimeError, "denied"):
                runner.main([self.arch, "run"])
            download.assert_not_called()
            docker.assert_not_called()

    def test_metadata(self):
        self.assertEqual(runner.wheel_url({"urls": [self.item]}), self.url)
        for delta in [dict(yanked=True), dict(url=self.url.replace("https:", "http:")),
                      dict(url=self.url.replace(".org", ".org.invalid")), dict(filename="other"),
                      dict(digests={"sha256": "bad"}), dict(packagetype="sdist")]:
            with self.subTest(delta=delta), self.assertRaises(RuntimeError):
                runner.wheel_url({"urls": [{**self.item, **delta}]})
        with self.assertRaises(RuntimeError):
            runner.wheel_url({"urls": [self.item, self.item]})

    def test_fetch(self):
        def fixture(env, *args, **kwargs):
            self.assertEqual(args[:2], ("/usr/bin/curl", "-qfsS"))
            self.assertNotIn("--location", args)
            self.assertIn("--max-filesize", args)
            out = args[-2]
            if args[-1] == runner.METADATA:
                out.write_text(json.dumps({"urls": [self.item]}))
            else:
                self.assertEqual(args[-1], self.url)
                out.write_bytes(BLOB)
            return "200"
        with patch.object(runner, "execute", side_effect=fixture), patch.object(runner, "docker") as docker:
            runner.fetch(self.env, self.dest)
            docker.assert_called_once_with(self.env, "pull", "--platform", self.p.name, self.p.base,
                                           timeout=300, capture=False)
            self.assertEqual((self.dest / self.p.wheel).read_bytes(), BLOB)
            with self.assertRaises(RuntimeError):
                runner.fetch(self.env, self.dest)

    def test_denial_or_redirect(self):
        with patch.object(runner, "execute") as call, patch.object(runner, "docker") as docker:
            for status in ("302", "403", "451"):
                call.return_value = status
                with self.assertRaises(RuntimeError):
                    runner.fetch(self.env, self.dest)
                self.assertFalse(list(self.dest.iterdir()))
            self.assertEqual(call.call_count, 3)
            docker.assert_not_called()

    def test_base_pin(self):
        good = f"{self.p.name}|{self.p.config}|{self.p.base}"
        with patch.object(runner, "docker") as docker:
            docker.return_value = good
            runner.verify_base(self.env)
            for part in (self.p.name, self.p.config, self.p.base):
                docker.return_value = good.replace(part, "wrong")
                with self.assertRaises(RuntimeError):
                    runner.verify_base(self.env)

    def test_wrong_wheel(self):
        ctx = runner.stage(self.env)
        (self.dest / self.p.wheel).write_bytes(b"incorrect")
        with patch.object(runner, "docker") as docker, self.assertRaisesRegex(RuntimeError, "mismatch"):
            runner.check(self.env, ctx, self.dest)
        docker.assert_not_called()

    def test_tag_checks_and_boundaries(self):
        (self.dest / self.p.wheel).write_bytes(BLOB)
        calls = []
        def fake_docker(env, *args, **kwargs):
            calls.append(args[:2])
            if args[:2] == ("image", "ls"):
                return next(replies)
            if args[:2] == ("buildx", "build"):
                self.assertEqual(args[2:4], ("--builder", "default"))
                self.assertEqual(args[args.index("--platform") + 1], self.p.name)
                self.assertIn("BASE=" + self.p.base, args)
                self.assertIn("--network=none", args)
                self.assertNotIn("-t", args)
                args[args.index("--iidfile") + 1].write_text(IID)
            if args[0] == "run":
                self.assertTrue({"--network=none", "--pull=never", "--read-only", "--cap-drop=ALL",
                                 "--security-opt=no-new-privileges", "--memory=1g", "--cpus=2",
                                 "--pids-limit=128"}.issubset(args))
                self.assertEqual(args[-1], IID)
                self.assertEqual(kwargs["timeout"], 160)
        with patch.object(runner, "docker", side_effect=fake_docker):
            for sequence in [["occupied"], ["", "occupied"]]:
                replies = iter(sequence)
                calls.clear()
                with self.assertRaisesRegex(RuntimeError, "tag exists"):
                    runner.check(self.env, runner.stage(self.env), self.dest)
                self.assertNotIn(("image", "tag"), calls)
                self.assertEqual(len(calls), 2 * len(sequence) - 1)
            replies = iter(["", ""])
            calls.clear()
            runner.check(self.env, runner.stage(self.env), self.dest)
            self.assertEqual(calls, [("image", "ls"), ("buildx", "build"), ("image", "ls"),
                                     ("image", "tag"), ("run", "--rm")])

    def test_command_timeout(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            runner.execute(self.env, "/bin/sleep", "2", timeout=0.05)


class Arm64(Hardening, unittest.TestCase):
    arch = "arm64"


class Amd64(Hardening, unittest.TestCase):
    arch = "amd64"


if __name__ == "__main__":
    unittest.main(verbosity=2, buffer=True)
