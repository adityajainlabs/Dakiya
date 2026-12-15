from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Kipps
    kipps_base_url: str = "https://backend.kipps.ai"
    kipps_api_key: str = ""
    kipps_auth_prefix: str = "Bearer"
    kipps_org_id: str = ""
    kipps_whatsapp_agent_uuid: str = ""

    # Store DB (read-only)
    store_mongo_uri: str = ""
    store_db_name: str = ""
    store_orders_collection: str = "orders"
    f_order_number: str = "orderNumber"
    f_customer_name: str = "shippingAddress.name"
    f_customer_phone: str = "shippingAddress.phone"
    f_payment_status: str = "paymentStatus"
    f_rzp_order_id: str = "razorpayOrderId"
    f_amount: str = "totalAmount"
    f_awb: str = "awb"
    f_order_status: str = "status"
    f_created_at: str = "createdAt"

    # Dakiya DB
    dakiya_mongo_uri: str = ""
    dakiya_db_name: str = "dakiya"

    # Razorpay
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    retry_mode: str = "store_url"  # store_url | payment_link
    store_retry_url_template: str = ""

    # Delhivery
    delhivery_base_url: str = "https://track.delhivery.com"
    delhivery_token: str = ""

    # Behaviour
    payment_check_delay_min: int = 15
    payment_followup_delay_hours: int = 6
    tools_api_key: str = "change-me"
    owner_phone: str = ""
    dry_run: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
