import os
import time
from pathlib import Path

from cassandra.cluster import Cluster


CASSANDRA_HOST = os.getenv("CASSANDRA_HOST", "localhost")
CASSANDRA_PORT = int(os.getenv("CASSANDRA_PORT", 9042))

cluster = None
session = None


def init_db():
    """
    Connect to Cassandra and initialize the schema.
    Retries connection while Cassandra is starting.
    """
    global cluster, session

    cluster = Cluster(
        [CASSANDRA_HOST],
        port=CASSANDRA_PORT,
        connect_timeout=10
    )

    # Wait for Cassandra to become available
    for attempt in range(30):
        try:
            session = cluster.connect()
            break
        except Exception:
            if attempt == 29:
                cluster.shutdown()
                cluster = None
                raise

            print("Waiting for Cassandra...")
            time.sleep(5)

    try:
        # Read schema.cql
        schema_path = Path(__file__).with_name("schema.cql")
        schema = schema_path.read_text(encoding="utf-8")

        # Execute each CQL statement separately
        statements = [
            statement.strip()
            for statement in schema.split(";")
            if statement.strip()
        ]

        if not statements:
            raise RuntimeError("Cassandra schema is empty")

        # First statement creates the keyspace
        session.execute(statements[0])

        # Select the keyspace
        session.set_keyspace("haystack")

        # Remaining statements create the tables
        for statement in statements[1:]:
            session.execute(statement)

        print("Cassandra database initialized successfully")

    except Exception:
        close_db()
        raise


def save_metadata(
    photo_id: str,
    replicas: list,
    sizes: list,
    fmt: str
):
    """
    Insert new photo metadata into Cassandra.

    Returns False if the ID already exists.
    """

    result = session.execute(
        """
        INSERT INTO photo_metadata
        (id, replicas, sizes, format, deleted)
        VALUES (%s, %s, %s, %s, %s)
        IF NOT EXISTS
        """,
        (
            photo_id,
            replicas,
            sizes,
            fmt,
            False
        )
    )

    return result.was_applied


def get_metadata(photo_id: str):
    """
    Retrieve photo metadata from Cassandra.
    """

    row = session.execute(
        """
        SELECT id, replicas, sizes, format, deleted
        FROM photo_metadata
        WHERE id = %s
        """,
        (photo_id,)
    ).one()

    if row is None:
        return None

    return {
        "id": row.id,
        "replicas": list(row.replicas or []),
        "sizes": list(row.sizes or []),
        "format": row.format,
        "deleted": bool(row.deleted)
    }


def soft_delete_metadata(photo_id: str):
    """
    Mark the photo as deleted without removing its row.
    """

    session.execute(
        """
        UPDATE photo_metadata
        SET deleted = true
        WHERE id = %s
        """,
        (photo_id,)
    )


def close_db():
    """
    Close the Cassandra connection.
    """

    global cluster, session

    if cluster is not None:
        cluster.shutdown()

    cluster = None
    session = None
