"""Tests del endpoint de publicación de artefactos (LIA-040) con fake inyectado."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

from materiales_liascript.app import create_app
from materiales_liascript.edit import EditService
from materiales_liascript.git import LocalGitProvider
from materiales_liascript.publish.models import PublishError, PublishRequest
from materiales_liascript.publish.pandoc_export import PandocExporter, PandocResult
from materiales_liascript.publish.service import (
    ArtifactExecutor,
    LiaexDockerExecutor,
    PublishService,
)

FILE = "materiales/ut03-mvc.md"
USER = "ana"

HTTP_OK = 200
HTTP_NOT_FOUND = 404
HTTP_UNAVAILABLE = 503
HTTP_BAD_REQUEST = 400


class FakeExecutor(ArtifactExecutor):
    """Devuelve bytes prefijados y registra las llamadas."""

    def __init__(self, pdf: bytes | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self.extra: list[list[str]] = []
        self._pdf = pdf

    def generate(
        self, checkout: Path, file: str, artifact_format: str, extra_args: Sequence[str] = ()
    ) -> bytes:
        self.calls.append((file, artifact_format))
        self.extra.append(list(extra_args))
        assert (checkout / file).is_file()  # el checkout contiene el material
        if artifact_format == "epub" and "--epub-cover" in extra_args:
            portada = extra_args[list(extra_args).index("--epub-cover") + 1]
            assert (checkout / Path(portada).name).read_bytes() == b"PNG-PORTADA"
        if artifact_format == "pdf" and self._pdf is not None:
            return self._pdf
        return f"FAKE-{artifact_format}-BYTES".encode()


@pytest.fixture()
def provider(git_repo: Path) -> LocalGitProvider:
    return LocalGitProvider(git_repo)


@pytest.fixture()
def executor() -> FakeExecutor:
    return FakeExecutor()


@pytest.fixture()
def client(git_repo: Path, provider: LocalGitProvider, executor: FakeExecutor) -> TestClient:
    return TestClient(create_app(git_repo, provider=provider, executor=executor))


@pytest.fixture()
def material_sha(provider: LocalGitProvider) -> str:
    """Crea el material en main y devuelve el SHA del commit."""
    provider.commit_file(
        "main", FILE, "<!--\ntitle: UT03\n-->\n\n# UT03\n", "material", "t <t@t.local>"
    )
    return provider.get_commit("main")


def test_publish_devuelve_bytes_del_artefacto(
    client: TestClient, executor: FakeExecutor, material_sha: str
) -> None:
    response = client.post("/publish", json={"file": FILE, "sha": material_sha, "format": "epub"})

    assert response.status_code == HTTP_OK
    assert response.headers["content-type"] == "application/epub+zip"
    assert response.content == b"FAKE-epub-BYTES"
    disposition = response.headers["content-disposition"]
    assert "ut03-mvc" in disposition and disposition.endswith('.epub"')
    assert executor.calls == [(FILE, "epub")]


def test_publish_h5p_y_pdf(client: TestClient, material_sha: str) -> None:
    for fmt, media in [("h5p", "application/zip"), ("pdf", "application/pdf")]:
        response = client.post("/publish", json={"file": FILE, "sha": material_sha, "format": fmt})
        assert response.status_code == HTTP_OK
        assert response.headers["content-type"] == media


def test_publish_sha_o_fichero_inexistente(client: TestClient, material_sha: str) -> None:
    response = client.post("/publish", json={"file": FILE, "sha": "0" * 40, "format": "epub"})
    assert response.status_code == HTTP_NOT_FOUND
    response = client.post(
        "/publish", json={"file": "no/existe.md", "sha": material_sha, "format": "epub"}
    )
    assert response.status_code == HTTP_NOT_FOUND


def test_publish_formato_invalido(client: TestClient, material_sha: str) -> None:
    response = client.post("/publish", json={"file": FILE, "sha": material_sha, "format": "exe"})
    assert response.status_code == 422  # noqa: PLR2004 - validación pydantic


def test_publish_path_traversal(client: TestClient, material_sha: str) -> None:
    response = client.post(
        "/publish", json={"file": "../fuera.md", "sha": material_sha, "format": "epub"}
    )
    assert response.status_code == HTTP_BAD_REQUEST


def test_publish_sin_ejecutor(
    git_repo: Path, provider: LocalGitProvider, material_sha: str
) -> None:
    client = TestClient(create_app(git_repo, provider=provider, executor=None))
    # executor=None en create_app autodetecta Docker; si no hay, 503.
    if shutil.which("docker") is None:
        response = client.post(
            "/publish", json={"file": FILE, "sha": material_sha, "format": "epub"}
        )
        assert response.status_code == HTTP_UNAVAILABLE


def test_publish_service_sin_ejecutor(provider: LocalGitProvider, material_sha: str) -> None:
    service = PublishService(provider, None)
    with pytest.raises(PublishError) as excinfo:
        service.publish(PublishRequest(file=FILE, sha=material_sha, format="epub"))
    assert excinfo.value.status_code == HTTP_UNAVAILABLE


def test_edit_service_sigue_funcionando(provider: LocalGitProvider, material_sha: str) -> None:
    """El material publicable también se edita por el flujo normal (LIA-001)."""
    opened = EditService(provider).open(USER, FILE)
    assert opened.branch == "edicion/ana/materiales-ut03-mvc"


# -- LiaexDockerExecutor: orden docker construida --------------------------------


class _Completed:
    returncode = 0
    stderr = ""


def _capture_docker(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_run(args: list[str], **_: object) -> _Completed:
        calls.append(args)
        # Como liaex real: añade la extensión del formato al nombre base.
        base = args[args.index("--output") + 1].removeprefix("/work/")
        fmt = args[args.index("--format") + 1]
        (tmp_path / f"{base}.{fmt}").write_bytes(b"ARTEFACTO")
        return _Completed()

    monkeypatch.setattr(subprocess, "run", fake_run)
    return calls


def test_liaex_sin_red_por_defecto(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = _capture_docker(monkeypatch, tmp_path)
    assert LiaexDockerExecutor().generate(tmp_path, "a.md", "epub") == b"ARTEFACTO"
    args = calls[0]
    assert args[args.index("--network") + 1] == "none"
    assert "--shm-size=1g" not in args


def test_liaex_red_configurable_y_pdf(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = _capture_docker(monkeypatch, tmp_path)
    executor = LiaexDockerExecutor(
        network="bridge", workdir=str(tmp_path.parent), host_workdir="/host/tmp"
    )
    executor.generate(tmp_path, "a.md", "pdf")
    args = calls[0]
    assert args[args.index("--network") + 1] == "bridge"
    assert "--shm-size=1g" in args
    assert args[args.index("-v") + 1] == f"/host/tmp/{tmp_path.name}:/work"


def test_liaex_salida_sin_extension_y_limpieza(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = _capture_docker(monkeypatch, tmp_path)
    for fmt in ("pdf", "h5p", "epub"):
        assert LiaexDockerExecutor().generate(tmp_path, "a.md", fmt) == b"ARTEFACTO"
        args = calls[-1]
        assert args[args.index("--output") + 1] == "/work/artifact"
    assert not list(tmp_path.glob("artifact*"))  # no deja ficheros en el checkout


def test_liaex_nombre_alternativo_y_fichero_ausente(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def doble_extension(args: list[str], **_: object) -> _Completed:
        (tmp_path / "artifact.pdf.pdf").write_bytes(b"PDF")
        return _Completed()

    monkeypatch.setattr(subprocess, "run", doble_extension)
    assert LiaexDockerExecutor().generate(tmp_path, "a.md", "pdf") == b"PDF"

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _Completed())
    with pytest.raises(PublishError) as excinfo:
        LiaexDockerExecutor().generate(tmp_path, "a.md", "pdf")
    assert excinfo.value.status_code == 502  # noqa: PLR2004


def test_liaex_recibe_el_formato_de_la_api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = _capture_docker(monkeypatch, tmp_path)
    assert LiaexDockerExecutor().generate(tmp_path, "a.md", "h5p") == b"ARTEFACTO"
    args = calls[0]
    assert args[args.index("--format") + 1] == "h5p"
    assert not list(tmp_path.glob("artifact*"))


def test_publish_scorm_ya_no_se_admite(client: TestClient, material_sha: str) -> None:
    response = client.post("/publish", json={"file": FILE, "sha": material_sha, "format": "scorm"})
    assert response.status_code == 422  # noqa: PLR2004


# -- Web estática y PDF de contenido (Pandoc) -----------------------------------


class FakePandoc(PandocExporter):
    """Devuelve artefactos prefijados y avisos, sin Docker."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, str]] = []
        self.authors: list[str | None] = []
        self.modules: list[str | None] = []
        self.covers: list[tuple[str, str]] = []
        self.cover_error: PublishError | None = None

    def web(
        self,
        checkout: Path,
        file: str,
        *,
        author: str | None = None,
        module: str | None = None,
        published: date | None = None,
    ) -> PandocResult:
        self.calls.append(("web", file))
        self.authors.append(author)
        self.modules.append(module)
        assert (checkout / file).is_file()
        return PandocResult(b"PK-WEB", ["macro · @Pyodide.eval no se puede expandir"])

    def content_pdf(
        self,
        checkout: Path,
        file: str,
        *,
        author: str | None = None,
        module: str | None = None,
        published: date | None = None,
    ) -> PandocResult:
        self.calls.append(("pdfcontenido", file))
        self.authors.append(author)
        self.modules.append(module)
        return PandocResult(b"%PDF-CONTENIDO", [])

    def render_cover(self, checkout: Path, svg: str, fmt: str, width: int = 1600) -> bytes:
        self.covers.append((fmt, svg))
        if self.cover_error is not None:
            raise self.cover_error
        return _pdf_de(1) if fmt == "pdf" else b"PNG-PORTADA"


