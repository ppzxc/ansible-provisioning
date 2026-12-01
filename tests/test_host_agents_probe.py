"""OS 프로브 분류(MON-021, MON-022)와 로그 글롭, 리소스 속성(MON-036) — 순수 함수 시험(원격 호스트 없음).

원본: infra-automation tests/test_host_agents.py(OS probe classification, Resource attributes).
"""

import subprocess

import pytest
from ansible_collections.ppzxc.provisioning.plugins.module_utils.host_agents_probe import (
    glob_regex,
    os_probe_cmd,
    parse_os_probe,
    resource_attributes,
)


def _probe(os_release="", redhat="", uname="x86_64", noise="", machine_id="", timezone=""):
    return (
        f"{noise}\n__HOST_AGENTS_OS_RELEASE__\n{os_release}\n"
        f"__HOST_AGENTS_REDHAT_RELEASE__\n{redhat}\n__HOST_AGENTS_MACHINE_ID__\n{machine_id}\n"
        f"__HOST_AGENTS_TIMEZONE__\n{timezone}\n"
        f"__HOST_AGENTS_UNAME_M__\n{uname}\n"
    )


ROCKY9 = 'NAME="Rocky Linux"\nVERSION="9.3 (Blue Onyx)"\nID="rocky"\nID_LIKE="rhel centos fedora"\nVERSION_ID="9.3"\nPRETTY_NAME="Rocky Linux 9.3 (Blue Onyx)"'
ROCKY8 = 'NAME="Rocky Linux"\nID="rocky"\nID_LIKE="rhel centos fedora"\nVERSION_ID="8.9"\nPRETTY_NAME="Rocky Linux 8.9 (Green Obsidian)"'
UBUNTU = 'NAME="Ubuntu"\nVERSION_ID="22.04"\nID=ubuntu\nID_LIKE=debian\nPRETTY_NAME="Ubuntu 22.04.4 LTS"'
DEBIAN = 'PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\nNAME="Debian GNU/Linux"\nVERSION_ID="12"\nID=debian'
CENTOS7 = 'NAME="CentOS Linux"\nVERSION="7 (Core)"\nID="centos"\nID_LIKE="rhel fedora"\nVERSION_ID="7"\nPRETTY_NAME="CentOS Linux 7 (Core)"'
MACHINE_ID = "0123456789abcdef0123456789abcdef"


@pytest.mark.spec("MON-022")
@pytest.mark.parametrize(
    "args, path, family, distro, major, arch",
    [
        (
            dict(os_release=ROCKY9, redhat="Rocky Linux release 9.3 (Blue Onyx)"),
            "modern",
            "RedHat",
            "Rocky",
            "9",
            "amd64",
        ),
        (
            dict(os_release=ROCKY8, redhat="Rocky Linux release 8.9 (Green Obsidian)", uname="aarch64"),
            "modern",
            "RedHat",
            "Rocky",
            "8",
            "arm64",
        ),
        (dict(os_release=UBUNTU), "modern", "Debian", "Ubuntu", "22", "amd64"),
        (dict(os_release=DEBIAN), "modern", "Debian", "Debian", "12", "amd64"),
        (
            dict(os_release=CENTOS7, redhat="CentOS Linux release 7.9.2009 (Core)"),
            "legacy_el7",
            "RedHat",
            "CentOS",
            "7",
            "amd64",
        ),
        (dict(redhat="CentOS release 6.10 (Final)"), "legacy_el6", "RedHat", "CentOS", "6", "amd64"),
        (dict(redhat="CentOS release 6.10 (Final)", uname="i686"), "legacy_el6", "RedHat", "CentOS", "6", "i686"),
    ],
)
def test_os_probe_classification(args, path, family, distro, major, arch):
    facts = parse_os_probe(_probe(noise="Last login: Mon Sep 28", **args))
    assert (
        facts["path"],
        facts["family"],
        facts["distribution"],
        facts["major_version"],
        facts["arch"],
        facts["type"],
    ) == (path, family, distro, major, arch, "linux")
    assert facts["description"]


