from fastapi import FastAPI

from app.api.after_sales import router as after_sales_router
from app.api.conversations import router as conversations_router
from app.api.dev import router as dev_router
from app.api.confirmations import router as confirmations_router
from app.api.health import router as health_router
from app.api.knowledge import router as knowledge_router
from app.api.orders import router as orders_router
from app.api.products import router as products_router
from app.api.support import router as support_router
from app.core.config import get_settings
from app.core.exception_handlers import register_exception_handlers


settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
)
register_exception_handlers(app)

app.include_router(health_router)
app.include_router(after_sales_router)
app.include_router(conversations_router)
app.include_router(confirmations_router)
app.include_router(knowledge_router)
app.include_router(orders_router)
app.include_router(products_router)
app.include_router(support_router)
app.include_router(dev_router)
