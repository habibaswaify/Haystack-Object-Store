
from pydantic import BaseModel, Field
from typing import List, Literal


# Data received when registering photo metadata
class MetadataCreate(BaseModel):

    id: str = Field(min_length=1)

    replicas: List[str] = Field(min_length=1)

    sizes: List[Literal["full", "thumb"]] = Field(min_length=1)

    format: Literal["webp"] = "webp"


# Data returned when requesting photo metadata
class MetadataResponse(BaseModel):

    id: str

    replicas: List[str]

    sizes: List[str]

    format: str

    deleted: bool
