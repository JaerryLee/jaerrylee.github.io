import assert from 'node:assert/strict';
import { PGlite } from '@electric-sql/pglite';
import { vector } from '@electric-sql/pglite-pgvector';

const db = new PGlite({ extensions: { vector } });
try {
  await db.exec(String.raw`
    CREATE EXTENSION vector;
    CREATE TABLE memory (
      id integer PRIMARY KEY,
      tenant_id integer NOT NULL,
      embedding vector(3) NOT NULL
    );
    INSERT INTO memory VALUES
       (11, 1, '[1,0,0]'), (12, 1, '[0.8,0.6,0]'),
       (13, 1, '[0,1,0]'), (99, 2, '[1,0,0]');
    CREATE INDEX memory_tenant ON memory(tenant_id)
  `);
  const exact = await db.query(
    'SELECT id, embedding <=> $2::vector AS distance FROM memory WHERE tenant_id = $1 ORDER BY distance, id LIMIT 3',
    [1, '[1,0,0]'],
  );
  assert.deepEqual(exact.rows.map(row => row.id), [11, 12, 13]);
  assert.ok(Math.abs(exact.rows[1].distance - 0.2) < 1e-6);
  console.log('pgvector exact tenant 1:', exact.rows);

  await db.exec(String.raw`
    SELECT setseed(0.42);
    INSERT INTO memory
    SELECT id, id % 2 + 1, ARRAY[random(), random(), random()]::vector
    FROM generate_series(100, 2099) AS rows(id);
    ANALYZE memory
  `);
  const query = "SELECT id FROM memory WHERE tenant_id = 1 ORDER BY embedding <=> '[1,0,0]' LIMIT 10";
  const top = (await db.query(query)).rows.map(row => row.id);
  await db.exec('DROP INDEX memory_tenant; CREATE INDEX memory_hnsw ON memory USING hnsw (embedding vector_cosine_ops)');
  await db.exec("SET enable_seqscan = off; SET hnsw.ef_search = 60; SET hnsw.iterative_scan = 'strict_order'");
  const explained = await db.query('EXPLAIN ' + query);
  assert.ok(explained.rows.some(row => row['QUERY PLAN'].includes('memory_hnsw')));
  const nearest = (await db.query(query)).rows.map(row => row.id);
  assert.equal(nearest.length, 10);
  assert.ok(nearest.every(id => id < 100 ? [11, 12, 13].includes(id) : id % 2 === 0));
  const recall = nearest.filter(id => top.includes(id)).length / top.length;
  console.log('pgvector HNSW recall@10 for one query:', recall, 'top-10', nearest);
  console.log('pgvector version:', (await db.query("SELECT extversion FROM pg_extension WHERE extname='vector'")).rows[0].extversion);
} finally {
  await db.close();
}
