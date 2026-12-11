import os


class Settings:
    database_url = os.getenv("DATABASE_URL", "postgresql+psycopg://mor:mor@localhost:7432/pricing")
    merchant_catalog_url = os.getenv("MERCHANT_CATALOG_URL", "http://localhost:7001/")
    fx_provider = os.getenv("FX_PROVIDER", "static")
    fx_refresh_minutes = int(os.getenv("FX_REFRESH_MINUTES", "60"))
    scheduler_tick_seconds = int(os.getenv("SCHEDULER_TICK_SECONDS", "5"))
    checkout_public_url = os.getenv("CHECKOUT_PUBLIC_URL", "http://localhost:7003").rstrip("/")
    store_publishable_key = os.getenv("STORE_PUBLISHABLE_KEY", "pk_test_andes")
    quote_ttl_minutes = int(os.getenv("QUOTE_TTL_MINUTES", "15"))


settings = Settings()
