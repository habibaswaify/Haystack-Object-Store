CREATE KEYSPACE IF NOT EXISTS haystack 
WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1};

CREATE TABLE IF NOT EXISTS haystack.photo_metadata (
    id text PRIMARY KEY,
    replicas list<text>,
    sizes list<text>,
    format text,
    deleted boolean
);