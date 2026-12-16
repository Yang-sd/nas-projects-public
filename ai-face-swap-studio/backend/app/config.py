from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "AI Face Swap Studio"
    app_env: Literal["development", "test", "production"] = "development"
    # Private local use does not claim public-release readiness or multi-user safety.
    private_local_mode: bool = True
    api_prefix: str = "/api/v1"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    database_url: str = "sqlite:///./storage/database/app.db"
    storage_root: Path = Path("./storage/data")
    max_upload_mb: int = 50
    gpu_device: str = "auto"
    worker_poll_seconds: float = 2.0
    worker_priority_aging_seconds: float = 30.0
    face_swap_engine: str = "preview"
    model_manifest_path: Path = Path("./models/manifest.json")
    face_detector_model_id: str = "yunet-2023mar"
    dynamic_detector_enabled: bool = True
    robust_alignment_enabled: bool = True
    stable_face_matching_enabled: bool = True
    temporal_tracking_enabled: bool = True
    adaptive_roi_enabled: bool = True
    occlusion_mask_enabled: bool = True
    adaptive_color_enabled: bool = True
    conditional_restoration_enabled: bool = False
    restoration_model_id: str = ""
    restoration_license_acknowledged: bool = False
    high_quality_model_id: str = ""
    high_quality_license_acknowledged: bool = False
    allow_restricted_models: bool = False
    max_image_pixels: int = 32_000_000
    max_image_side: int = 8192
    process_max_side: int = 2048
    max_video_seconds: int = 60
    max_queue_size: int = 30
    worker_max_attempts: int = 2
    worker_min_free_memory_mb: int = 256
    worker_min_free_disk_mb: int = 512
    seed_demo_data: bool = True
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def resolved_storage_root(self) -> Path:
        return self.storage_root.expanduser().resolve()

    @property
    def resolved_model_root(self) -> Path:
        return self.resolved_storage_root / "models"

    @property
    def resolved_benchmark_root(self) -> Path:
        return self.resolved_storage_root / "benchmarks"

    @property
    def resolved_model_manifest_path(self) -> Path:
        return self.model_manifest_path.expanduser().resolve()

    @property
    def database_kind(self) -> str:
        return "sqlite" if self.database_url.startswith("sqlite") else "postgresql"


@lru_cache
def get_settings() -> Settings:
    return Settings()
