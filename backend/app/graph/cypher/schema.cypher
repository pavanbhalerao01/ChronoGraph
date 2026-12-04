// ChronoGraph schema (SPEC §10.2). Statements are separated by ';' and are idempotent.
// Graphiti creates its own indexes for :Entity/:Episodic/:RELATES_TO via build_indices_and_constraints().
CREATE CONSTRAINT chrono_entity_uuid IF NOT EXISTS FOR (n:ChronoEntity) REQUIRE n.uuid IS UNIQUE;
CREATE CONSTRAINT chrono_source_id IF NOT EXISTS FOR (s:Source) REQUIRE s.id IS UNIQUE;
CREATE CONSTRAINT chrono_rule_relation IF NOT EXISTS FOR (r:CardinalityRule) REQUIRE r.relation IS UNIQUE;
CREATE CONSTRAINT chrono_summary_id IF NOT EXISTS FOR (s:Summary) REQUIRE s.id IS UNIQUE;
CREATE INDEX chrono_entity_name IF NOT EXISTS FOR (n:ChronoEntity) ON (n.name, n.group_id);
CREATE INDEX chrono_graphiti_entity_name IF NOT EXISTS FOR (n:Entity) ON (n.name, n.group_id);
CREATE INDEX chrono_fact_id IF NOT EXISTS FOR ()-[f:FACT]-() ON (f.id);
CREATE INDEX chrono_fact_key IF NOT EXISTS FOR ()-[f:FACT]-() ON (f.key_json);
CREATE INDEX chrono_fact_time IF NOT EXISTS FOR ()-[f:FACT]-() ON (f.name, f.valid_at, f.invalid_at);
