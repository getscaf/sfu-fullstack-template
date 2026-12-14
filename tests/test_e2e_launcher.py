"""Exercise e2e/scripts/e2e-run.sh: venv ownership, rebuilds and locking."""

import fcntl
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from template.e2e import run as e2e


class E2ELauncherTests(unittest.TestCase):
    def launcher_sandbox(self, root):
        """Copy the launcher beside a fake python3 whose venvs log their calls."""
        python3 = shutil.which("python3")
        (root / "e2e" / "scripts").mkdir(parents=True)
        shutil.copy(e2e.E2E_DIR / "scripts" / "e2e-run.sh", root / "e2e" / "scripts")
        (root / "e2e" / "requirements.txt").write_text("pytest\n")
        calls, lock = root / "calls", root / "e2e" / ".venv.lock"
        # The suite records whether a rebuild could take the lock while it runs.
        venv_python = (
            "#!/bin/sh\n"
            f'echo "python $*" >> "{calls}"\n'
            'if [ "$2" = e2e.run ]; then\n'
            f'  "{python3}" -c "import fcntl; fcntl.flock(open(\'{lock}\', \'a\'), '
            f'fcntl.LOCK_EX | fcntl.LOCK_NB)" 2>/dev/null || echo leased >> "{calls}"\n'
            "fi\n"
        )
        fake_bin = root / "bin"
        fake_bin.mkdir()
        (fake_bin / "python3").write_text(
            "#!/bin/sh\n"
            'if [ "$1 $2" = "-m venv" ]; then\n'
            '  for dir; do :; done\n'
            # Like the real command, --clear empties the target directory.
            '  case " $* " in *" --clear "*) rm -rf "$dir"/* "$dir"/.[!.]*;; esac\n'
            f'  echo venv >> "{calls}"; mkdir -p "$dir/bin"\n'
            f"  cat > \"$dir/bin/python\" <<'EOF'\n{venv_python}EOF\n"
            '  chmod +x "$dir/bin/python"; exit 0\n'
            "fi\n"
            # Report another version from the same prefix, as an upgrade would.
            'if [ "$1" = -c ] && [ -n "${SCAF_FAKE_PYTHON_VERSION:-}" ]; then\n'
            '  code=$2; shift 2\n'
            f'  exec "{python3}" -c "import sys; sys.version = \\"$SCAF_FAKE_PYTHON_VERSION\\"\n'
            '$code" "$@"\n'
            "fi\n"
            f'exec "{python3}" "$@"\n'
        )
        (fake_bin / "python3").chmod(0o755)
        tools = {
            str(Path(shutil.which(name)).parent)
            for name in ("bash", "dirname", "cat", "rm", "mkdir", "chmod", "touch")
        }
        env = {
            "PATH": os.pathsep.join([str(fake_bin), *sorted(tools)]),
            "HOME": str(root),
            "IN_NIX_SHELL": "pure",
        }
        command = [shutil.which("bash"), str(root / "e2e/scripts/e2e-run.sh")]
        return command, env, calls, lock

    def test_launcher_does_not_rebuild_the_venv_while_a_suite_uses_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            old = root / "e2e" / ".venv"
            (old / "bin").mkdir(parents=True)
            (old / "bin" / "python").write_text("#!/bin/sh\n")
            (old / "bin" / "python").chmod(0o755)
            (old / ".scaf-e2e-venv").touch()  # created by the launcher, but stale
            with open(lock, "a") as running_suite:
                fcntl.flock(running_suite, fcntl.LOCK_SH)
                process = subprocess.Popen(
                    command,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                try:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        process.wait(timeout=2)
                    self.assertFalse(calls.exists(), "venv rebuilt under a running suite")
                finally:
                    fcntl.flock(running_suite, fcntl.LOCK_UN)
            output = process.communicate(timeout=30)[0]
            self.assertEqual(process.returncode, 0, output)
            self.assertIn("waiting", output)
            lines = calls.read_text().splitlines()
            self.assertEqual(lines[0], "venv")
            self.assertEqual(lines[-2:], ["python -m e2e.run", "leased"])

    def test_warm_launcher_starts_beside_a_running_suite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            first = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(first.returncode, 0, first.stderr)
            with open(lock, "a") as running_suite:
                fcntl.flock(running_suite, fcntl.LOCK_SH)
                second = subprocess.run(
                    command, env=env, capture_output=True, text=True, timeout=10
                )
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(calls.read_text().splitlines().count("venv"), 1)

    def test_activated_managed_venv_holds_the_shared_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            first = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(first.returncode, 0, first.stderr)
            calls.unlink()
            env = {**env, "VIRTUAL_ENV": str(root / "e2e" / ".venv")}
            result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(calls.read_text().splitlines(), ["python -m e2e.run", "leased"])

    def test_launcher_retries_an_interrupted_venv_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            fake = root / "bin" / "python3"
            interrupt = root / "interrupt"
            interrupt.touch()
            # Fail once, after any clearing, as an interrupted build would.
            fake.write_text(
                fake.read_text().replace(
                    '  echo venv >> ',
                    f'  if [ -e "{interrupt}" ]; then rm "{interrupt}"; '
                    'mkdir -p "$dir"; exit 1; fi\n  echo venv >> ',
                    1,
                )
            )
            first = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertNotEqual(first.returncode, 0)
            second = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertIn("venv", calls.read_text().splitlines())

    def test_launcher_rebuilds_the_venv_after_a_python_upgrade_in_place(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            for version, rebuilt in ((None, True), (None, False), ("3.99.0", True)):
                run_env = dict(env)
                if version:
                    run_env["SCAF_FAKE_PYTHON_VERSION"] = version
                calls.unlink(missing_ok=True)
                result = subprocess.run(
                    command, env=run_env, capture_output=True, text=True, timeout=30
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual("venv" in calls.read_text().splitlines(), rebuilt, version)

    def test_launcher_adopts_only_an_empty_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            (root / "e2e" / ".venv").mkdir()
            result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("venv", calls.read_text().splitlines())

    def test_launcher_refuses_a_directory_whose_only_entry_has_an_odd_name(self):
        """A name of only newlines must not make a foreign directory look empty."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            venv = root / "e2e" / ".venv"
            venv.mkdir()
            (venv / "\n").write_text("keep")
            result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("not created by this launcher", result.stderr)
            self.assertEqual((venv / "\n").read_text(), "keep")
            self.assertFalse((venv / ".scaf-e2e-venv").exists())
            self.assertFalse(calls.exists())

    def test_launcher_refuses_a_foreign_directory_in_place_of_its_venv(self):
        """A replacement at the same path, even reusing the inode, is not owned."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            command, env, calls, lock = self.launcher_sandbox(root)
            first = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(first.returncode, 0, first.stderr)
            venv = root / "e2e" / ".venv"
            # Keep the directory, and so its device and inode, but replace its contents.
            for entry in venv.iterdir():
                shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
            (venv / "keep.txt").write_text("keep")
            calls.unlink()
            result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("not created by this launcher", result.stderr)
            self.assertEqual((venv / "keep.txt").read_text(), "keep")
            self.assertFalse(calls.exists())

    def test_launcher_never_clears_a_directory_it_does_not_own(self):
        for kind in ("symlink", "symlink to a stamped venv", "unowned"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                command, env, calls, lock = self.launcher_sandbox(root)
                other = root / "other"
                other.mkdir()
                (other / "keep.txt").write_text("keep")
                venv = root / "e2e" / ".venv"
                if kind.startswith("symlink"):
                    if kind != "symlink":
                        (other / ".scaf-e2e-requirements").write_text("stale\n")
                    venv.symlink_to(other, target_is_directory=True)
                else:
                    shutil.copytree(other, venv)
                result = subprocess.run(
                    command, env=env, capture_output=True, text=True, timeout=30
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("e2e/.venv", result.stderr)
                self.assertFalse(calls.exists())
                self.assertEqual((other / "keep.txt").read_text(), "keep")
                self.assertEqual((venv / "keep.txt").read_text(), "keep")

    def test_launcher_uses_an_active_virtual_environment_without_nix(self):
        launcher = e2e.E2E_DIR / "scripts" / "e2e-run.sh"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls = root / "calls"
            fake_bin = root / "bin"
            venv_bin = root / "venv" / "bin"
            for program, name in ((fake_bin, "nix"), (venv_bin, "python")):
                program.mkdir(parents=True)
                (program / name).write_text(
                    f'#!/bin/sh\necho "{name} $*" >> "{calls}"\n'
                )
                (program / name).chmod(0o755)
            tools = {
                str(Path(shutil.which(name)).parent) for name in ("bash", "dirname")
            }
            env = {
                "PATH": os.pathsep.join([str(fake_bin), *sorted(tools)]),
                "HOME": directory,
                "VIRTUAL_ENV": str(root / "venv"),
            }
            result = subprocess.run(
                [shutil.which("bash"), str(launcher), "--", "-k", "navigation"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                calls.read_text().splitlines(),
                ["python -m e2e.run -- -k navigation"],
            )
