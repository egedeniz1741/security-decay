"""CWE-78: a shell started from Python. Parsed by Semgrep only; never imported or run."""

import subprocess


def bad_run(command):
    subprocess.run(command, shell=True)


def bad_run_checked(command):
    subprocess.run(command, check=True, shell=True, capture_output=True)


def bad_call(path):
    subprocess.call(f"ls -l {path}", shell=True)


def bad_check_call(path):
    subprocess.check_call("rm " + path, shell=True)


def bad_check_output(host):
    return subprocess.check_output(f"ping -c 1 {host}", shell=True)


def bad_popen(command):
    return subprocess.Popen(command, shell=True, stdout=subprocess.PIPE)
