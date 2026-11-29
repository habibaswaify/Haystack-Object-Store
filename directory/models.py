from pydantic import BaseModel
from typing import List

# Data structure received when registering metadata for a new photo
class MetadataCreate(BaseModel):
    id: str
    replicas: List[str] = ["store1", "store2"]
    sizes: List[str] = ["full", "thumb"]
    format: str = "webp"

# Data structure returned when metadata is requested
class MetadataResponse(BaseModel):
    id: str
    replicas: List[str]
    sizes: List[str]
    format: str
    deleted: bool