import subprocess
import sys


def bad_run(name):
    # ruleid: R-018
    subprocess.run("ls " + name, shell=True)


def bad_popen(cmd):
    # ruleid: R-018
    p = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE)
    return p


def bad_check_output(name):
    # ruleid: R-018
    return subprocess.check_output(f"cat {name}", shell=True)


def bad_call():
    # ruleid: R-018
    return subprocess.call("echo hi", shell=True)


def bad_check_call(cmd):
    # ruleid: R-018
    subprocess.check_call(cmd, stdout=subprocess.DEVNULL, shell=True)


def good_list(name):
    # ok: R-018
    subprocess.run(["ls", name], check=True)


def good_explicit_false(name):
    # ok: R-018
    return subprocess.check_output(["cat", name], shell=False)


def good_popen(args):
    # ok: R-018
    return subprocess.Popen(args, stdout=subprocess.PIPE)


def good_lookalike(obj):
    # ok: R-018
    return obj.run("ls", shell=True)
