"""RavenClient MCP catalog and administrator-only publication."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Path, Query, UploadFile
from fastapi.responses import FileResponse

from app.api.admin import require_global_admin
from app.api.users import get_current_user, get_request_locale
from app.services.mcp_catalog import (
    PACKAGE_ID_PATTERN,
    VERSION_PATTERN,
    InvalidBundle,
    McpCatalog,
    McpRelease,
    Target,
    get_mcp_catalog,
)

admin_router = APIRouter(prefix="/admin/mcp-catalog/releases", dependencies=[Depends(require_global_admin)])
client_router = APIRouter(prefix="/api/v1/mcp-catalog", dependencies=[Depends(get_current_user)])
Catalog = Annotated[McpCatalog, Depends(get_mcp_catalog)]
Locale = Annotated[str, Depends(get_request_locale)]


@admin_router.get("", response_model=list[McpRelease])
def list_publications(catalog: Catalog) -> list[McpRelease]:
    return catalog.list_releases()


@admin_router.post("", status_code=201, response_model=McpRelease)
def publish_bundle(catalog: Catalog, locale: Locale, file: Annotated[UploadFile, File()]) -> McpRelease:
    try:
        return catalog.publish(file.file)
    except FileExistsError as exc:
        detail = "该平台的此版本已发布" if locale == "zh" else "This version has already been published for this target."
        raise HTTPException(status_code=409, detail=detail) from exc
    except InvalidBundle as exc:
        detail = "MCP 压缩包或清单格式无效" if locale == "zh" else "Invalid MCP archive or manifest."
        raise HTTPException(status_code=422, detail=detail) from exc


@client_router.get("", response_model=list[McpRelease])
def list_compatible_releases(catalog: Catalog, target: Annotated[Target | None, Query()] = None) -> list[McpRelease]:
    return catalog.list_releases(target, latest=True)


@client_router.get("/{package_id}/{target}/{version}/download")
def download_bundle(
    catalog: Catalog,
    locale: Locale,
    package_id: Annotated[str, Path(pattern=PACKAGE_ID_PATTERN)],
    target: Target,
    version: Annotated[str, Path(pattern=VERSION_PATTERN)],
) -> FileResponse:
    archive = catalog.archive(package_id, target, version)
    if not archive.is_file():
        detail = "此 MCP 版本不存在" if locale == "zh" else "This MCP release does not exist."
        raise HTTPException(status_code=404, detail=detail)
    return FileResponse(archive, media_type="application/zip", filename=f"{package_id}-{target}-{version}.zip")
