"""scripts/check_compose.py, driven through its command line on facts directories.

The valid configuration is the live `docker compose config` of this checkout, rendered on the
host by scripts/docker_facts.sh just before the run (`make test-py` passes the facts directory
in DCT_FACTS), so the tests cannot drift from compose.yaml. Each test mutates a copy and checks
the reason the checker reports.
"""

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CHECKER = REPO / "scripts" / "check_compose.py"
sys.path.insert(0, str(REPO / "scripts"))
import check_compose  # noqa: E402

if not os.environ.get("DCT_FACTS"):
    pytest.fail("DCT_FACTS is not set; run these tests through `make test-py`", pytrace=False)
FACTS = REPO / os.environ["DCT_FACTS"]
VALID = json.loads((FACTS / "compose.json").read_bytes())
HOST = json.loads((FACTS / "host.json").read_bytes())
ROOT = HOST["repo_root"]
NEGATIVES = ["bind_outside_repo", "cap_add", "docker_socket", "host_network", "oracle_mounts", "over_budget",
             "privileged", "repo_mount", "swap_not_capped", "unlabelled", "user_mismatch"]
# The live project: the interactive one, or this run's project (KTD2).
LIVE = VALID["name"]
MIB = 1024**2


def container(service, n=1, project=LIVE, repo="data-contracts-toolkit", cpus=None, mib=None):
    svc = VALID["services"][service]
    mem = mib * MIB if mib is not None else int(svc["mem_limit"])
    return {
        "Id": f"{project}-{service}-{n}-id",
        "Name": f"/{project}-{service}-{n}",
        "Config": {
            "User": svc["user"],
            "Labels": {
                "com.docker.compose.project": project,
                "com.docker.compose.service": service,
                "jobs.team": "dc",
                "jobs.repo": repo,
            },
        },
        "HostConfig": {
            "NanoCpus": int(float(cpus if cpus is not None else svc["cpus"]) * 1e9),
            "Memory": mem,
            "MemorySwap": mem,
            "Privileged": False,
            "CapAdd": None,
            "NetworkMode": f"{project}_default",
            "PidMode": "",
            "IpcMode": "private",
            "UTSMode": "",
            "UsernsMode": "",
            "CgroupnsMode": "private",
            "SecurityOpt": None,
            "Devices": None,
            "DeviceCgroupRules": None,
            "Sysctls": None,
            "CgroupParent": "",
        },
        "Mounts": [],
        "State": {"StartedAt": "2026-10-14T07:00:00.000000000Z"},
        "RestartCount": 0,
    }


def process_entry(c, uid=None, events=None):
    return {
        "service": c["Config"]["Labels"]["com.docker.compose.service"],
        "container_id": c["Id"],
        "memory_events": events or {"max": 0, "oom": 0, "oom_kill": 0},
        "procs": [{"pid": 10, "name": "main", "uid": HOST["uid"] if uid is None else uid, "rss_kb": 1}],
    }


def running(services):
    containers = [container(s) for s in services]
    return containers, [process_entry(c) for c in containers]


REQUIRED = object()  # write the full set of negative controls


def write_facts(tmp_path, config, containers=(), procs=(), negatives=REQUIRED):
    facts = tmp_path / "facts"
    facts.mkdir()
    (facts / "compose.json").write_text(json.dumps(config), "utf-8")
    (facts / "host.json").write_text(json.dumps(HOST), "utf-8")
    (facts / "containers.json").write_text(json.dumps(list(containers)), "utf-8")
    (facts / "processes.jsonl").write_text("".join(json.dumps(p) + "\n" for p in procs), "utf-8")
    if negatives is REQUIRED:
        negatives = all_negatives()
    if negatives is not None:
        (facts / "negative").mkdir()
        for reason, cfg in negatives.items():
            (facts / "negative" / f"{reason}.json").write_text(json.dumps(cfg), "utf-8")
    return facts


def run(facts, repo=REPO):
    return subprocess.run([sys.executable, str(CHECKER), "--facts", str(facts), "--repo", str(repo)],
                          capture_output=True, text=True)


def mutated(change):
    cfg = copy.deepcopy(VALID)
    change(cfg)
    return cfg