@pytest.mark.spec("MON-022")
def test_os_probe_versions_and_description():
    facts = parse_os_probe(_probe(os_release=CENTOS7, redhat="CentOS Linux release 7.9.2009 (Core)"))
    assert facts["version"] == "7.9.2009" and facts["description"] == "CentOS Linux 7 (Core)"
    facts = parse_os_probe(_probe(redhat="CentOS release 6.10 (Final)"))
    assert facts["version"] == "6.10" and facts["description"] == "CentOS release 6.10 (Final)"


@pytest.mark.spec("MON-022")
@pytest.mark.parametrize(
    "args, os_id",
    [
        (dict(os_release=ROCKY9, redhat="Rocky Linux release 9.3 (Blue Onyx)"), "rocky"),
        (dict(os_release=UBUNTU), "ubuntu"),
        (dict(os_release=CENTOS7, redhat="CentOS Linux release 7.9.2009 (Core)"), "centos"),
        (dict(redhat="CentOS release 6.10 (Final)"), "centos"),
        (dict(redhat="Red Hat Enterprise Linux Server release 6.10 (Santiago)"), "rhel"),
    ],
)
def test_os_probe_derives_an_os_release_style_id(args, os_id):
    assert parse_os_probe(_probe(**args))["os_id"] == os_id


@pytest.mark.spec("MON-022")
def test_os_probe_reads_machine_id_only_when_well_formed():
    assert parse_os_probe(_probe(os_release=UBUNTU, machine_id=MACHINE_ID.upper()))["machine_id"] == MACHINE_ID
    for bad in ("", "not-a-machine-id", MACHINE_ID[:-1]):
        assert parse_os_probe(_probe(os_release=UBUNTU, machine_id=bad))["machine_id"] == ""
    # CentOS 6에는 /etc/machine-id가 없다: 구역이 비어 있어도 uname은 읽힌다
    el6 = parse_os_probe(_probe(redhat="CentOS release 6.10 (Final)", uname="x86_64"))
    assert el6["machine_id"] == "" and el6["arch"] == "amd64"


@pytest.mark.spec("MON-022")
@pytest.mark.parametrize("output", ["", "no markers at all", _probe(), _probe(os_release="ID=alpine\nVERSION_ID=3.19")])
def test_os_probe_rejects_unclassifiable_hosts(output):
    with pytest.raises(ValueError):
        parse_os_probe(output)


@pytest.mark.spec("MON-022")
@pytest.mark.parametrize(
    "timezone, expected",
    [
        ("/usr/share/zoneinfo/Asia/Seoul", "Asia/Seoul"),
        ("/usr/share/zoneinfo/Etc/UTC", "Etc/UTC"),
        ("/usr/share/zoneinfo/America/Argentina/Buenos_Aires", "America/Argentina/Buenos_Aires"),
        ('# The time zone of the machine\nZONE="Asia/Seoul"\nUTC=true\nARC=false', "Asia/Seoul"),
        ("ZONE=UTC", "UTC"),
        ('/usr/share/zoneinfo/Asia/Seoul\nZONE="Europe/Paris"', "Asia/Seoul"),
        ("", ""),
        ("/etc/localtime-weird", ""),
        ('ZONE="../../etc/passwd"', ""),
        ('ZONE="Asia/Seoul; rm -rf /"', ""),
    ],
)
def test_os_probe_reads_the_host_timezone_from_localtime_link_or_sysconfig_clock(timezone, expected):
    probe = _probe(os_release=ROCKY9, redhat="Rocky Linux release 9.3 (Blue Onyx)", timezone=timezone)
    assert parse_os_probe(probe)["timezone"] == expected


@pytest.mark.spec("MON-022")
def test_os_probe_without_a_timezone_section_yields_empty_timezone():
    assert parse_os_probe(f"__HOST_AGENTS_OS_RELEASE__\n{UBUNTU}\n__HOST_AGENTS_UNAME_M__\nx86_64\n")["timezone"] == ""


