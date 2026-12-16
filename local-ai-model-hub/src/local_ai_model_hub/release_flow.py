"""Model/artifact lifecycle flow gates for release acceptance."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class LifecycleFlow:
    model_id: str
    license_approved: bool = False
    downloaded: bool = False
    verified: bool = False
    loaded: bool = False
    job_completed: bool = False
    result_saved: bool = False
    lora_approved: bool = False
    active_references: int = 0
    deleted: bool = False
    events: list[str] = field(default_factory=list)

    def approve_license(self) -> None:
        self.license_approved = True
        self.events.append("license_approved")

    def download(self) -> None:
        if not self.license_approved:
            raise ValueError("license_required")
        self.downloaded = True
        self.events.append("downloaded")

    def verify(self) -> None:
        if not self.downloaded:
            raise ValueError("download_required")
        self.verified = True
        self.events.append("verified")

    def load(self) -> None:
        if not self.verified:
            raise ValueError("verification_required")
        self.loaded = True
        self.events.append("loaded")

    def complete_job(self) -> None:
        if not self.loaded:
            raise ValueError("model_not_loaded")
        self.job_completed = True
        self.events.append("job_completed")

    def save_result(self) -> None:
        if not self.job_completed:
            raise ValueError("job_required")
        self.result_saved = True
        self.events.append("result_saved")

    def approve_lora(self) -> None:
        if not self.verified:
            raise ValueError("verification_required")
        self.lora_approved = True
        self.events.append("lora_approved")

    def delete(self) -> None:
        if self.active_references:
            raise ValueError("active_references")
        self.deleted = True
        self.events.append("deleted")
