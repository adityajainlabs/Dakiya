from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Kipps
    kipps_base_url: str = "https://backend.kipps.ai"
    kipps_api_key: str = ""
    kipps_auth_prefix: str = "Api-Key"  # "Bearer" gives 401: that one is for dashboard logins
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
    # Kipps lets the LLM fill in `phone`, so a tool call must also carry that contact's token (app/sender.py).
    verify_sender: bool = False
    sender_token_secret: str = ""
    voice_verify: bool = False  # voice calls: accept order number + last 4 digits of its mobile
    tracking_poll_seconds: int = 30      # how often Dakiya asks the courier about shipped orders
    feedback_delay_min: int = 120        # delivered -> ask for feedback
    ndr_reminder_min: int = 240          # delivery failed, customer silent -> remind
    ndr_escalate_min: int = 1200         # still silent after the reminder -> a human calls
    ndr_max_attempts: int = 3            # the courier returns the parcel after this many tries
    return_window_days: int = 7
    return_followup_min: int = 1440      # return request still open -> update the customer, nudge the owner
    tools_api_key: str = "change-me"
    owner_phone: str = ""
    dry_run: bool = True
    send_templates: bool = True  # false: save contacts for real, only log templates
    kipps_save_in_background: bool = False  # true: tools answer first, the contact save follows

    # Demo storefront (/demo-store)
    demo_phone: str = ""

    @property
    def use_mock_courier(self) -> bool:
        """No Delhivery token means the demo: tracking comes from app/mock_delhivery.py (see /demo-panel)."""
        return not self.delhivery_token


@lru_cache
def get_settings() -> Settings:
    return Settings()