def _pdf_de(paginas: int) -> bytes:
    writer = PdfWriter()
    for _ in range(paginas):
        writer.add_blank_page(595, 842)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_publish_web_con_avisos(
    git_repo: Path, provider: LocalGitProvider, material_sha: str
) -> None:
    pandoc = FakePandoc()
    client = TestClient(
        create_app(git_repo, provider=provider, executor=FakeExecutor(), pandoc=pandoc)
    )
    response = client.post("/publish", json={"file": FILE, "sha": material_sha, "format": "web"})
    assert response.status_code == HTTP_OK
    assert response.content == b"PK-WEB"
    assert response.headers["content-type"] == "application/zip"
    assert f'@{material_sha[:8]}.zip"' in response.headers["content-disposition"]
    assert json.loads(response.headers["x-liamat-avisos"]) == [
        "macro · @Pyodide.eval no se puede expandir"
    ]
    assert pandoc.calls == [("web", FILE)]
    assert pandoc.authors == [None]


def test_publish_web_con_autor(
    git_repo: Path, provider: LocalGitProvider, material_sha: str
) -> None:
    pandoc = FakePandoc()
    client = TestClient(
        create_app(git_repo, provider=provider, executor=FakeExecutor(), pandoc=pandoc)
    )
    body = {"file": FILE, "sha": material_sha, "format": "web", "author": "FPVirtual Aragón"}
    assert client.post("/publish", json=body).status_code == HTTP_OK
    assert pandoc.authors == ["FPVirtual Aragón"]
    # Un autor vacío no se admite (el plugin manda un nombre o nada).
    body["author"] = ""
    assert client.post("/publish", json=body).status_code == 422  # noqa: PLR2004