def svc(name, **changes):
    def change(cfg):
        cfg["services"][name].update(changes)

    return change


def add_volume(service, source, target="/x", kind="bind"):
    def change(cfg):
        cfg["services"][service].setdefault("volumes", []).append({"type": kind, "source": source, "target": target})

    return change


def top_level(kind, name, spec):
    def change(cfg):
        cfg.setdefault(kind, {})[name] = {"labels": dict(check_compose.LABELS), **spec}

    return change


def drop_labels(cfg):
    del cfg["services"]["dev"]["labels"]


def unlabel_network(cfg):
    del cfg["networks"]["default"]["labels"]


def oracle_from_an_unpinned_image(cfg):
    del cfg["services"]["oracle"]["build"]
    cfg["services"]["oracle"]["image"] = "python:3.12"


def extra_service(cfg):
    cfg["services"]["redis"] = copy.deepcopy(cfg["services"]["dev"])


def all_negatives():
    """The negative controls a passing run needs, each failing for its own reason."""
    return {
        "bind_outside_repo": mutated(add_volume("dev", "/home")),
        "cap_add": mutated(svc("dev", cap_add=["NET_ADMIN"])),
        "docker_socket": mutated(add_volume("dev", "/var/run/docker.sock", "/var/run/docker.sock")),
        "host_network": mutated(svc("dev", network_mode="host")),
        "oracle_mounts": mutated(add_volume("oracle", f"{ROOT}/src", "/oracle/matrix-extra")),
        "over_budget": mutated(svc("dev", mem_limit=str(5 * 1024 * MIB), memswap_limit=str(5 * 1024 * MIB))),
        "privileged": mutated(svc("dev", privileged=True)),
        "repo_mount": mutated(add_volume("oracle", ROOT, "/repo")),
        "swap_not_capped": mutated(svc("dev", memswap_limit=str(2 * 1280 * MIB))),
        "unlabelled": mutated(drop_labels),
        "user_mismatch": mutated(svc("dev", user="0:0")),
    }


def test_the_live_config_has_one_capped_dev_service_and_the_oracle():
    """KTD2: dev at 1.00 CPU and 1280m with swap equal, run as the host user, mounting only the repo."""
    dev, oracle = VALID["services"]["dev"], VALID["services"]["oracle"]
    assert set(VALID["services"]) == {"dev", "oracle", "builder"}
    assert (float(dev["cpus"]), int(dev["mem_limit"]), int(dev["memswap_limit"])) == (1.0, 1280 * MIB, 1280 * MIB)
    assert (float(oracle["cpus"]), int(oracle["mem_limit"]), int(oracle["memswap_limit"])) == (0.2, 256 * MIB, 256 * MIB)
    assert dev["user"] == oracle["user"] == f"{HOST['uid']}:{HOST['gid']}"
    assert [(m["type"], m["source"], m["target"]) for m in dev["volumes"]] == [("bind", ROOT, "/workspace")]


def test_the_builder_is_dev_without_any_network():
    """KTD41: the offline wheel build runs in dev's image, capped like dev, with network_mode none."""
    dev, builder = VALID["services"]["dev"], VALID["services"]["builder"]
    assert builder["network_mode"] == "none" and "networks" not in builder
    assert (builder["image"], builder["build"]["target"]) == (dev["image"], "dev")
    assert (float(builder["cpus"]), int(builder["mem_limit"]), int(builder["memswap_limit"])) == (
        1.0, 1280 * MIB, 1280 * MIB)
    assert builder["profiles"] == ["build"] and builder["user"] == dev["user"]
    assert [(m["type"], m["source"], m["target"]) for m in builder["volumes"]] == [("bind", ROOT, "/workspace")]


def test_a_running_container_without_network_passes_only_as_the_builder(tmp_path):
    for service, expected in (("builder", 0), ("dev", 1)):
        containers, procs = running([service])
        containers[0]["HostConfig"]["NetworkMode"] = "none"
        (tmp_path / service).mkdir()
        result = run(write_facts(tmp_path / service, VALID, containers, procs))
        assert result.returncode == expected, result.stdout
    assert "FAIL shared_namespace: container" in result.stdout and "NetworkMode: none" in result.stdout


