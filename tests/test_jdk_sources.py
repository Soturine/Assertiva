"""The JDK's link and checksum have two official sources (issue #55): the Adoptium API and the Temurin release on GitHub.

On 2026-12-25 the API answered 403 for hours and every build that needed a JDK was FAILED. A source that does not answer,
or answers something that is not the JDK asked for, is said and the next official one is asked; a downloaded archive
that does not match its checksum is an integrity failure and nothing else is tried. The network is a table here."""

import hashlib
import io
import json
import os
import tarfile
import urllib.error
import urllib.request
import zipfile

import pytest

from assertiva import environment
from assertiva.adapters import provisioning
from assertiva.environment import Prepared, ProvisioningError, Step

JAVA = "java.exe" if os.name == "nt" else "java"
API = "https://api.adoptium.net/v3/assets/latest/17/hotspot?architecture=x64&image_type=jdk&os={os}&vendor=eclipse"
RELEASES = "https://github.com/adoptium/temurin17-binaries/releases"


def _archive(version="17.0.9", inner="", os_name="windows"):
    files = {f"jdk-{version}+1/{inner}release": f'JAVA_VERSION="{version}"\n'.encode(), f"jdk-{version}+1/{inner}bin/{JAVA}": b"java"}
    out = io.BytesIO()
    if os_name == "windows":
        with zipfile.ZipFile(out, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
    else:
        with tarfile.open(fileobj=out, mode="w:gz") as tar:
            for name, data in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


class Net:
    """URL -> bytes, or the exception it raises; records what was asked."""

    def __init__(self, monkeypatch, os_name="windows", archive=None):
        self.asked, self.os = [], os_name
        self.data = archive or _archive(os_name=os_name)
        self.sha = hashlib.sha256(self.data).hexdigest()
        ext = "zip" if os_name == "windows" else "tar.gz"
        self.name = f"OpenJDK17U-jdk_x64_{os_name}_hotspot_17.0.9_1.{ext}"
        self.link = f"{RELEASES}/download/jdk-17.0.9%2B1/{self.name}"
        self.api = API.format(os=os_name)
        self.urls = {
            self.api: json.dumps([self.asset()]).encode(),
            f"{RELEASES}/latest": f"{RELEASES}/tag/jdk-17.0.9%2B1",
            f"{self.link}.json": json.dumps(self.meta()).encode(),
            f"{self.link}.sha256.txt": f"{self.sha}  {self.name}\n".encode(),
            self.link: self.data,
        }
        monkeypatch.delenv("ASSERTIVA_TOOLS", raising=False)  # CI shares a tools cache: a fake JDK must never reach it
        monkeypatch.setattr(environment, "_read_url", self.read)
        monkeypatch.setattr(environment, "resolved_url", self.read, raising=False)
        monkeypatch.setattr(provisioning, "_os_arch", lambda: (os_name, "x64"))

    def asset(self, **changes):
        binary = {"os": self.os, "architecture": "x64", "image_type": "jdk", "jvm_impl": "hotspot",
                  "package": {"link": self.link, "checksum": self.sha, "name": self.name}, **changes}
        return {"binary": binary, "release_name": "jdk-17.0.9+1", "version": {"major": 17}}

    def meta(self, **changes):
        return {"os": self.os, "arch": "x64", "binary_type": "jdk", "sha256": self.sha,
                "version": {"major": 17, "pre": None}, **changes}

    def read(self, url, limit=None):
        self.asked.append(url)
        answer = self.urls.get(url, _http(404))
        if isinstance(answer, Exception):
            raise answer
        return answer


def _http(code):
    return urllib.error.HTTPError("https://example.invalid", code, "said by the stub", {}, None)


def _prepare(consented=True):
    prepared = Prepared()
    step = Step("jdk", "jvm", "Temurin JDK 17", "test", detail=json.dumps({"feature": 17}))
    provisioning.prepare(".", [step], prepared, consented)
    return step, prepared


def _receipt(prepared):
    from pathlib import Path

    return json.loads((Path(prepared.tools["java_home"]) / "assertiva-source.json").read_text(encoding="utf-8"))


def test_the_api_is_asked_first_and_is_enough(monkeypatch):
    net = Net(monkeypatch)
    step, prepared = _prepare()
    assert step.status == "DONE", step.detail
    assert net.asked == [net.api, net.link] and step.divergences == []
    receipt = _receipt(prepared)
    assert receipt["source"] == "api.adoptium.net" and receipt["sha256"] == net.sha and receipt["release"] == "jdk-17.0.9+1"


@pytest.mark.parametrize("failure, said", [
    (_http(403), "HTTP 403"), (_http(404), "HTTP 404"), (_http(429), "HTTP 429"), (_http(503), "HTTP 503"),
    (TimeoutError("timed out"), "timed out"), (urllib.error.URLError(TimeoutError("x")), "timed out"),
    (urllib.error.URLError("getaddrinfo failed"), "unreachable"),
    (b"[]", "lists no"), (b"<html>blocked</html>", "not the expected JSON"), (b'{"errorMessage": "x"}', "not the expected JSON"),
])
def test_when_the_api_gives_no_jdk_the_official_release_does_and_the_reason_is_kept(monkeypatch, failure, said):
    net = Net(monkeypatch)
    net.urls[net.api] = failure
    step, prepared = _prepare()
    assert step.status == "DONE", step.detail
    [divergence] = step.divergences
    assert "api.adoptium.net" in divergence and said in divergence and "github.com/adoptium" in divergence
    receipt = _receipt(prepared)
    assert receipt["source"] == "github.com/adoptium" and receipt["sha256"] == net.sha
    assert said in receipt["unavailable"][0]


@pytest.mark.parametrize("wrong", [{"os": "linux"}, {"architecture": "aarch64"}, {"image_type": "jre"}, {"jvm_impl": "openj9"}])
def test_an_api_answer_for_another_build_is_not_used(monkeypatch, wrong):
    net = Net(monkeypatch)
    other = net.asset(**wrong)
    net.urls[net.api] = json.dumps([other]).encode()
    step, prepared = _prepare()
    assert step.status == "DONE" and _receipt(prepared)["source"] == "github.com/adoptium"
    # control: the right build is found when it is not the first one listed
    net.urls[net.api] = json.dumps([other, net.asset()]).encode()
    assert provisioning._jdk_package(17, "windows", "x64")["source"] == "api.adoptium.net"


def test_an_api_link_outside_the_publisher_is_not_followed(monkeypatch):
    net = Net(monkeypatch)
    net.urls[net.api] = json.dumps([net.asset(package={"link": "https://mirror.invalid/jdk.zip", "checksum": net.sha, "name": "jdk.zip"})]).encode()
    step, prepared = _prepare()
    assert step.status == "DONE" and _receipt(prepared)["source"] == "github.com/adoptium"
    assert not any("mirror.invalid" in url for url in net.asked)


@pytest.mark.parametrize("change", ["no-json", "no-checksum", "empty-checksum", "checksums-differ", "wrong-os", "wrong-major", "early-access",
                                    "early-access-tag"])
def test_a_release_that_does_not_prove_what_it_is_is_refused_and_both_causes_are_said(monkeypatch, change):
    net = Net(monkeypatch)
    net.urls[net.api] = _http(403)
    if change == "no-json":
        del net.urls[f"{net.link}.json"]
    elif change == "no-checksum":
        del net.urls[f"{net.link}.sha256.txt"]
    elif change == "empty-checksum":
        net.urls[f"{net.link}.sha256.txt"] = b""
    elif change == "early-access-tag":
        net.urls[f"{RELEASES}/latest"] = f"{RELEASES}/tag/jdk-17.0.9%2B1-ea-beta"
    else:
        net.urls[f"{net.link}.json"] = json.dumps(net.meta(**{
            "checksums-differ": {"sha256": "0" * 64}, "wrong-os": {"os": "linux"}, "wrong-major": {"version": {"major": 21, "pre": None}},
            "early-access": {"version": {"major": 17, "pre": "beta"}}}[change])).encode()
    step, prepared = _prepare()
    assert step.status == "FAILED" and "java_home" not in prepared.tools
    assert "HTTP 403" in step.detail and "github.com/adoptium" in step.detail
    assert net.link not in net.asked  # nothing unproven is downloaded


@pytest.mark.parametrize("api_answers", [True, False])
def test_a_checksum_mismatch_is_an_integrity_failure_and_no_other_source_is_tried(monkeypatch, api_answers):
    net = Net(monkeypatch)
    if not api_answers:
        net.urls[net.api] = _http(403)
    net.urls[net.link] = b"tampered"
    step, prepared = _prepare()
    assert step.status == "FAILED" and "checksum mismatch" in step.detail and "java_home" not in prepared.tools
    assert net.asked.count(net.link) == 1
    assert (f"{RELEASES}/latest" in net.asked) is not api_answers


def test_offline_the_step_fails_with_both_sources_named(monkeypatch):
    net = Net(monkeypatch)
    net.urls = {url: urllib.error.URLError("no route") for url in net.urls}
    step, _ = _prepare()
    assert step.status == "FAILED" and "api.adoptium.net" in step.detail and "github.com/adoptium" in step.detail


def test_without_consent_no_source_is_asked(monkeypatch):
    net = Net(monkeypatch)
    step, _ = _prepare(consented=False)
    assert step.status == "BLOCKED" and net.asked == []


def test_a_prepared_jdk_is_reused_offline_and_a_damaged_one_is_prepared_again(monkeypatch):
    from pathlib import Path

    net = Net(monkeypatch)
    _, prepared = _prepare()
    net.asked.clear()
    step, again = _prepare()
    assert step.status == "REUSED" and net.asked == [] and again.tools == prepared.tools
    (Path(prepared.tools["java_home"]) / "release").unlink()
    step, _ = _prepare()
    assert step.status == "DONE" and net.asked == [net.api]  # the verified archive was still in the cache


def test_an_archive_with_another_java_version_is_not_used(monkeypatch):
    Net(monkeypatch, archive=_archive(version="21.0.1"))
    step, prepared = _prepare()
    assert step.status == "FAILED" and "21" in step.detail and "java_home" not in prepared.tools


def test_the_home_inside_a_mac_bundle_is_the_java_home(monkeypatch):
    from pathlib import Path

    Net(monkeypatch, os_name="mac", archive=_archive(inner="Contents/Home/", os_name="mac"))
    step, prepared = _prepare()
    assert step.status == "DONE", step.detail
    assert (Path(prepared.tools["java_home"]) / "bin" / JAVA).is_file()


@pytest.mark.parametrize("tag, version", [("jdk-17.0.21.1+2", "17.0.21.1_2"), ("jdk-21+35", "21_35"), ("jdk8u514-b01", "8u514b01")])
def test_release_tags_name_their_files_as_temurin_does(tag, version):
    assert provisioning._temurin_file_version(tag) == version


def test_a_redirect_to_plain_http_is_refused():
    handler, request = environment._HttpsRedirects(), urllib.request.Request("https://github.com/x")
    with pytest.raises(ProvisioningError, match="non-HTTPS"):
        handler.redirect_request(request, None, 302, "Found", {}, "http://example.invalid/x")
    assert handler.redirect_request(request, None, 302, "Found", {}, "https://example.invalid/x").full_url == "https://example.invalid/x"


@pytest.mark.integration
@pytest.mark.skipif(not os.environ.get("ASSERTIVA_RUN_GRADLE"), reason="asks github.com for real; set ASSERTIVA_RUN_GRADLE=1")
@pytest.mark.parametrize("system, arch", [("windows", "x64"), ("linux", "x64"), ("mac", "aarch64")])
def test_the_real_release_page_gives_a_verified_link_when_the_api_refuses(monkeypatch, system, arch):
    """The second source for real, metadata only: the archive itself is downloaded by the Gradle tests."""
    read = environment._read_url

    def refuse_api(url, limit):
        if "api.adoptium.net" in url:
            raise _http(403)
        return read(url, limit)

    monkeypatch.setattr(environment, "_read_url", refuse_api)
    package = provisioning._jdk_package(17, system, arch)
    assert package["source"] == "github.com/adoptium" and len(package["sha256"]) == 64
    assert package["link"].startswith(f"{RELEASES}/download/jdk-17") and f"_{arch}_{system}_hotspot_" in package["name"]
