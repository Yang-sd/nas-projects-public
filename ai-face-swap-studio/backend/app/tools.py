import hashlib
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from PIL import Image, ImageFilter, ImageOps
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.database import get_session
from backend.app.models import Asset, AssetPurpose, AssetStatus, ToolRun
from backend.app.responses import api_success

settings = get_settings()
router = APIRouter(prefix=f"{settings.api_prefix}/tools", tags=["tools"])
SessionDep = Annotated[Session, Depends(get_session)]


class ToolRequest(BaseModel):
    asset_id: str
    threshold: int = Field(default=42, ge=0, le=255)
    rotate: int = Field(default=0, ge=-180, le=180)
    scale: int = Field(default=100, ge=10, le=200)
    crop: int = Field(default=100, ge=20, le=100)


def _remove_background(image: Image.Image, threshold: int) -> Image.Image:
    source = image.convert("RGBA")
    corners = [
        source.getpixel((0, 0)),
        source.getpixel((source.width - 1, 0)),
        source.getpixel((0, source.height - 1)),
        source.getpixel((source.width - 1, source.height - 1)),
    ]
    background = tuple(sum(pixel[channel] for pixel in corners) // 4 for channel in range(3))
    pixels = source.load()
    for y in range(source.height):
        for x in range(source.width):
            red, green, blue, _ = pixels[x, y]
            distance = (
                abs(red - background[0]) + abs(green - background[1]) + abs(blue - background[2])
            )
            alpha = max(0, min(255, round((distance - threshold) * 5)))
            pixels[x, y] = (red, green, blue, alpha)
    return source


def _cartoonize(image: Image.Image) -> Image.Image:
    source = ImageOps.exif_transpose(image).convert("RGB")
    colors = source.quantize(colors=24).convert("RGB").filter(ImageFilter.SMOOTH_MORE)
    edges = (
        source.convert("L")
        .filter(ImageFilter.FIND_EDGES)
        .point(lambda value: 0 if value > 28 else 255)
    )
    return Image.composite(colors, Image.new("RGB", source.size, "#172126"), edges)


@router.post("/{tool}")
def run_tool(
    tool: Literal["remove-background", "erase-background", "cartoonize", "edit"],
    payload: ToolRequest,
    session: SessionDep,
) -> dict[str, Any]:
    asset = session.get(Asset, payload.asset_id)
    if asset is None or asset.owner_id != "local-owner" or asset.deleted_at:
        raise HTTPException(status_code=404, detail="Source asset not found")
    if asset.media_type != "image" or asset.mime_type not in {
        "image/png",
        "image/jpeg",
        "image/webp",
    }:
        raise HTTPException(status_code=422, detail="Tool requires a PNG, JPG or WebP image")
    source_path = settings.resolved_storage_root / asset.storage_key
    with Image.open(source_path) as image:
        if tool in {"remove-background", "erase-background"}:
            result = _remove_background(image, payload.threshold)
        elif tool == "cartoonize":
            result = _cartoonize(image)
        else:
            result = ImageOps.exif_transpose(image).convert("RGBA")
            crop_ratio = payload.crop / 100
            width, height = result.size
            left, top = round(width * (1 - crop_ratio) / 2), round(height * (1 - crop_ratio) / 2)
            result = result.crop((left, top, width - left, height - top)).rotate(
                -payload.rotate, expand=True, resample=Image.Resampling.BICUBIC
            )
            result = result.resize(
                (
                    max(1, round(result.width * payload.scale / 100)),
                    max(1, round(result.height * payload.scale / 100)),
                ),
                Image.Resampling.LANCZOS,
            )
        result_id = str(uuid4())
        result_key = f"creations/tools/{result_id}.png"
        output_path = settings.resolved_storage_root / result_key
        output_path.parent.mkdir(parents=True, exist_ok=True)
        result.save(output_path, format="PNG", optimize=True)
        width, height = result.size
    content = output_path.read_bytes()
    result_asset = Asset(
        id=result_id,
        owner_id="local-owner",
        purpose=AssetPurpose.CREATION_OUTPUT,
        media_type="image",
        original_name=f"{Path(asset.original_name).stem}-{tool}.png",
        mime_type="image/png",
        size_bytes=len(content),
        width=width,
        height=height,
        sha256=hashlib.sha256(content).hexdigest(),
        storage_key=result_key,
        thumbnail_key=result_key,
        status=AssetStatus.READY,
    )
    run = ToolRun(
        id=str(uuid4()),
        owner_id="local-owner",
        tool=tool,
        source_asset_id=asset.id,
        result_asset_id=result_asset.id,
        settings_snapshot=payload.model_dump(exclude={"asset_id"}),
    )
    session.add_all([result_asset, run])
    session.commit()
    return api_success(
        {
            "id": run.id,
            "tool": tool,
            "mediaUrl": f"/media/{result_key}",
            "width": width,
            "height": height,
            "sizeBytes": len(content),
        }
    )
