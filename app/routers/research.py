"""Public readiness metadata only. Private decisions are deliberately not exposed."""
from fastapi import APIRouter
from app.research_config import readiness

router=APIRouter(prefix='/api/v1/research',tags=['research'])

@router.get('/readiness')
def get_readiness():
    return readiness()
