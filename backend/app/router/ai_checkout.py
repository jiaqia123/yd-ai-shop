from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.postgres import get_db
from app.deps import get_current_user
from app.router.comment.ai_guide import verify_origin
from app.schemas.ai_guide import ConfirmCheckout
from app.service import checkout_preview_service
from app.utils.guide_config import require_enabled

router = APIRouter(prefix="/api/ai/checkout", tags=["AI导购结算"], dependencies=[Depends(verify_origin)])


@router.post("/confirm")
def confirm_checkout(data: ConfirmCheckout, current=Depends(get_current_user), db: Session = Depends(get_db)):
    require_enabled()
    return checkout_preview_service.confirm(db, current, data)