def test_publish_pdf_de_contenido(
    git_repo: Path, provider: LocalGitProvider, material_sha: str
) -> None:
    client = TestClient(
        create_app(git_repo, provider=provider, executor=FakeExecutor(), pandoc=FakePandoc())
    )
    response = client.post(
        "/publish", json={"file": FILE, "sha": material_sha, "format": "pdfcontenido"}
    )
    assert response.status_code == HTTP_OK
    assert response.content == b"%PDF-CONTENIDO"
    assert response.headers["content-type"] == "application/pdf"
    assert "x-liamat-avisos" not in response.headers


def test_publish_web_sin_pandoc_es_503(
    material_sha: str, git_repo: Path, provider: LocalGitProvider
) -> None:
    service = PublishService(provider, FakeExecutor(), pandoc=None)
    with pytest.raises(PublishError) as excinfo:
        service.publish(PublishRequest(file=FILE, sha=material_sha, format="web"))
    assert excinfo.value.status_code == HTTP_UNAVAILABLE


def test_publish_pdf_de_contenido_con_modulo_y_autor(
    git_repo: Path, provider: LocalGitProvider, material_sha: str
) -> None:
    pandoc = FakePandoc()
    client = TestClient(
        create_app(git_repo, provider=provider, executor=FakeExecutor(), pandoc=pandoc)
    )
    body = {
        "file": FILE,
        "sha": material_sha,
        "format": "pdfcontenido",
        "author": "Ana Pérez",
        "module": "Desarrollo web en entorno servidor",
    }
    assert client.post("/publish", json=body).status_code == HTTP_OK
    assert pandoc.authors == ["Ana Pérez"]
    assert pandoc.modules == ["Desarrollo web en entorno servidor"]