def test_live_config_passes(tmp_path):
    result = run(write_facts(tmp_path, VALID))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "dev: 1.00 CPUs, 1280 MiB" in result.stdout
    assert "tools: 1.20 CPUs, 1536 MiB" in result.stdout
    assert "build: 1.00 CPUs, 1280 MiB" in result.stdout
    assert "running dc total: 0.00 CPUs, 0 MiB" in result.stdout
    for reason in NEGATIVES:
        assert f"negative {reason}: failed as expected" in result.stdout
    assert result.stdout.count("failed as expected") == len(NEGATIVES)


def test_the_required_negatives_are_the_rendered_overlays():
    """Every required negative has an overlay under tests/infra/negative/, and nothing else is there."""
    overlays = {p.stem for p in (REPO / "tests" / "infra" / "negative").glob("*.yaml")}
    assert overlays == check_compose.REQUIRED_NEGATIVES == set(NEGATIVES)
    rendered = {p.stem for p in (FACTS / "negative").glob("*.json")}
    assert rendered == overlays


@pytest.mark.parametrize(
    ("reason", "change"),
    [
        ("unlabelled", drop_labels),
        ("unlabelled", unlabel_network),
        ("unlabelled", lambda cfg: cfg["services"]["oracle"]["labels"].pop("jobs.repo")),
        ("privileged", svc("dev", privileged=True)),
        ("docker_socket", add_volume("dev", "/var/run/docker.sock", "/var/run/docker.sock")),
        ("docker_socket", add_volume("oracle", "/run/docker.sock", "/s")),
        ("over_budget", svc("dev", mem_limit=str(5 * 1024 * MIB), memswap_limit=str(5 * 1024 * MIB))),
        ("over_budget", svc("dev", cpus=2.9)),
        ("missing_limit", lambda cfg: cfg["services"]["dev"].pop("mem_limit")),
        ("missing_limit", lambda cfg: cfg["services"]["oracle"].pop("cpus")),
        ("swap_not_capped", lambda cfg: cfg["services"]["dev"].pop("memswap_limit")),
        ("swap_not_capped", svc("dev", memswap_limit=str(2 * 1280 * MIB))),
        ("swap_not_capped", svc("oracle", memswap_limit="-1")),
        ("user_mismatch", svc("dev", user="0:0")),
        ("user_mismatch", svc("oracle", user="root")),
        ("user_mismatch", lambda cfg: cfg["services"]["dev"].pop("user")),
        ("host_network", svc("dev", network_mode="host")),
        ("shared_namespace", svc("dev", network_mode="service:oracle")),
        ("shared_namespace", svc("dev", network_mode="container:abc")),
        ("host_namespace", svc("dev", pid="host")),
        ("host_namespace", svc("dev", ipc="host")),
        ("host_namespace", svc("dev", uts="host")),
        ("host_namespace", svc("dev", userns_mode="host")),
        ("host_namespace", svc("dev", cgroup="host")),
        ("shared_namespace", svc("dev", pid="container:abc")),
        ("cap_add", svc("dev", cap_add=["NET_ADMIN"])),
        ("security_opt", svc("dev", security_opt=["seccomp:unconfined"])),
        ("devices", svc("dev", devices=[{"source": "/dev/sda", "target": "/dev/sda", "permissions": "rwm"}])),
        ("devices", svc("dev", device_cgroup_rules=["b 8:* rmw"])),
        ("sysctls", svc("dev", sysctls={"net.ipv4.ip_forward": "1"})),
        ("cgroup_parent", svc("dev", cgroup_parent="/system.slice")),
        ("disallowed_key", svc("dev", oom_kill_disable=True)),
        ("disallowed_key", svc("dev", ports=[{"target": 80, "published": "8080", "host_ip": "127.0.0.1"}])),
        ("bind_outside_repo", add_volume("dev", "/home")),
        ("bind_outside_repo", add_volume("dev", ROOT + "-sibling")),
        ("bind_outside_repo", top_level("volumes", "etc", {"driver": "local",
                                                           "driver_opts": {"type": "none", "o": "bind",
                                                                           "device": "/etc"}})),
        ("bind_outside_repo", top_level("volumes", "disk", {"driver": "local",
                                                            "driver_opts": {"type": "ext4", "device": "/dev/sda1"}})),
        ("bind_outside_repo", top_level("secrets", "shadow", {"file": "/etc/shadow"})),
        ("bind_outside_repo", top_level("configs", "passwd", {"file": "/etc/passwd"})),
        ("docker_socket", top_level("volumes", "sock", {"driver": "local",
                                                        "driver_opts": {"o": "bind",
                                                                        "device": "/var/run/docker.sock"}})),
        ("privileged", lambda cfg: cfg["services"]["dev"]["build"].update(privileged=True)),
        ("host_network", lambda cfg: cfg["services"]["dev"]["build"].update(network="host")),
        ("disallowed_key", lambda cfg: cfg["services"]["dev"]["build"].update(ssh=["default"])),
        ("unpinned_image", oracle_from_an_unpinned_image),
        ("unknown_service", extra_service),
        ("missing_service", lambda cfg: cfg["services"].pop("oracle")),
        ("profile_mismatch", svc("dev", profiles=["core"])),
        ("profile_mismatch", lambda cfg: cfg["services"]["oracle"].pop("profiles")),
        ("project_name", lambda cfg: cfg.update(name="other")),
        ("project_name", lambda cfg: cfg.update(name="dc-data-contracts-toolkit-run-ci")),
        ("project_name", lambda cfg: cfg.update(name="dc-data-contracts-toolkit-run-ci-20261014t000000z-abcdef\n")),
        ("external_resource", top_level("volumes", "shared", {"name": "someone-elses", "external": True})),
        ("external_resource", lambda cfg: cfg["networks"]["default"].update(external=True)),
        ("repo_mount", add_volume("oracle", ROOT, "/repo")),
        ("repo_mount", add_volume("oracle", ROOT + "/", "/repo")),
        ("repo_mount", add_volume("oracle", str(Path(ROOT).parent), "/parent")),
        ("oracle_mounts", add_volume("oracle", f"{ROOT}/src", "/oracle/matrix-extra")),
        ("oracle_mounts", lambda cfg: cfg["services"]["oracle"]["volumes"][0].update(read_only=False)),
        ("oracle_mounts", lambda cfg: cfg["services"]["oracle"]["volumes"].pop()),
        ("oracle_mounts", lambda cfg: cfg["services"]["oracle"]["volumes"][1].update(target="/oracle/bin2")),
        ("host_network", svc("builder", network_mode="host")),
        ("disallowed_key", svc("dev", network_mode="none")),
        ("disallowed_key", svc("builder", network_mode="bridge")),
        ("shared_namespace", svc("builder", network_mode="container:abc")),
    ],
)
def test_violation_fails_with_its_reason(tmp_path, reason, change):
    result = run(write_facts(tmp_path, mutated(change)))
    assert result.returncode == 1
    assert f"FAIL {reason}:" in result.stdout


