"""
Shared Pydantic models (Specification-Driven Design).

Every run_* function returns a RunResult, giving callers a typed contract
instead of opaque strings or tuples.
"""
from pydantic import BaseModel, Field


class RunResult(BaseModel):
    """Standard return type for all run_* scraper functions."""

    source: str = Field(..., description="Data source identifier (bcb, ibge, fgv, abicom, anfavea).")
    processed: int = Field(default=0, description="Number of indicators scraped and delivered to Telegram for approval.")
    errors: int = Field(default=0, description="Number of indicators that raised exceptions.")
    skipped: int = Field(default=0, description="Number of indicators already handled today (skipped).")
    no_data: int = Field(default=0, description="Number of indicators with no new data from the source.")
    message: str = Field(default="", description="Optional human-readable summary.")

    def summary(self) -> str:
        return (
            f"{self.source.upper()} — "
            f"processed={self.processed}, "
            f"errors={self.errors}, "
            f"skipped={self.skipped}, "
            f"no_data={self.no_data}"
            + (f" | {self.message}" if self.message else "")
        )

    def as_log_fields(self) -> dict:
        """
        Return fields suitable for structured Cloud Logging.

        The 'message' field is renamed to 'result_message' to avoid colliding
        with the 'message' positional parameter of log_structured().
        """
        data = self.model_dump()
        if "message" in data:
            data["result_message"] = data.pop("message")
        return data
