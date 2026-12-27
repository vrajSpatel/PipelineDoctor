-- Runs once, the first time the Postgres volume is created.
-- "pipeline_doctor" (metadata store) is created by POSTGRES_DB; this adds the demo shop database.
CREATE DATABASE shop;