# -- Portada y pie de lo generado con liaex (PDF y ePub) ------------------------

MODULO = "Desarrollo web en entorno servidor"


def _cliente(
    git_repo: Path, provider: LocalGitProvider, executor: FakeExecutor, pandoc: FakePandoc
) -> TestClient:
    return TestClient(create_app(git_repo, provider=provider, executor=executor, pandoc=pandoc))


def test_pdf_liaex_con_portada_y_pie(
    git_repo: Path, provider: LocalGitProvider, material_sha: str
) -> None:
    executor, pandoc = FakeExecutor(pdf=_pdf_de(2)), FakePandoc()
    body = {
        "file": FILE,
        "sha": material_sha,
        "format": "pdf",
        "author": "Ana Pérez",
        "module": MODULO,
    }
    response = _cliente(git_repo, provider, executor, pandoc).post("/publish", json=body)
    assert response.status_code == HTTP_OK
    assert len(PdfReader(io.BytesIO(response.content)).pages) == 3  # noqa: PLR2004 - portada + 2
    fmt, svg = pandoc.covers[0]
    assert fmt == "pdf"
    assert "DESARROLLO WEB EN" in svg and ">UT03<" in svg and "Ana Pérez" in svg
    extra = executor.extra[0]
    pie = extra[extra.index("--pdf-footerTemplate") + 1]
    assert "UT03" in pie and "Publicado el " in pie and "pageNumber" in pie


def test_epub_liaex_con_portada(
    git_repo: Path, provider: LocalGitProvider, material_sha: str
) -> None:
    executor, pandoc = FakeExecutor(), FakePandoc()
    body = {
        "file": FILE,
        "sha": material_sha,
        "format": "epub",
        "module": MODULO,
        "publisher": "FPVirtual Aragón",
    }
    response = _cliente(git_repo, provider, executor, pandoc).post("/publish", json=body)
    assert response.status_code == HTTP_OK
    assert pandoc.covers[0][0] == "png"
    extra = executor.extra[0]
    assert extra[extra.index("--epub-cover") + 1] == "/work/.liamat-portada.png"
    assert extra[extra.index("--epub-title") + 1] == f"{MODULO} — UT03"
    assert extra[extra.index("--epub-language") + 1] == "es"
    assert extra[extra.index("--epub-description") + 1].startswith("Publicado el ")
    assert "--epub-author" not in extra  # sin autor en la petición ni en la cabecera
    assert extra[extra.index("--epub-publisher") + 1] == "FPVirtual Aragón"


def test_sin_portada_si_no_se_puede_dibujar(
    git_repo: Path, provider: LocalGitProvider, material_sha: str
) -> None:
    contenido = _pdf_de(2)
    executor, pandoc = FakeExecutor(pdf=contenido), FakePandoc()
    pandoc.cover_error = PublishError(502, "rsvg-convert falló")
    client = _cliente(git_repo, provider, executor, pandoc)
    response = client.post("/publish", json={"file": FILE, "sha": material_sha, "format": "pdf"})
    assert response.status_code == HTTP_OK
    assert response.content == contenido  # el pie sí, la portada no
    response = client.post("/publish", json={"file": FILE, "sha": material_sha, "format": "epub"})
    assert response.status_code == HTTP_OK
    assert "--epub-cover" not in executor.extra[-1]  # sin portada, con los metadatos
    assert "--epub-title" in executor.extra[-1]


def test_h5p_sin_portada(git_repo: Path, provider: LocalGitProvider, material_sha: str) -> None:
    executor, pandoc = FakeExecutor(), FakePandoc()
    body = {"file": FILE, "sha": material_sha, "format": "h5p", "module": MODULO}
    assert (
        _cliente(git_repo, provider, executor, pandoc).post("/publish", json=body).status_code
        == HTTP_OK
    )
    assert pandoc.covers == [] and executor.extra == [[]]


def test_web_recibe_el_modulo(
    git_repo: Path, provider: LocalGitProvider, material_sha: str
) -> None:
    pandoc = FakePandoc()
    body = {"file": FILE, "sha": material_sha, "format": "web", "module": MODULO}
    assert (
        _cliente(git_repo, provider, FakeExecutor(), pandoc).post("/publish", json=body).status_code
        == HTTP_OK
    )
    assert pandoc.modules == [MODULO]
