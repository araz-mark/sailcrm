"""HTTP routes for tenant settings: company profile, currency and lead vocabularies."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status

from backend.libs.auth.permissions import UserRole, get_current_user, require_role
from backend.services.settings.src.api.schemas import (
    CompanyLogoUploadResponse,
    CompanyProfileResponse,
    CompanyProfileUpdateRequest,
    LeadPipelineStageCreate,
    LeadPipelineStageOrderRequest,
    LeadPipelineStageResponse,
    LeadPipelineStageUpdate,
    LeadSourceCreate,
    LeadSourceResponse,
    LeadSourceUpdate,
    TenantCurrencyResponse,
)
from backend.services.settings.src.domain.models import (
    LeadPipelineStage,
    LeadPipelineStagePatch,
    LeadSource,
    LeadSourcePatch,
    LogoUploadFile,
)
from backend.services.settings.src.services.company_profile_service import (
    get_company_profile_service,
)
from backend.services.settings.src.services.lead_options_service import (
    get_lead_options_service,
)

me_router = APIRouter(
    prefix="/api/v1/tenants/me/settings/company",
    tags=["Tenant settings"],
    redirect_slashes=False,
)

# Kept apart from the profile router: prices are formatted by every tenant role,
# while editing the profile itself stays admin-only.
currency_router = APIRouter(
    prefix="/api/v1/tenants/me/settings/currency",
    tags=["Tenant settings"],
    redirect_slashes=False,
)

# The two lead vocabularies. Reads stay open to every signed-in role because the
# lead screens render the dropdown options for whoever is capturing a lead;
# editing the vocabulary is a tenant-admin action.
lead_sources_router = APIRouter(
    prefix="/api/v1/tenants/me/settings/lead-sources",
    tags=["Tenant settings"],
    redirect_slashes=False,
)

lead_pipelines_router = APIRouter(
    prefix="/api/v1/tenants/me/settings/lead-pipelines/stages",
    tags=["Tenant settings"],
    redirect_slashes=False,
)

_TENANT_ADMIN = require_role(UserRole.ADMIN, UserRole.SUPERADMIN)


@me_router.get(
    "",
    response_model=CompanyProfileResponse,
    summary="Get company profile",
    description="Returns the company details printed on proposals, invoices and shared documents.",
)
async def get_company_profile(
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_TENANT_ADMIN),
) -> CompanyProfileResponse:
    """Return the authenticated tenant's company profile."""
    return await get_company_profile_service().get_company_profile(current_user["tenant_id"])


@me_router.put(
    "",
    response_model=CompanyProfileResponse,
    summary="Save company profile",
    description="Creates or replaces the company profile. Requires the tenant admin role.",
)
async def save_company_profile(
    body: CompanyProfileUpdateRequest,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_TENANT_ADMIN),
) -> CompanyProfileResponse:
    """Upsert the authenticated tenant's company profile."""
    return await get_company_profile_service().save_company_profile(
        current_user["tenant_id"],
        body,
    )


@me_router.post(
    "/logo",
    response_model=CompanyLogoUploadResponse,
    status_code=status.HTTP_200_OK,
    summary="Upload company logo",
    description=(
        "Upload a logo image to Supabase Storage (or local media in dev) and persist its "
        "object key on the company profile."
    ),
)
async def upload_company_logo(
    file: UploadFile = File(..., description="Logo image (jpg, png, gif, webp; max 5MB)"),
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_TENANT_ADMIN),
) -> CompanyLogoUploadResponse:
    """Store a new logo for the authenticated tenant."""
    upload = LogoUploadFile(
        filename=file.filename or "logo.png",
        content_type=file.content_type,
        content=await file.read(),
    )
    return await get_company_profile_service().upload_company_logo(
        current_user["tenant_id"],
        upload,
    )


@currency_router.get(
    "",
    response_model=TenantCurrencyResponse,
    summary="Get tenant currency",
    description="Returns the currency used to display prices across the workspace.",
)
async def get_tenant_currency(
    current_user: dict = Depends(get_current_user),
) -> TenantCurrencyResponse:
    """Return the authenticated tenant's display currency."""
    return await get_company_profile_service().get_tenant_currency(current_user["tenant_id"])


def _source_response(source: LeadSource) -> LeadSourceResponse:
    return LeadSourceResponse(
        id=source.id,
        name=source.name,
        is_active=source.is_active,
    )


def _stage_response(stage: LeadPipelineStage) -> LeadPipelineStageResponse:
    return LeadPipelineStageResponse(
        id=stage.id,
        name=stage.name,
        position=stage.position,
        is_active=stage.is_active,
        is_sale_stage=stage.is_sale_stage,
    )


@lead_sources_router.get(
    "",
    response_model=list[LeadSourceResponse],
    summary="List lead sources",
    description=(
        "Returns the sources the authenticated tenant keeps, alphabetical. Readable by "
        "every signed-in role because the lead forms need the options."
    ),
)
async def list_lead_sources(
    include_inactive: bool = Query(
        False,
        description="Include sources the tenant has hidden from the lead forms",
    ),
    current_user: dict = Depends(get_current_user),
) -> list[LeadSourceResponse]:
    """Return the tenant's lead sources."""
    sources = await get_lead_options_service().list_sources(
        current_user["tenant_id"],
        include_inactive=include_inactive,
    )
    return [_source_response(source) for source in sources]


