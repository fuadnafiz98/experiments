-- Run once as the deployment owner on a new database.
BEGIN;
CREATE TABLE sync_authority (
  id smallint PRIMARY KEY CHECK(id=1),
  generation uuid NOT NULL,
  term bigint NOT NULL CHECK(term>0),
  barrier bigint NOT NULL DEFAULT 0
);
INSERT INTO sync_authority(id,generation,term) VALUES(1,gen_random_uuid(),1);
CREATE TABLE sync_heads(room text PRIMARY KEY, head bigint NOT NULL CHECK(head>=0));
CREATE TABLE sync_events(
  room text NOT NULL REFERENCES sync_heads(room),
  seq bigint NOT NULL CHECK(seq>0),
  request text NOT NULL,
  body bytea NOT NULL CHECK(octet_length(body)<=65536),
  PRIMARY KEY(room,seq), UNIQUE(room,request)
);
COMMIT;
