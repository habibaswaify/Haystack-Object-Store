import sys
from pathlib import Path

# Add directory and repository root to Python path
BASE_DIR = Path(__file__).resolve().parent
sys.path.append(str(BASE_DIR))
sys.path.append(str(BASE_DIR.parent))

from fastapi import FastAPI, HTTPException, UploadFile, File, Response, status
from image_processing.processor import process_image
from models import MetadataCreate, MetadataResponse
from database import init_db, save_metadata, get_metadata, soft_delete_metadata
from cache import cache_get, cache_set, cache_delete

app = FastAPI(title="Haystack Directory Service")

# Initialize SQLite database table on startup
@app.on_event("startup")
def startup():
    init_db()

@app.get("/healthz")
def health_check():
    return {"status": "ok"}

@app.post("/process-image")
async def convert_image(file: UploadFile = File(...)):
    if file.content_type != "image/png":
        raise HTTPException(status_code=400, detail="Only PNG images are supported")
    
    png_bytes = await file.read()
    full_bytes, thumb_bytes = process_image(png_bytes)
    
    return Response(
        content=full_bytes,
        media_type="image/webp"
    )

# 1. Register Photo Metadata
@app.post("/metadata", status_code=status.HTTP_201_CREATED)
def register_metadata(meta: MetadataCreate):
    save_metadata(meta.id, meta.replicas, meta.sizes, meta.format)
    meta_dict = meta.dict()
    meta_dict["deleted"] = False
    cache_set(meta.id, meta_dict)
    return meta_dict

# 2. Get Photo Metadata (Cache -> DB)
@app.get("/metadata/{photo_id}", response_model=MetadataResponse)
def fetch_metadata(photo_id: str):
    # Check Cache first
    cached = cache_get(photo_id)
    if cached:
        if cached.get("deleted"):
            raise HTTPException(status_code=404, detail="Photo not found")
        return cached

    # Query DB on cache miss
    db_data = get_metadata(photo_id)
    if not db_data or db_data["deleted"]:
        raise HTTPException(status_code=404, detail="Photo not found")

    # Save to Cache for next time
    cache_set(photo_id, db_data)
    return db_data

# 3. Soft Delete Metadata
@app.delete("/metadata/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_metadata_endpoint(photo_id: str):
    db_data = get_metadata(photo_id)
    if not db_data:
        raise HTTPException(status_code=404, detail="Photo not found")

    soft_delete_metadata(photo_id)
    cache_delete(photo_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)