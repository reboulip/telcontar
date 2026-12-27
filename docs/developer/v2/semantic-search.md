# Semantic search: feasibility study

Search by meaning finds a passage that uses other words than the query. This page says what it would bring and
cost (roadmap item BL9, [ADR-13](decisions.md#adr-13-graph-first-dialogue-semantic-search-after-20-q-20)). **Nothing
here is built.** The user decided on 2026-12-27 to wait until a real search by words fails.

## Conclusion

It is feasible, local, and needs no new library. It helps when the words differ, but it does not replace the
search by words, and the first index of a large base takes tens of minutes on a small machine. An assistant can
already try other words by itself, without any index.

## What was measured

Linux container, 2 cores, 4 GB, 2026-12-27. Model `multilingual-e5-small` (MIT, ONNX int8, 118 MB plus a 17 MB
tokenizer, 384 numbers per vector). Corpus `sirh` S: 1,100 fragments of 137 documents, and its 24 questions. Each
question was also reworded by hand with other words than the source. The table counts the questions whose right
fragment is in the first 10 results.

| Search | Original questions | Reworded questions |
|---|---|---|
| By words (today, FTS5) | 22 / 24 | 2 / 24 |
| By meaning, one vector per fragment | 14 / 24 | 2 / 24 |
| By meaning, one vector per sentence | 21 / 24 | 9 / 24 |
| Words and sentences together (reciprocal rank) | 23 / 24 | 7 / 24 |

- **One vector per fragment is useless here.** A fragment speaks of several subjects and its vector is an average.
- Limits: one small model, a synthetic corpus full of filler text, 24 questions reworded by one author. A larger
  model was not tried.

## Cost

| | `sirh` S (157 files) | `sirh` M (2,069 files), estimated from S |
|---|---|---|
| Fragments | 1,100 | 14,781 |
| Different sentences | 5,526 | about 74,000 |
| First index | 95 s | about 20 minutes |
| Vectors, 32-bit | 8 MB | about 115 MB (the state index is 40 MB today) |
| One query | 28 ms, of which about 10 ms for the model | under 50 ms |

- Memory while indexing: 1.4 GB at the peak, with batches of 32. Smaller batches would lower it: not measured.
- Comparing a query with every vector takes 8 ms for 50,000 vectors and 23 ms for 200,000 (`numpy`): no vector
  index is needed at these sizes.

## Where to keep the vectors

| Choice | For | Against |
|---|---|---|
| A table in `state.db`, compared with `numpy` | nothing to install, works on Windows ARM64, rebuilt like the rest of the index | reads all vectors in memory once per session |
| Vector index of Relate | already a dependency; stores vectors in a compact form since 1.6 | ties the search to one of the two graph engines; not measured |
| `sqlite-vec` 0.1.9 | SQL queries | no Windows ARM64 wheel |

The first is the choice to start with.

## If it is taken up

1. Add the model to the tier-0 manifest (`models.toml`), optional like the others, pinned by SHA-256.
2. Index by sentence, in a job that can stop and resume, for new or changed contents only.
3. Mix it with the search by words inside `kb.search`; without the model, nothing changes.
4. The vectors stay on the machine, and `kb.search` keeps its egress rules: a vector gives away part of its text.
5. Measure again with two or three models and real reworded questions. **Stop if fewer than half of them are found.**
