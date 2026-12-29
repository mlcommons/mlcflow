"""Damage the index files in several ways and check that mlc reindex repairs
them. Changes the MLC home in ~/MLC, so only meant for CI."""
import json
import os
import subprocess
import sys

REPOS = os.path.join(os.path.expanduser("~"), "MLC", "repos")


def path(target):
    return os.path.join(REPOS, f"index_{target}.json")


def load(target):
    with open(path(target)) as f:
        return json.load(f)


def summary(target):
    return sorted(
        (e["uid"], str(e["alias"]), os.path.normpath(e["path"]),
         sorted(e["tags"])) for e in load(target))


def damage(target, kind):
    entries = load(target)
    if not entries:
        return
    if kind == "missing":
        del entries[0]
    elif kind == "wrong tags":
        entries[0]["tags"] = ["damaged"]
    else:
        entries.append(entries[0])
    with open(path(target), "w") as f:
        json.dump(entries, f)


targets = ["script", "cache", "experiment"]
expected = {t: summary(t) for t in targets}
for target in ["script", "cache"]:
    if not expected[target]:
        sys.exit(f"The {target} index is empty, nothing to test")

# One kind at a time, as repairing one can hide that another is ignored
for args, kind in [
        ([], "missing"), ([], "wrong tags"), ([], "duplicate"),
        (["all"], "wrong tags"), (["script"], "duplicate"),
        (["cache"], "duplicate"), (["experiment"], "duplicate")]:
    command = " ".join(["mlc", "reindex"] + args)
    affected = args if args and args != ["all"] else targets
    for target in affected:
        damage(target, kind)
        if expected[target] and summary(target) == expected[target]:
            sys.exit(f"The {target} index was not damaged by the test")
    subprocess.run(["mlc", "reindex"] + args, check=True)
    for target in targets:
        if summary(target) != expected[target]:
            sys.exit(f"index_{target}.json is wrong after '{command}' "
                     f"({kind})")
    print(f"'{command}' repaired {kind}: {', '.join(affected)}")
