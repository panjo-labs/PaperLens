from fastapi import APIRouter, Depends, Request

from app.schemas.comparison import ComparisonRequest, ComparisonResponse
from app.services.comparison import ComparisonService

router = APIRouter()


def get_comparison(request: Request) -> ComparisonService:
    # Created at startup (see main.py). Tests swap it via dependency_overrides.
    return request.app.state.comparison


# Compare 2-4 papers taken from a POST /research result. Always 200 when the request is valid: a failing model only
# affects `analysis` (it then says why), never the table or the authors' stated gaps.
@router.post("/compare", response_model=ComparisonResponse)
async def compare(body: ComparisonRequest, service: ComparisonService = Depends(get_comparison)) -> ComparisonResponse:
    return await service.compare(body)
