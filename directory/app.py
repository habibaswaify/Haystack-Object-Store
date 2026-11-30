
from contextlib import asynccontextmanager
from io import BytesIO
from zipfile import ZipFile, ZIP_STORED
import logging
import uuid

from fastapi import (
    FastAPI,
    HTTPException,
    UploadFile,
    File,
    Response,
    status
)

from starlette.concurrency import run_in_threadpool

from image_processing.processor import process_image

from directory.models import MetadataCreate, MetadataResponse

from directory.database import (
    init_db,
    save_metadata,
    get_metadata,
    soft_delete_metadata,
    close_db
)

from directory.cache import (
    cache_get,
    cache_set,
    cache_delete,
    cache_health
)


logger = logging.getLogger(__name__)

MAX_UPLOAD_SIZE = 10 * 1024 * 1024


# Initialize and close the database with the application lifecycle
@asynccontextmanager
async def lifespan(app: FastAPI):

    init_db()

    yield

    close_db()


app = FastAPI(
    title="Haystack Directory Service",
    lifespan=lifespan
)


# 1. Health Check
@app.get("/healthz")
def health_check():

    return {
        "status": "ok"
    }


# 2. Generate a unique photo ID
@app.get("/new-photo-id")
def generate_photo_id():

    return {
        "id": str(uuid.uuid4())
    }


# 3. Process PNG Image
@app.post("/process-image")
async def convert_image(file: UploadFile = File(...)):

    # Read at most 10 MB + 1 byte
    png_bytes = await file.read(MAX_UPLOAD_SIZE + 1)

    if len(png_bytes) > MAX_UPLOAD_SIZE:

        raise HTTPException(
            status_code=413,
            detail="Image exceeds the 10 MB upload limit"
        )

    if not png_bytes:

        raise HTTPException(
            status_code=400,
            detail="Empty image"
        )

    try:

        # Run CPU-intensive processing outside the event loop
        full_bytes, thumb_bytes = await run_in_threadpool(
            process_image,
            png_bytes
        )

    except ValueError as exc:

        raise HTTPException(
            status_code=400,
            detail=str(exc)
        )

    # Package both images into one ZIP response
    zip_buffer = BytesIO()

    with ZipFile(zip_buffer, "w", ZIP_STORED) as zip_file:

        zip_file.writestr(
            "full.webp",
            full_bytes
        )

        zip_file.writestr(
            "thumb.webp",
            thumb_bytes
        )

    return Response(
        content=zip_buffer.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition":
            'attachment; filename="processed-images.zip"'
        }
    )


# 4. Register Photo Metadata
@app.post(
    "/metadata",
    status_code=status.HTTP_201_CREATED,
    response_model=MetadataResponse
)
def register_metadata(meta: MetadataCreate):

    meta_dict = meta.model_dump()

    meta_dict["deleted"] = False

    # Save metadata in Cassandra
    created = save_metadata(
        meta.id,
        meta.replicas,
        meta.sizes,
        meta.format
    )

    # Reject duplicate photo IDs
    if not created:

        raise HTTPException(
            status_code=409,
            detail="Photo ID already exists"
        )

    # Save metadata in Redis
    cache_set(
        meta.id,
        meta_dict
    )

    return meta_dict


# 5. Get Photo Metadata (Redis -> Cassandra)
@app.get(
    "/metadata/{photo_id}",
    response_model=MetadataResponse
)
def fetch_metadata(photo_id: str):

    # First check Redis
    cached = cache_get(photo_id)

    if cached is not None:

        if cached.get("deleted"):

            raise HTTPException(
                status_code=404,
                detail="Photo not found"
            )

        return cached

    # If Redis misses, query Cassandra
    db_data = get_metadata(photo_id)

    if not db_data or db_data["deleted"]:

        raise HTTPException(
            status_code=404,
            detail="Photo not found"
        )

    # Populate Redis for future requests
    cache_set(
        photo_id,
        db_data
    )

    return db_data


# 6. Soft Delete Photo Metadata
@app.delete(
    "/metadata/{photo_id}",
    status_code=status.HTTP_204_NO_CONTENT
)
def delete_metadata_endpoint(photo_id: str):

    # Check whether metadata exists
    db_data = get_metadata(photo_id)

    if not db_data or db_data["deleted"]:

        raise HTTPException(
            status_code=404,
            detail="Photo not found"
        )

    # Mark metadata as deleted in Cassandra
    soft_delete_metadata(photo_id)

    # Invalidate Redis cache
    cache_delete(photo_id)

    return Response(
        status_code=status.HTTP_204_NO_CONTENT
    )


# 7. Check Redis availability
@app.get("/healthz/cache")
def cache_health_check():

    if not cache_health():

        raise HTTPException(
            status_code=503,
            detail="Redis is unavailable"
        )

    return {
        "redis": "ok"
    }