def test_bind_and_secret_inside_repo_pass(tmp_path):
    def change(cfg):
        add_volume("dev", f"{ROOT}/docs")(cfg)
        top_level("secrets", "local", {"file": f"{ROOT}/README.md"})(cfg)

    result = run(write_facts(tmp_path, mutated(change)))
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    ("dockerfile", "unpinned"),
    [
        ("FROM python:3.12-slim AS base\n", "python:3.12-slim"),
        ("FROM --platform=linux/amd64 python:3.12-slim\n", "python:3.12-slim"),
        ("from python@sha256:" + "a" * 64 + " as base\nFROM base AS dev\nFROM base2\n", "base2"),
    ],
)
def test_unpinned_dockerfile_base_fails(tmp_path, dockerfile, unpinned):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "Dockerfile").write_text(dockerfile, "utf-8")
    result = run(write_facts(tmp_path, VALID), repo=repo)
    assert result.returncode == 1
    assert f"FAIL unpinned_image: dev builds FROM {unpinned}" in result.stdout


def test_pinned_multistage_dockerfile_passes(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    pin = "@sha256:" + "b" * 64
    (repo / "Dockerfile").write_text(f"FROM python{pin} AS base\nFROM base AS dev\nFROM python{pin} AS oracle\n",
                                     "utf-8")
    result = run(write_facts(tmp_path, VALID), repo=repo)
    assert result.returncode == 0, result.stdout


# The running stack, judged in total.

def test_running_dev_and_oracle_pass(tmp_path):
    containers, procs = running(["dev", "oracle"])
    result = run(write_facts(tmp_path, VALID, containers, procs))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "containers: 2 checked" in result.stdout
    assert "running dc total: 1.20 CPUs, 1536 MiB" in result.stdout


def test_other_dc_repo_containers_count_toward_the_budget(tmp_path):
    """dev (1.00, 1280) plus another repo's 2.10 CPUs and 3840 MiB is 3.10 CPUs and 5120 MiB: over."""
    containers, procs = running(["dev"])
    other = container("dev", project="dc-other-repo", repo="other-repo", cpus=2.1, mib=3840)
    result = run(write_facts(tmp_path, VALID, containers + [other], procs))
    assert "FAIL over_budget_running: dc containers hold 3.10 CPUs and 5120 MiB" in result.stdout, result.stdout
    assert result.returncode == 1
    assert "containers: 1 checked" in result.stdout
    assert "unknown_container" not in result.stdout and "container_user_mismatch" not in result.stdout


def test_other_dc_repo_containers_exactly_at_the_budget_pass(tmp_path):
    """The budget is inclusive: 3.00 CPUs and 5120 MiB in total pass, one MiB or 0.01 CPU more fails."""
    containers, procs = running(["dev"])
    at = container("dev", project="dc-other-repo", repo="other-repo", cpus=2.0, mib=3840)
    result = run(write_facts(tmp_path, VALID, containers + [at], procs))
    assert "running dc total: 3.00 CPUs, 5120 MiB" in result.stdout
    assert "FAIL over_budget_running" not in result.stdout, result.stdout
    assert result.returncode == 0, result.stdout
    for cpus, mib in ((2.01, 3840), (2.0, 3841)):
        over = container("dev", project="dc-other-repo", repo="other-repo", cpus=cpus, mib=mib)
        tmp = tmp_path / f"{cpus}-{mib}"
        tmp.mkdir()
        result = run(write_facts(tmp, VALID, containers + [over], procs))
        assert result.returncode == 1 and "FAIL over_budget_running:" in result.stdout, result.stdout


def test_uncapped_container_of_another_dc_repo_fails(tmp_path):
    containers, procs = running(["dev"])
    other = container("dev", project="dc-other-repo", repo="other-repo")
    other["HostConfig"].update(NanoCpus=0, Memory=0, MemorySwap=0)
    result = run(write_facts(tmp_path, VALID, containers + [other], procs))
    assert result.returncode == 1
    assert "FAIL uncapped_running: dc-other-repo-dev-1 runs without a CPU or memory limit" in result.stdout


def test_containers_of_another_project_of_this_repo_count_only_toward_the_budget(tmp_path):
    """A second project of this repo (the interactive stack beside a run) is not judged as this
    run's, but its limits still count."""
    containers, procs = running(["dev"])
    other = container("oracle", project="dc-data-contracts-toolkit-run-negctl-20261014t000000z-abcdef")
    result = run(write_facts(tmp_path, VALID, containers + [other], procs))
    assert result.returncode == 0, result.stdout
    assert "containers: 1 checked" in result.stdout
    assert "running dc total: 1.20 CPUs, 1536 MiB" in result.stdout


def test_two_containers_of_one_service_are_each_checked(tmp_path):
    first, second = container("dev", 1), container("dev", 2)
    result = run(write_facts(tmp_path, VALID, [first, second], [process_entry(first), process_entry(second, uid=0)]))
    assert result.returncode == 1
    assert f"FAIL container_user_mismatch: {LIVE}-dev-2 pid 10" in result.stdout
    assert f"{LIVE}-dev-1 pid" not in result.stdout


@pytest.mark.parametrize("counter", ["max", "oom", "oom_kill"])
def test_memory_limit_hit_fails(tmp_path, counter):
    containers, procs = running(["dev", "oracle"])
    procs[1]["memory_events"][counter] = 3
    result = run(write_facts(tmp_path, VALID, containers, procs))
    assert result.returncode == 1
    assert f"FAIL memory_limit_hit: {LIVE}-oracle-1 memory.events {counter}=3" in result.stdout


def test_missing_memory_events_fails(tmp_path):
    containers, procs = running(["dev"])
    del procs[0]["memory_events"]
    result = run(write_facts(tmp_path, VALID, containers, procs))
    assert result.returncode == 1
    assert f"FAIL memory_limit_hit: {LIVE}-dev-1 has no memory.events" in result.stdout


def host_config(**changes):
    def change(c):
        c["HostConfig"].update(changes)

    return change


@pytest.mark.parametrize(
    ("reason", "change"),
    [
        ("container_limit_mismatch", host_config(Memory=2 * 1024 * MIB, MemorySwap=2 * 1024 * MIB)),
        ("container_limit_mismatch", host_config(NanoCpus=int(0.5e9))),
        ("swap_not_capped", host_config(MemorySwap=-1)),
        ("privileged", host_config(Privileged=True)),
        ("host_network", host_config(NetworkMode="host")),
        ("shared_namespace", host_config(NetworkMode="container:abc")),
        ("cap_add", host_config(CapAdd=["SYS_ADMIN"])),
        ("host_namespace", host_config(PidMode="host")),
        ("host_namespace", host_config(IpcMode="host")),
        ("host_namespace", host_config(UTSMode="host")),
        ("host_namespace", host_config(UsernsMode="host")),
        ("host_namespace", host_config(CgroupnsMode="host")),
        ("shared_namespace", host_config(PidMode="container:abc")),
        ("security_opt", host_config(SecurityOpt=["seccomp=unconfined"])),
        ("devices", host_config(Devices=[{"PathOnHost": "/dev/sda", "PathInContainer": "/dev/sda"}])),
        ("devices", host_config(DeviceCgroupRules=["b 8:* rmw"])),
        ("sysctls", host_config(Sysctls={"net.ipv4.ip_forward": "1"})),
        ("cgroup_parent", host_config(CgroupParent="/system.slice")),
        ("docker_socket", lambda c: c["Mounts"].append(
            {"Type": "bind", "Source": "/var/run/docker.sock", "Destination": "/var/run/docker.sock"})),
        ("bind_outside_repo", lambda c: c["Mounts"].append({"Type": "bind", "Source": "/home", "Destination": "/h"})),
        ("port_published", host_config(PortBindings={"8081/tcp": [{"HostIp": "127.0.0.1", "HostPort": "18081"}]})),
        ("container_restarted", lambda c: c.update(RestartCount=1)),
        ("uncapped_running", host_config(NanoCpus=0)),
        ("uncapped_running", host_config(Memory=0, MemorySwap=0)),
        ("unlabelled", lambda c: c["Config"]["Labels"].pop("jobs.team")),
        ("unknown_container", lambda c: c["Config"]["Labels"].update({"com.docker.compose.service": "redis"})),
    ],
)
def test_running_container_violation_fails(tmp_path, reason, change):
    containers, procs = running(["dev", "oracle"])
    change(containers[0])
    result = run(write_facts(tmp_path, VALID, containers, procs))
    assert result.returncode == 1
    assert f"FAIL {reason}:" in result.stdout


def test_uncapped_swap_is_reported_with_its_values(tmp_path):
    """The swap rule's own line, before any exit code: a control that disables it fails here."""
    result = run(write_facts(tmp_path, mutated(svc("dev", memswap_limit=str(2 * 1280 * MIB)))))
    assert "FAIL swap_not_capped: dev memswap_limit 2684354560 != mem_limit 1342177280" in result.stdout, result.stdout
    assert result.returncode == 1


def test_a_restarted_container_fails_with_its_count(tmp_path):
    containers, procs = running(["dev"])
    containers[0]["RestartCount"] = 2
    result = run(write_facts(tmp_path, VALID, containers, procs))
    assert f"FAIL container_restarted: {LIVE}-dev-1 restarted 2 time(s); memory.events were reset" in result.stdout, \
        result.stdout
    assert result.returncode == 1


def test_process_running_as_another_uid_fails(tmp_path):
    containers, procs = running(["dev", "oracle"])
    procs[1]["procs"][0]["uid"] = 0
    result = run(write_facts(tmp_path, VALID, containers, procs))
    assert result.returncode == 1
    assert f"FAIL container_user_mismatch: {LIVE}-oracle-1 pid 10 (main) runs as uid 0" in result.stdout


def test_container_without_process_facts_fails(tmp_path):
    containers, procs = running(["dev", "oracle"])
    result = run(write_facts(tmp_path, VALID, containers, procs[1:]))
    assert result.returncode == 1
    assert f"FAIL container_user_mismatch: {LIVE}-dev-1 has no process facts" in result.stdout


# The negative controls themselves.

def test_missing_negative_control_fails(tmp_path):
    negatives = all_negatives()
    del negatives["privileged"]
    result = run(write_facts(tmp_path, VALID, negatives=negatives))
    assert result.returncode == 1
    assert "FAIL negative_missing: privileged" in result.stdout


def test_no_negative_directory_fails(tmp_path):
    result = run(write_facts(tmp_path, VALID, negatives=None))
    assert result.returncode == 1
    assert result.stdout.count("FAIL negative_missing:") == len(NEGATIVES)


def test_negative_control_that_passes_fails_the_check(tmp_path):
    negatives = {**all_negatives(), "privileged": VALID}
    result = run(write_facts(tmp_path, VALID, negatives=negatives))
    assert result.returncode == 1
    assert "negative privileged: NOT rejected for privileged (got nothing)" in result.stdout


def test_negative_control_failing_for_another_reason_fails_the_check(tmp_path):
    negatives = {**all_negatives(), "privileged": mutated(add_volume("dev", "/var/run/docker.sock"))}
    result = run(write_facts(tmp_path, VALID, negatives=negatives))
    assert "negative privileged: NOT rejected for privileged (got docker_socket)" in result.stdout, result.stdout
    assert result.returncode == 1


@pytest.mark.parametrize("name", ["dc-data-contracts-toolkit",
                                  "dc-data-contracts-toolkit-run-ci-20261014t134129z-0a1b2c"])
def test_interactive_and_run_project_names_pass(tmp_path, name):
    config = copy.deepcopy(VALID)
    config["name"] = name
    result = run(write_facts(tmp_path, config))
    assert result.returncode == 0, result.stdout


def test_the_oracle_mounts_only_its_scripts_and_the_matrix_read_only():
    """KTD8: no repo mount and nothing of src/; every mount read-only; the oracle image target."""
    oracle = VALID["services"]["oracle"]
    mounts = {(os.path.relpath(m["source"], ROOT), m["target"]) for m in oracle["volumes"]}
    assert mounts == check_compose.ORACLE_MOUNTS == {("oracle", "/oracle/bin"),
                                                      ("tests/compatibility-matrix", "/oracle/matrix")}
    assert all(m["read_only"] for m in oracle["volumes"])
    assert oracle["build"]["target"] == "oracle"
    dockerfile = (REPO / "Dockerfile").read_text("utf-8")
    stage = dockerfile.split(" AS oracle\n", 1)[1].split("\nFROM ", 1)[0]
    assert "COPY requirements-oracle.lock" in stage and "COPY requirements.lock" not in stage
    assert "src" not in stage.replace("/usr/src", "")


def test_unreadable_facts_exit_2_without_echoing_their_content(tmp_path):
    facts = write_facts(tmp_path, VALID)
    canary = "canary-value-0042"
    (facts / "host.json").write_text('{"uid": "' + canary + '", broken', "utf-8")
    result = run(facts)
    assert result.returncode == 2
    assert "ERROR reading facts: host.json" in result.stderr
    assert canary not in result.stdout + result.stderr


def test_run_exclusive_uses_the_same_track_budget():
    """The host preflight (bash) and this checker hold the budget separately; they must agree."""
    lines = (REPO / "scripts" / "run_exclusive.sh").read_bytes().decode("utf-8").split("\n")
    assert [line for line in lines if line.startswith("BUDGET_")] == [
        f"BUDGET_CPUS={check_compose.BUDGET_CPUS}", f"BUDGET_MIB={check_compose.BUDGET_MIB}"]