@pytest.mark.spec("MON-039")
@pytest.mark.parametrize("section, expected", [("present", True), ("absent", False), ("", False)])
def test_os_probe_reports_conntrack_only_when_the_kernel_files_are_readable(section, expected):
    out = _probe(os_release=UBUNTU) + f"__HOST_AGENTS_CONNTRACK__\n{section}\n"
    assert parse_os_probe(out)["conntrack"] is expected


@pytest.mark.spec("MON-021")
def test_os_probe_command_runs_and_parses_on_this_host():
    out = subprocess.run(["sh", "-c", os_probe_cmd()], capture_output=True, text=True, check=False).stdout
    facts = parse_os_probe(out)
    assert facts["path"] == "modern" and facts["arch"] in ("amd64", "arm64")


@pytest.mark.spec("MON-004-CONF")
@pytest.mark.parametrize(
    "glob, regex",
    [
        ("/var/log/secure", "^/var/log/secure$"),
        ("/var/log/cron*", "^/var/log/cron[^/]*$"),
        ("/var/log/auth.log", "^/var/log/auth[.]log$"),
        ("/opt/**/x?.log", "^/opt/.*/x[^/][.]log$"),
    ],
)
def test_glob_regex_is_anchored_and_has_no_backslash(glob, regex):
    assert glob_regex(glob) == regex and "\\" not in regex


@pytest.mark.spec("MON-004-CONF")
@pytest.mark.parametrize("bad", ["/var/log/[ab].log", '/var/log/a"b.log', "/var/log/{a,b}", "/var/log/a\\b"])
def test_glob_regex_refuses_syntax_it_cannot_translate(bad):
    with pytest.raises(ValueError):
        glob_regex(bad)


OS_FACTS = {
    "machine_id": MACHINE_ID,
    "arch": "amd64",
    "type": "linux",
    "os_id": "rocky",
    "version": "9.3",
    "description": "Rocky Linux 9.3",
}


@pytest.mark.spec("MON-036")
def test_resource_attributes_use_otel_names_and_the_inventory_hostname():
    res = resource_attributes("host-a", "production", OS_FACTS, "192.0.2.10")
    assert res["errors"] == [] and res["omitted"] == []
    assert res["attributes"] == {
        "host.name": "host-a",
        "host.id": MACHINE_ID,
        "host.ip": "192.0.2.10",
        "host.arch": "amd64",
        "os.type": "linux",
        "os.name": "rocky",
        "os.version": "9.3",
        "os.description": "Rocky Linux 9.3",
        "deployment.environment.name": "production",
    }


@pytest.mark.spec("MON-037")
@pytest.mark.parametrize("env", [None, "", "prod", "PRODUCTION", "dev", " "])
def test_environment_is_mandatory_and_limited_to_the_semconv_vocabulary(env):
    res = resource_attributes("host-a", env, OS_FACTS, "192.0.2.1")
    assert res["errors"] and "deployment.environment.name" not in res["attributes"]


@pytest.mark.spec("MON-037")
@pytest.mark.parametrize("env", ["production", "staging", "development", "test", " staging "])
def test_every_vocabulary_value_is_accepted(env):
    assert resource_attributes("host-a", env, OS_FACTS, "192.0.2.1")["errors"] == []


@pytest.mark.spec("MON-038")
def test_host_id_and_host_ip_are_left_out_and_named_when_unavailable():
    facts = dict(OS_FACTS, machine_id="")
    for ip in (None, "", "not-an-ip", "web-01.example.com"):
        res = resource_attributes("el6", "production", facts, ip)
        assert res["errors"] == [] and res["omitted"] == ["host.id", "host.ip"]
        assert "host.id" not in res["attributes"] and "host.ip" not in res["attributes"]
        assert res["attributes"]["host.name"] == "el6"


@pytest.mark.spec("MON-025")
def test_warn_filter_emits_a_real_ansible_warning_and_returns_the_message(monkeypatch):
    from ansible.utils.display import Display
    from ansible_collections.ppzxc.provisioning.plugins.filter.host_agents import warn

    seen = []
    monkeypatch.setattr(Display, "warning", lambda self, msg, *a, **k: seen.append(msg))
    assert warn("[WARN] host-a: timezone") == "[WARN] host-a: timezone" and seen == ["[WARN] host-a: timezone"]
