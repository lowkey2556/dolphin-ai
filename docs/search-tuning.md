# Search tuning, 10 Dec 2026

Models: `intfloat/multilingual-e5-base` and `BAAI/bge-reranker-base`, CPU only. Corpus: the 5 SAMPLE documents (156 chunks).

## Method

1. **Test set:** `knowledge/eval_set.yaml` (10 questions). After review, two answers that were correct but missing from the key were added (commit 81956fa): ESE-01 §7.2 for the oxygen question, and ESE-01 §2.4 for who may authorize entry.
2. **Dev set:** `knowledge/eval_dev.yaml` holds 20 new questions. Their answers were written from the documents and committed (81956fa) before any search ran on them.
3. **Grid and pick rule:** fixed and committed (5e84ba8) before any dev run. The grid is reranker weight {0, 0.3, 0.5, 0.7, 1.0} × section context {off, on}. The pick is the highest dev score; ties go to the smallest change from the baseline.
4. The test set was run **once** with the chosen setting.

## Dev results (top-1 correct, of 20)

| Weight | Context off | Context on |
| --- | --- | --- |
| 0.0 (RRF only) | 12 | 12 |
| 0.3 | 18 | 17 |
| **0.5** | **19** | 16 |
| 0.7 | 15 | 13 |
| 1.0 (reranker only, M1 baseline) | 15 | 6 |

**Chosen:** weight 0.5, context off.

## Test result

**9/10** with the chosen setting, against 8/10 for the M1 baseline on the same corrected key.

The remaining miss is "Should the fans be running while we take the gas readings?", which should return ESE-03 §3.2 ("Stop ventilation..."). Neither model links "fans" to "ventilation".

## Caveats

- The peak is narrow: 0.3 gives 18, 0.5 gives 19, 0.7 gives 15. With 20 dev questions, one question is 5 points. Re-check when real company documents replace the samples.
- Section context hurt at every weight. The reranker seems to favour long passages over the paragraph that actually answers the question.
