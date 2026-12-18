-- Execute named sections in order through source_contracts.py only.
-- name: identity
SELECT current_database() AS database, current_user AS role, session_user AS login,
       host(inet_server_addr()) AS host, inet_server_port() AS port,
       current_setting('server_version') AS version, current_schema AS namespace,
       current_setting('search_path') AS path,
       current_setting('transaction_read_only') AS readonly,
       current_setting('transaction_isolation') AS isolation,
       current_setting('statement_timeout') AS timeout,
       transaction_timestamp() AS observed_at;

-- name: privileges
SELECT NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication
            OR r.rolbypassrls OR EXISTS (
                SELECT 1 FROM pg_auth_members WHERE member = r.oid
            ) OR has_database_privilege(current_database(), 'CREATE')
            OR EXISTS (
                SELECT 1 FROM pg_namespace n
                WHERE n.nspname !~ '^pg_' AND has_schema_privilege(n.oid, 'CREATE')
            ) OR EXISTS (
                SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
                  AND (c.relowner = r.oid OR
                       (c.relkind IN ('r','p','v','f','m') AND
                        (has_table_privilege(c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                         OR has_any_column_privilege(c.oid, 'INSERT,UPDATE,REFERENCES')))
                       OR (c.relkind = 'S' AND has_sequence_privilege(c.oid, 'USAGE,UPDATE')))
            )) AND has_schema_privilege(%(schema)s::text, 'USAGE') AS restricted
FROM pg_roles r WHERE r.rolname = current_user;

-- name: columns
SELECT c.relname AS relation, a.attname AS field,
       format_type(a.atttypid, a.atttypmod) AS datatype, NOT a.attnotnull AS nullable,
       c.relkind = 'r' AND NOT c.relrowsecurity AND NOT c.relhassubclass
           AND has_column_privilege(c.oid, a.attnum, 'SELECT') AS readable
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_attribute a ON a.attrelid = c.oid
WHERE n.nspname = %(schema)s AND c.relname::text = ANY(%(tables)s::text[])
  AND a.attnum > 0 AND NOT a.attisdropped;

-- name: keys
SELECT c.relname AS relation, k.contype::text AS kind, k.convalidated AS valid,
       ARRAY(SELECT a.attname::text FROM unnest(k.conkey) WITH ORDINALITY AS u(num,pos)
             JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = u.num
             ORDER BY u.pos) AS fields,
       pn.nspname AS parent_schema, p.relname AS parent,
       ARRAY(SELECT a.attname::text FROM unnest(k.confkey) WITH ORDINALITY AS u(num,pos)
             JOIN pg_attribute a ON a.attrelid = p.oid AND a.attnum = u.num
             ORDER BY u.pos) AS parent_fields
FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_class p ON p.oid = k.confrelid
LEFT JOIN pg_namespace pn ON pn.oid = p.relnamespace
WHERE n.nspname = %(schema)s AND c.relname::text = ANY(%(tables)s::text[])
  AND k.contype IN ('p','f','u');

-- name: metrics
WITH catalog AS (
    SELECT count(*) AS movies,
           count(*) FILTER (WHERE movie_id <= 0) AS bad_movie_ids,
           count(*) FILTER (WHERE release_year IS NULL) AS missing_years,
           count(*) FILTER (WHERE genres IS NULL) AS null_genres,
           count(*) FILTER (WHERE genres IS NULL OR lower(btrim(genres)) IN
                             ('', '(no genres listed)')) AS unclassified,
           count(*) FILTER (WHERE NOT EXISTS (
               SELECT 1 FROM public.ratings r WHERE r.movie_id = m.movie_id
           )) AS unrated
    FROM public.movies m
), population AS (
    SELECT count(*) AS users, count(*) FILTER (WHERE user_id <= 0) AS bad_user_ids
    FROM public.users
), facts AS (
    SELECT count(*) AS ratings, count(DISTINCT r.user_id) AS active_users,
           count(DISTINCT r.movie_id) AS rated_movies,
           sum(r.rating) AS points, avg(r.rating) AS average,
           min(r.rating) AS minimum, max(r.rating) AS maximum,
           count(*) FILTER (WHERE r.rating IS NULL OR r.rating NOT BETWEEN 0.5 AND 5
                            OR r.rating * 2 <> trunc(r.rating * 2)) AS invalid_ratings,
           count(*) FILTER (WHERE m.movie_id IS NULL) AS missing_movies,
           count(*) FILTER (WHERE u.user_id IS NULL) AS missing_users,
           count(*) FILTER (WHERE r."timestamp" IS NULL) AS missing_timestamps,
           min(r."timestamp") AS first_raw, max(r."timestamp") AS last_raw
    FROM public.ratings r
    LEFT JOIN public.movies m ON m.movie_id = r.movie_id
    LEFT JOIN public.users u ON u.user_id = r.user_id
), duplicates AS (
    SELECT count(*) AS duplicate_keys FROM (
        SELECT user_id, movie_id FROM public.ratings
        GROUP BY user_id, movie_id HAVING count(*) > 1
    ) pairs
)
SELECT * FROM catalog CROSS JOIN population CROSS JOIN facts CROSS JOIN duplicates;