@lead_sources_router.post(
    "",
    response_model=LeadSourceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a lead source",
    description="Adds one source to the tenant's list. Requires the tenant admin role.",
)
async def create_lead_source(
    payload: LeadSourceCreate,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_TENANT_ADMIN),
) -> LeadSourceResponse:
    """Add one lead source to the tenant's list."""
    source = await get_lead_options_service().create_source(
        current_user["tenant_id"],
        current_user["user_id"],
        payload.name,
    )
    return _source_response(source)


@lead_sources_router.patch(
    "/{source_id}",
    response_model=LeadSourceResponse,
    summary="Rename or hide a lead source",
    description=(
        "Renames a source, or hides it from the lead forms without deleting it. "
        "Requires the tenant admin role."
    ),
)
async def update_lead_source(
    source_id: UUID,
    payload: LeadSourceUpdate,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_TENANT_ADMIN),
) -> LeadSourceResponse:
    """Patch one lead source name or its visibility."""
    source = await get_lead_options_service().update_source(
        current_user["tenant_id"],
        current_user["user_id"],
        source_id,
        LeadSourcePatch(name=payload.name, is_active=payload.is_active),
    )
    return _source_response(source)


@lead_sources_router.delete(
    "/{source_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a lead source",
    description=(
        "Removes one source from the lead forms. Leads capture the source name they "
        "were created with. Requires the tenant admin role."
    ),
)
async def delete_lead_source(
    source_id: UUID,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_TENANT_ADMIN),
) -> Response:
    """Remove one lead source from the tenant's list."""
    await get_lead_options_service().delete_source(current_user["tenant_id"], source_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Declared before ``/{stage_id}`` so the literal path never reaches the UUID converter.
@lead_pipelines_router.put(
    "/order",
    response_model=list[LeadPipelineStageResponse],
    summary="Reorder the pipeline",
    description=(
        "Renumbers the tenant's stages to the given order in one transaction. The body "
        "must list every stage exactly once. Requires the tenant admin role."
    ),
)
async def reorder_lead_pipeline_stages(
    payload: LeadPipelineStageOrderRequest,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_TENANT_ADMIN),
) -> list[LeadPipelineStageResponse]:
    """Renumber the pipeline to the requested stage order."""
    stages = await get_lead_options_service().reorder_stages(
        current_user["tenant_id"],
        current_user["user_id"],
        payload.stage_ids,
    )
    return [_stage_response(stage) for stage in stages]


@lead_pipelines_router.get(
    "",
    response_model=list[LeadPipelineStageResponse],
    summary="List the pipeline stages",
    description=(
        "Returns the stages of the tenant's lead pipeline in pipeline order. Readable "
        "by every signed-in role because the lead screens need the options."
    ),
)
async def list_lead_pipeline_stages(
    include_inactive: bool = Query(
        False,
        description="Include stages the tenant has hidden from the lead forms",
    ),
    current_user: dict = Depends(get_current_user),
) -> list[LeadPipelineStageResponse]:
    """Return the tenant's pipeline stages."""
    stages = await get_lead_options_service().list_stages(
        current_user["tenant_id"],
        include_inactive=include_inactive,
    )
    return [_stage_response(stage) for stage in stages]


@lead_pipelines_router.post(
    "",
    response_model=LeadPipelineStageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a pipeline stage",
    description=(
        "Appends one stage to the end of the tenant's pipeline. Requires the tenant "
        "admin role."
    ),
)
async def create_lead_pipeline_stage(
    payload: LeadPipelineStageCreate,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_TENANT_ADMIN),
) -> LeadPipelineStageResponse:
    """Append one stage to the tenant's pipeline."""
    stage = await get_lead_options_service().create_stage(
        current_user["tenant_id"],
        current_user["user_id"],
        payload.name,
        is_sale_stage=payload.is_sale_stage,
    )
    return _stage_response(stage)


@lead_pipelines_router.patch(
    "/{stage_id}",
    response_model=LeadPipelineStageResponse,
    summary="Rename, hide, flag or reposition a stage",
    description=(
        "Renames a stage, hides it from the lead forms, flags it as a sale stage "
        "(moving a lead there stamps it as a sale), or moves it to another position. "
        "Requires the tenant admin role."
    ),
)
async def update_lead_pipeline_stage(
    stage_id: UUID,
    payload: LeadPipelineStageUpdate,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_TENANT_ADMIN),
) -> LeadPipelineStageResponse:
    """Patch one pipeline stage."""
    stage = await get_lead_options_service().update_stage(
        current_user["tenant_id"],
        current_user["user_id"],
        stage_id,
        LeadPipelineStagePatch(
            name=payload.name,
            is_active=payload.is_active,
            is_sale_stage=payload.is_sale_stage,
            position=payload.position,
        ),
    )
    return _stage_response(stage)


@lead_pipelines_router.delete(
    "/{stage_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a pipeline stage",
    description=(
        "Removes one stage from the pipeline. Leads keep the stage name they were "
        "moved to. Requires the tenant admin role."
    ),
)
async def delete_lead_pipeline_stage(
    stage_id: UUID,
    current_user: dict = Depends(get_current_user),
    _authorized: dict = Depends(_TENANT_ADMIN),
) -> Response:
    """Remove one stage from the tenant's pipeline."""
    await get_lead_options_service().delete_stage(current_user["tenant_id"], stage_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


router = APIRouter()
router.include_router(me_router)
router.include_router(currency_router)
router.include_router(lead_sources_router)
router.include_router(lead_pipelines_router)
