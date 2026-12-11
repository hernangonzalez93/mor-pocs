import os


class Settings:
    database_url = os.getenv("DATABASE_URL", "postgresql+psycopg://mor:mor@localhost:7432/checkout")
    pricing_url = os.getenv("PRICING_URL", "http://localhost:7002").rstrip("/")
    public_url = os.getenv("PUBLIC_URL", "http://localhost:7003").rstrip("/")
    merchant_webhook_url = os.getenv("MERCHANT_WEBHOOK_URL", "http://localhost:7001/webhooks/mor")
    session_ttl_minutes = int(os.getenv("SESSION_TTL_MINUTES", "60"))


settings = Settings()
